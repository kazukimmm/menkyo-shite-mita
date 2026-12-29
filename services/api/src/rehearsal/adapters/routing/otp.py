"""本物の経路エンジン：OpenTripPlanner 2 の GTFS GraphQL API（/otp/gtfs/v1）を呼ぶ。

フィールド名は OpenTripPlanner 2.10.0 のスキーマ
（jar 内の org/opentripplanner/apis/gtfs/schema.graphqls）で確かめた。

- 経路は planConnection（plan は非推奨）。時刻は dateTime.earliestDeparture / latestArrival
- 徒歩区間の標高は Leg ではなく Leg.steps[].elevationProfile（step の始まりからの距離）にある
- 運賃は Leg.fareProducts[].product（DefaultFareProduct なら price.amount / currency.code）
- 歩く距離の上限（maxWalkDistance）は OTP 2 には無いので、受け取った経路を歩く合計で絞る
- OTP は「歩いたほうが良い」と判断すると公共交通の経路を消す（WALKING_BETTER_THAN_TRANSIT）。
  バスの選択肢も見せたいので、1回の問い合わせで「公共交通（歩く重みを上げる）」と
  「徒歩だけ」を別名（transit / walk）で別々に求めて合わせる

例外のメッセージには住所や緯度経度を入れない。
"""

from __future__ import annotations

import math
import threading
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any

import httpx

from rehearsal.core.polyline import decode_polyline, encode_polyline
from rehearsal.core.routing import (
    DEFAULT_DESTINATION_NAME,
    DEFAULT_ORIGIN_NAME,
    join_step_profiles,
    within_walk_limit,
)
from rehearsal.domain import (
    CarRoute,
    DatasetStatus,
    DepartureSearch,
    ElevationPoint,
    Itinerary,
    Leg,
    LegMode,
    Location,
    TimeMode,
    WalkOptions,
)
from rehearsal.domain.routing import DEFAULT_WALK_SPEED_MPS
from rehearsal.ports.routing import (
    RoutingResponseError,
    RoutingTimeoutError,
    RoutingUnavailableError,
)

OTP_VERSION = "2.10.0"
GRAPHQL_PATH = "/otp/gtfs/v1"
DEFAULT_TIMEOUT_S = 5.0
# 状態の確認は、混んでいても待たせず早く切り上げる
CHECK_TIMEOUT_S = 2.0
# 仮: 1回の問い合わせで受け取る経路の数
DEFAULT_NUM_ITINERARIES = 3
# 出発の時間帯を決めて探すときに受け取る数の上限。これより少なければ、全部返っている
# （高くつく経路も返すよう、infra/otp/router-config.json の itineraryFilters をゆるめてある）
DEPARTURES_PER_SEARCH = 100
# 仮: OTP へ同時に送る数の上限（API 全体で）。同時に何人も使うと OTP の中で順番待ちになり、
# 5秒の打ち切りに達して計算全体が失敗するので、送る側で待たせる
MAX_CONCURRENT_REQUESTS = 8
# 仮: 公共交通の問い合わせだけで使う「歩くことの重み」（OTP の既定は 2.0）。
# 上げないと、歩いて行ける距離ではバスの経路が消される（docs/open-questions.md）
TRANSIT_WALK_RELUCTANCE = 4.0
# 仮: 「なるべく歩かず、急な坂も通らない」探し方の重み。OTP は、歩くが早い経路を見つけると、
# あまり歩かない経路を候補から外す。歩ける距離が短い人の便を見落とすので、要る日だけ使う。
# 急な坂を避けるのは OTP の車いす用の仕組み（router-config.json の wheelchairAccessibility）。
# 重みを上げすぎると、OTP の中の費用の数があふれてエラーになる
# （20 と坂の点数 1.0 で起きた。坂の点数 0.25 なら、80 まで上げても起きなかった）。
# また、費用（ほぼ 歩く秒数 × 重み + 乗る秒数）が約 20,000 を超える経路は OTP が返さない。
# そこで、歩ける距離いっぱいに歩いても EASY_WALK_BUDGET に収まる重みにする（残りは乗る時間の分）
EASY_WALK_BUDGET = 16_000.0
EASY_WALK_RELUCTANCE_RANGE = (8.0, 60.0)
EASY_WALK_RELUCTANCE = 20.0  # 歩ける距離が分からないとき
FARE_CURRENCY = "JPY"

# OTP の Mode → このアプリの LegMode
MODE_MAP: dict[str, LegMode] = {
    "WALK": LegMode.WALK,
    "BUS": LegMode.BUS,
    "COACH": LegMode.BUS,
    "TROLLEYBUS": LegMode.BUS,
    "RAIL": LegMode.RAIL,
    "SUBWAY": LegMode.RAIL,
    "MONORAIL": LegMode.RAIL,
    "FUNICULAR": LegMode.RAIL,
    "TRAM": LegMode.TRAM,
    "CABLE_CAR": LegMode.TRAM,
    "FERRY": LegMode.FERRY,
    "CAR": LegMode.TAXI,
    "TAXI": LegMode.TAXI,
}

LEG_FIELDS = """
fragment LegFields on Leg {
  id
  mode
  distance
  start { scheduledTime }
  end { scheduledTime }
  from { name stop { gtfsId } }
  to { name stop { gtfsId } }
  legGeometry { points }
  route { gtfsId shortName longName }
  agency { gtfsId }
  trip { gtfsId }
  fareProducts {
    id
    product {
      id
      name
      ... on DefaultFareProduct { price { amount currency { code } } }
    }
  }
  steps { distance elevationProfile { distance elevation } }
}
"""


def _transit_query(*, with_window: bool) -> str:
    """公共交通（transit）と徒歩だけ（walk）を1回で求める問い合わせ。

    with_window なら、出発の時間帯（searchWindow）を指定する。指定しないと OTP が自分で
    狭い幅を決めるので、便の少ない地域では「見つからない」が続いて問い合わせが増える。
    """
    window_var = "\n  $searchWindow: Duration" if with_window else ""
    window_arg = "\n    searchWindow: $searchWindow" if with_window else ""
    name = "Departures" if with_window else "Transit"
    return (
        f"""
query {name}(
  $origin: PlanLabeledLocationInput!
  $destination: PlanLabeledLocationInput!
  $dateTime: PlanDateTimeInput
  $walkSpeed: Speed
  $first: Int
  $transitWalkReluctance: Reluctance{window_var}
) {{
  transit: planConnection(
    origin: $origin
    destination: $destination
    dateTime: $dateTime
    first: $first{window_arg}
    modes: {{ transitOnly: true, transit: {{ access: [WALK], egress: [WALK], transfer: [WALK] }} }}
    preferences: {{
      street: {{ walk: {{ speed: $walkSpeed, reluctance: $transitWalkReluctance }} }}
    }}
  ) {{
    routingErrors {{ code }}
    edges {{ node {{ start end legs {{ ...LegFields }} }} }}
  }}
  walk: planConnection(
    origin: $origin
    destination: $destination
    dateTime: $dateTime
    first: 1
    modes: {{ directOnly: true, direct: [WALK] }}
    preferences: {{ street: {{ walk: {{ speed: $walkSpeed }} }} }}
  ) {{
    routingErrors {{ code }}
    edges {{ node {{ start end legs {{ ...LegFields }} }} }}
  }}
}}
"""
        + LEG_FIELDS
    )


def easy_walk_reluctance(walk: WalkOptions) -> float:
    """なるべく歩かない探し方の重み。歩ける距離が短い人ほど重くする。"""
    if walk.walkable_m is None:
        return EASY_WALK_RELUCTANCE
    low, high = EASY_WALK_RELUCTANCE_RANGE
    return round(min(max(EASY_WALK_BUDGET * walk.speed_mps / walk.walkable_m, low), high), 1)


def _easy_query() -> str:
    """あまり歩かず、急な坂も避ける経路（公共交通だけ）。

    direct に自転車を入れるのは、OTP に徒歩だけの経路と比べさせないため。比べると、
    「歩くほうがまし」なバスを捨ててしまう（歩けない人には、そのバスが要る）。
    返ってきた自転車の経路は使わない（without_bicycle）。
    """
    return (
        """
query EasyDepartures(
  $origin: PlanLabeledLocationInput!
  $destination: PlanLabeledLocationInput!
  $dateTime: PlanDateTimeInput
  $walkSpeed: Speed
  $first: Int
  $transitWalkReluctance: Reluctance
  $searchWindow: Duration
) {
  transit: planConnection(
    origin: $origin
    destination: $destination
    dateTime: $dateTime
    first: $first
    searchWindow: $searchWindow
    modes: { direct: [BICYCLE], transit: { access: [WALK], egress: [WALK], transfer: [WALK] } }
    preferences: {
      accessibility: { wheelchair: { enabled: true } }
      street: { walk: { speed: $walkSpeed, reluctance: $transitWalkReluctance } }
    }
  ) {
    routingErrors { code }
    edges { node { start end legs { ...LegFields } } }
  }
}
"""
        + LEG_FIELDS
    )


TRANSIT_QUERY = _transit_query(with_window=False)
DEPARTURES_QUERY = _transit_query(with_window=True)
EASY_QUERY = _easy_query()

CAR_QUERY = """
query Car($origin: PlanLabeledLocationInput!, $destination: PlanLabeledLocationInput!) {
  car: planConnection(
    origin: $origin
    destination: $destination
    first: 1
    modes: { directOnly: true, direct: [CAR] }
  ) {
    routingErrors { code }
    edges { node { legs { mode distance duration legGeometry { points } } } }
  }
}
"""

PING_QUERY = "query Ping { feeds { feedId } }"


# --- OTP の応答 → このアプリの型（ネットワークに触れない。見本の JSON で検査する） ---


def strip_feed_id(gtfs_id: str | None) -> str | None:
    """OTP の gtfsId（"フィードID:元のID"）から元の GTFS の ID を取り出す。"""
    if gtfs_id is None:
        return None
    return gtfs_id.split(":", 1)[1] if ":" in gtfs_id else gtfs_id


def _get(obj: Mapping[str, Any] | None, *path: str) -> Any:
    current: Any = obj
    for key in path:
        if not isinstance(current, Mapping):
            return None
        current = current.get(key)
    return current


def fare_from_products(products: Sequence[Mapping[str, Any]] | None) -> int | None:
    """区間の運賃（円）。円の値段が1つも無ければ None。複数あれば最も安いもの（仮）。"""
    prices = []
    for use in products or []:
        price = _get(use, "product", "price")
        if price and _get(price, "currency", "code") == FARE_CURRENCY:
            prices.append(round(float(price["amount"])))
    return min(prices) if prices else None


def elevation_from_steps(steps: Sequence[Mapping[str, Any]] | None) -> list[ElevationPoint] | None:
    pairs = []
    for step in steps or []:
        points = [
            (float(p["distance"]), float(p["elevation"]))
            for p in step.get("elevationProfile") or []
            if p.get("distance") is not None and p.get("elevation") is not None
        ]
        pairs.append((float(step.get("distance") or 0.0), points))
    return join_step_profiles(pairs)


# OTP が歩く時間に入れる坂の分（ToblersHikingFunction.java・SlopeCostCalculator.java、2.10.0）
TOBLER_RATE = 3.5
TOBLER_OFFSET = 0.05
MAX_WALK_FACTOR = 3.0
MAX_SLOPE = 1.0  # これより急なら、OTP はデータの間違いとみて平らにする


def slope_seconds_in_otp(profile: Sequence[ElevationPoint] | None, speed_mps: float) -> float:
    """OTP の歩く時間のうち、坂のために増えた（ゆるい下りで減ったなら負の）秒数。"""
    extra_m = 0.0
    for (d0, z0), (d1, z1) in pairwise(profile or []):
        run = d1 - d0
        if run <= 0:
            continue
        slope = (z1 - z0) / run
        if abs(slope) > MAX_SLOPE:
            continue
        factor = math.exp(TOBLER_RATE * (abs(slope + TOBLER_OFFSET) - TOBLER_OFFSET))
        extra_m += run * (min(factor, MAX_WALK_FACTOR) - 1)
    # 時刻に端数の秒が出ないように、1秒単位にする
    return float(round(extra_m / speed_mps))


def leg_from_otp(
    raw: Mapping[str, Any],
    index: int,
    origin_name: str,
    dest_name: str,
    walk_speed_mps: float = DEFAULT_WALK_SPEED_MPS,
) -> Leg:
    mode_name = raw.get("mode")
    mode = MODE_MAP.get(str(mode_name))
    if mode is None:
        raise RoutingResponseError(f"知らない交通手段です：{mode_name}")
    route = raw.get("route") or {}
    route_name = route.get("shortName") or route.get("longName")
    if route.get("shortName") and route.get("longName"):
        route_name = f"{route['shortName']} {route['longName']}"
    start = datetime.fromisoformat(raw["start"]["scheduledTime"])
    end = datetime.fromisoformat(raw["end"]["scheduledTime"])
    profile = elevation_from_steps(raw.get("steps")) if mode is LegMode.WALK else None
    distance_m = round(float(raw.get("distance") or 0.0), 1)
    # 坂の分を除いた残りが、道の長さを歩く時間より短くならないようにする（計算の端数で引きすぎる分）
    flat_s = distance_m / walk_speed_mps if mode is LegMode.WALK else 0.0
    spare_s = math.floor((end - start).total_seconds() - flat_s)
    in_slope = min(slope_seconds_in_otp(profile, walk_speed_mps), float(spare_s))
    return Leg(
        id=raw.get("id") or f"leg-{index}",
        mode=mode,
        from_name=_get(raw, "from", "name") or origin_name,
        to_name=_get(raw, "to", "name") or dest_name,
        from_stop_id=strip_feed_id(_get(raw, "from", "stop", "gtfsId")),
        to_stop_id=strip_feed_id(_get(raw, "to", "stop", "gtfsId")),
        start_time=start,
        end_time=end,
        distance_m=distance_m,
        geometry=_get(raw, "legGeometry", "points") or "",
        route_id=strip_feed_id(route.get("gtfsId")),
        route_name=route_name,
        agency_id=strip_feed_id(_get(raw, "agency", "gtfsId")),
        trip_id=strip_feed_id(_get(raw, "trip", "gtfsId")),
        fare_yen=fare_from_products(raw.get("fareProducts")) if mode is not LegMode.WALK else None,
        elevation_profile=profile,
        engine_slope_seconds=in_slope,
    )


def _plan_connection(body: Mapping[str, Any], alias: str) -> Mapping[str, Any]:
    if body.get("errors"):
        kinds = sorted(
            {str(_get(e, "extensions", "classification") or "error") for e in body["errors"]}
        )
        count = len(body["errors"])
        raise RoutingResponseError(
            f"OpenTripPlanner が GraphQL のエラーを返しました（{count} 件：{', '.join(kinds)}）"
        )
    plan = _get(body, "data", alias)
    if not isinstance(plan, Mapping):
        raise RoutingResponseError(f"OpenTripPlanner の応答に {alias} がありません")
    return plan


def routing_error_codes(body: Mapping[str, Any], alias: str) -> list[str]:
    return [str(e.get("code")) for e in _get(body, "data", alias, "routingErrors") or []]


class _SharedWalks:
    """同じ歩き（道の線と標高）を、経路ごとに持たず1つだけ持つ。

    朝から夕方までの便は、どれも同じ停留所まで歩く。1週間分では標高の点が何十万にもなり、
    経路ごとに持つと 1 回の計算で 1GB を超える。中身は変えないので、使い回してよい。
    """

    def __init__(self) -> None:
        self._lines: dict[str, str] = {}
        self._profiles: dict[tuple[ElevationPoint, ...], list[ElevationPoint]] = {}

    def share(self, leg: Leg) -> Leg:
        update: dict[str, Any] = {"geometry": self._lines.setdefault(leg.geometry, leg.geometry)}
        if leg.elevation_profile is not None:
            profile = leg.elevation_profile
            update["elevation_profile"] = self._profiles.setdefault(tuple(profile), profile)
        return leg.model_copy(update=update)


def itineraries_from_response(
    body: Mapping[str, Any],
    alias: str,
    *,
    origin_name: str = DEFAULT_ORIGIN_NAME,
    destination_name: str = DEFAULT_DESTINATION_NAME,
    walk_speed_mps: float = DEFAULT_WALK_SPEED_MPS,
) -> list[Itinerary]:
    """応答の data.<alias>（planConnection）を Itinerary の並びにする（OTP の返した順）。"""
    plan = _plan_connection(body, alias)
    result = []
    walks = _SharedWalks()
    try:
        for edge in plan.get("edges") or []:
            node = edge["node"]
            legs = [
                walks.share(leg_from_otp(raw, i, origin_name, destination_name, walk_speed_mps))
                for i, raw in enumerate(node.get("legs") or [])
            ]
            if not legs:
                continue
            result.append(
                Itinerary(
                    start_time=datetime.fromisoformat(node["start"]),
                    end_time=datetime.fromisoformat(node["end"]),
                    legs=legs,
                )
            )
    except (KeyError, TypeError, ValueError) as e:
        raise RoutingResponseError(
            f"OpenTripPlanner の経路が読めません（{type(e).__name__}）"
        ) from None
    return result


def without_bicycle(body: Mapping[str, Any], alias: str) -> Mapping[str, Any]:
    """自転車だけの経路を除いた応答（EASY_QUERY は、比べる相手として自転車を聞いている）。"""
    plan = _get(body, "data", alias)
    if not isinstance(plan, Mapping):
        return body
    edges = [
        edge
        for edge in plan.get("edges") or []
        if all(leg.get("mode") != "BICYCLE" for leg in _get(edge, "node", "legs") or [])
    ]
    return {**body, "data": {**body["data"], alias: {**plan, "edges": edges}}}


def transit_and_walk_from_response(
    body: Mapping[str, Any],
    *,
    origin_name: str = DEFAULT_ORIGIN_NAME,
    destination_name: str = DEFAULT_DESTINATION_NAME,
    walk_speed_mps: float = DEFAULT_WALK_SPEED_MPS,
) -> list[Itinerary]:
    """TRANSIT_QUERY の応答（transit と walk）を合わせ、出発の早い順にする。"""
    names = {"origin_name": origin_name, "destination_name": destination_name}
    itineraries = [
        it
        for alias in ("transit", "walk")
        for it in itineraries_from_response(body, alias, **names, walk_speed_mps=walk_speed_mps)
    ]
    return sorted(itineraries, key=lambda it: (it.start_time, it.end_time))


# 車で行ける道が無いことを表す OTP の理由（道がつながらない・近くに車の道が無い）
NO_CAR_ROAD_CODES = frozenset({"NO_DIRECT_MODE_CONNECTION", "LOCATION_NOT_FOUND"})


def car_route_from_response(body: Mapping[str, Any]) -> CarRoute | None:
    """車の経路。道がつながらないと OTP が答えたときは None（応答の異常とは分ける）。"""
    plan = _plan_connection(body, "car")
    edges = plan.get("edges") or []
    if not edges:
        codes = routing_error_codes(body, "car")
        if set(codes) <= NO_CAR_ROAD_CODES:
            return None
        raise RoutingResponseError(f"車の経路が見つかりません（{', '.join(codes)}）")
    legs = edges[0]["node"].get("legs") or []
    points: list[tuple[float, float]] = []
    for leg in legs:
        decoded = decode_polyline(_get(leg, "legGeometry", "points") or "")
        points.extend(decoded[1:] if points and decoded and decoded[0] == points[-1] else decoded)
    durations = [leg.get("duration") for leg in legs]
    return CarRoute(
        distance_m=round(sum(float(leg.get("distance") or 0.0) for leg in legs), 1),
        duration_s=sum(float(d) for d in durations)
        if all(d is not None for d in durations)
        else None,
        geometry=encode_polyline(points),
    )


def iso_duration(span: timedelta) -> str:
    """OTP の Duration（ISO 8601。例：PT3H → PT10800S）。1秒未満は切り上げ、最短1秒。"""
    seconds = max(1, math.ceil(span.total_seconds()))
    return f"PT{seconds}S"


def location_input(loc: Location, default_label: str) -> dict[str, Any]:
    """OTP の PlanLabeledLocationInput。"""
    return {
        "label": loc.label or default_label,
        "location": {"coordinate": {"latitude": loc.lat, "longitude": loc.lon}},
    }


class OtpRoutingEngine:
    implemented = True

    name = "otp"

    def __init__(
        self,
        base_url: str,
        *,
        client: httpx.Client | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        num_itineraries: int = DEFAULT_NUM_ITINERARIES,
        departures_per_search: int = DEPARTURES_PER_SEARCH,
        max_concurrent: int = MAX_CONCURRENT_REQUESTS,
    ) -> None:
        self._url = base_url.rstrip("/") + GRAPHQL_PATH
        self._client = client or httpx.Client()
        self._timeout = timeout_s
        self._num = num_itineraries
        self._departures = departures_per_search
        self._slots = threading.BoundedSemaphore(max_concurrent)

    def describe(self) -> DatasetStatus:
        return DatasetStatus(
            name="経路シナリオ",
            count=None,
            note=f"OpenTripPlanner {OTP_VERSION} に問い合わせ（シナリオは使わない）",
        )

    def _post(self, query: str, variables: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
        with self._slots:
            body = self._send(query, variables, self._timeout)
            if body.get("errors"):
                # 1回の計算で何百回も聞くので、たまたま失敗した1回で全部をやめないよう、
                # 1度だけ聞き直す（2度目も同じなら、読む側がエラーにする）
                body = self._send(query, variables, self._timeout)
            return body

    def _send(
        self, query: str, variables: Mapping[str, Any] | None, timeout_s: float
    ) -> Mapping[str, Any]:
        try:
            response = self._client.post(
                self._url,
                json={"query": query, "variables": dict(variables or {})},
                timeout=timeout_s,
            )
        except httpx.TimeoutException:
            raise RoutingTimeoutError(
                f"OpenTripPlanner が {timeout_s:g} 秒以内に応答しませんでした"
            ) from None
        except httpx.HTTPError as e:
            raise RoutingUnavailableError(
                f"OpenTripPlanner に繋がりません（{type(e).__name__}）"
            ) from None
        if response.status_code != 200:
            raise RoutingUnavailableError(
                f"OpenTripPlanner が HTTP {response.status_code} を返しました"
            )
        try:
            body = response.json()
        except ValueError:
            raise RoutingResponseError("OpenTripPlanner の応答が JSON ではありません") from None
        if not isinstance(body, Mapping):
            raise RoutingResponseError("OpenTripPlanner の応答の形が違います")
        return body

    def check(self) -> None:
        # 計算の順番待ちの列（_slots）には並ばない。並ぶと、混んでいるときに /health が遅れ、
        # 見張り役（deploy/healer）が「固まった」とまちがえて、計算中の API を再起動してしまう
        body = self._send(PING_QUERY, None, min(CHECK_TIMEOUT_S, self._timeout))
        if body.get("errors") or not isinstance(_get(body, "data", "feeds"), list):
            raise RoutingUnavailableError("OpenTripPlanner の状態確認に失敗しました")

    def transit_variables(
        self,
        origin: Location,
        destination: Location,
        time_mode: TimeMode,
        when: datetime,
        walk_options: WalkOptions,
    ) -> dict[str, Any]:
        if when.tzinfo is None or when.utcoffset() is None:
            raise ValueError("時刻はタイムゾーン付きで渡してください")
        key = "earliestDeparture" if time_mode is TimeMode.DEPART else "latestArrival"
        return {
            "origin": location_input(origin, DEFAULT_ORIGIN_NAME),
            "destination": location_input(destination, DEFAULT_DESTINATION_NAME),
            "dateTime": {key: when.isoformat()},
            "walkSpeed": walk_options.speed_mps,
            "first": self._num,
            "transitWalkReluctance": TRANSIT_WALK_RELUCTANCE,
        }

    def plan_transit(
        self,
        origin: Location,
        destination: Location,
        time_mode: TimeMode,
        when: datetime,
        walk_options: WalkOptions,
    ) -> list[Itinerary]:
        variables = self.transit_variables(origin, destination, time_mode, when, walk_options)
        body = self._post(TRANSIT_QUERY, variables)
        itineraries = transit_and_walk_from_response(
            body,
            origin_name=origin.label or DEFAULT_ORIGIN_NAME,
            destination_name=destination.label or DEFAULT_DESTINATION_NAME,
            walk_speed_mps=walk_options.speed_mps,
        )
        return within_walk_limit(itineraries, walk_options.max_distance_m)

    def search_departures(
        self,
        origin: Location,
        destination: Location,
        earliest: datetime,
        search_window: timedelta,
        walk_options: WalkOptions,
    ) -> DepartureSearch:
        variables = self.transit_variables(
            origin, destination, TimeMode.DEPART, earliest, walk_options
        )
        variables["searchWindow"] = iso_duration(search_window)
        variables["first"] = self._departures
        names = {
            "origin_name": origin.label or DEFAULT_ORIGIN_NAME,
            "destination_name": destination.label or DEFAULT_DESTINATION_NAME,
        }
        speed = walk_options.speed_mps
        limit = self._departures
        if walk_options.less_walking:
            variables["transitWalkReluctance"] = easy_walk_reluctance(walk_options)
            limit -= 1  # 自転車の経路が1本分を使う
            # 徒歩だけの経路は聞いていない（ふつうの探し方で分かっている）
            itineraries = itineraries_from_response(
                without_bicycle(self._post(EASY_QUERY, variables), "transit"),
                "transit",
                **names,
                walk_speed_mps=speed,
            )
        else:
            itineraries = transit_and_walk_from_response(
                self._post(DEPARTURES_QUERY, variables), **names, walk_speed_mps=speed
            )
        n_transit = sum(it.has_transit for it in itineraries)
        return DepartureSearch(
            itineraries=within_walk_limit(itineraries, walk_options.max_distance_m),
            # 歩く距離で絞る前に公共交通の経路が1本も無いか（時間帯の外の経路でも「ある」とみなす）
            none_in_window=n_transit == 0,
            complete=n_transit < limit,
            cut_off=n_transit >= limit,
        )

    def plan_car(self, origin: Location, destination: Location) -> CarRoute | None:
        body = self._post(
            CAR_QUERY,
            {
                "origin": location_input(origin, DEFAULT_ORIGIN_NAME),
                "destination": location_input(destination, DEFAULT_DESTINATION_NAME),
            },
        )
        return car_route_from_response(body)
