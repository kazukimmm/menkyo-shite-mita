"""「車なしの1週間」の組み立て役。

経路は引数の Planners（RoutingEngine を包んだ関数）で求める。行きと帰りの問い合わせは
1回にまとめて渡すので、包む側で並列に問い合わせられる。タクシーの道のりも同じようにまとめて求める。

流れ：基準週 → 行き先の候補 → 経路（行き・帰り）→ 曜日ごとの判定 → 割り当て
      → タクシー → 費用・家族の負担・やること・前提
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Hashable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from itertools import pairwise, permutations

from rehearsal.core.base_week import select_base_week, timetable_key
from rehearsal.core.burden import family_burden, travel_by
from rehearsal.core.candidates import select_candidates
from rehearsal.core.cost import week_cost
from rehearsal.core.rail_fares import RailFareTable, apply_rail_fares
from rehearsal.core.round_trip import (
    DayOutcome,
    Memo,
    assess_day,
    assess_day_around,
    at_minutes,
    family_day,
    weekday_of,
)
from rehearsal.core.routing import merge_itineraries, shift_itinerary
from rehearsal.core.slope import MSG_NO_ELEVATION
from rehearsal.core.support import (
    MSG_UNSCOPED,
    Eligibility,
    HomeArea,
    applies_to_cost,
    check_eligibility,
    fare_pieces,
    missing_scope,
    one_time_supports,
    summarize_support_rules,
    support_uses,
)
from rehearsal.core.taxi import taxi_fare_yen
from rehearsal.core.taxi_summary import high_cost_reason, taxi_rides
from rehearsal.core.todo import Alternative, build_todo
from rehearsal.core.weekly import ErrandDays, assign_week
from rehearsal.domain import (
    CarRoute,
    Itinerary,
    Leg,
    LegMode,
    Location,
    NearbyPlace,
    Place,
    SupportRule,
    TaxiFare,
    WalkOptions,
)
from rehearsal.domain.place import hhmm_to_minutes
from rehearsal.domain.region import OnDemandService
from rehearsal.domain.rehearsal import (
    AGE_RANGES,
    REACHED,
    STATUS_ORDER,
    BaseWeekInfo,
    CarQuery,
    DayPlan,
    Direction,
    Errand,
    ErrandResult,
    GeoPoint,
    RehearsalRequest,
    RehearsalResult,
    RehearsalSettings,
    ServiceCalendar,
    SkippedWeek,
    Status,
    TravelBy,
    TripQuery,
    Visit,
)

TransitPlanFn = Callable[[Sequence[TripQuery]], Mapping[str, Sequence[Itinerary]]]
CarPlanFn = Callable[[Sequence[CarQuery]], Mapping[str, CarRoute | None]]

HOME_LABEL = "自宅"
MSG_FARE_UNKNOWN = (
    "運賃不明の区間あり：その区間の運賃は費用に入れていない（実際の費用はこれより高い）"
)
# 仮：docs/open-questions.md #69
MSG_NO_CAR_ROAD = (
    "タクシー代が概算の区間あり：地図の上で車の道がつながらないので、"
    "直線距離の {ratio:g} 倍を道のりとみなし、{source} の運賃で計算した"
)
MSG_UNKNOWN_HOURS = "営業時間が分からない行き先は {start}〜{end} に開いているとした"


@dataclass(frozen=True)
class Planners:
    """経路を求める関数（RoutingEngine を包んだもの）。キーごとの結果を返す。"""

    transit: TransitPlanFn
    car: CarPlanFn
    # あまり歩かず急な坂も避ける経路（時間がかかるので、要る日だけ聞く）。None なら聞かない
    less_walking: TransitPlanFn | None = None


@dataclass(frozen=True)
class RehearsalContext:
    """地域とデータ（呼び出す側が読み込んで渡す）。"""

    places: Sequence[Place]
    support_rules: Sequence[SupportRule]  # 住んでいる市町村と県全域のルール
    support_table_empty: bool
    taxi_fare: TaxiFare
    home_municipality_code: str | None
    prefecture_wide_code: str
    holidays: Collection[date]
    calendar: ServiceCalendar | None
    tz: tzinfo
    # 自宅と行き先の近くで使える時刻表だけの運行日（同じ時刻表の日の使い回しに使う）。
    # None なら calendar を使う
    trip_calendar: ServiceCalendar | None = None
    # 画面の文に使う名前
    home_municipality_name: str = ""
    prefecture_name: str = ""
    # 鉄道が計算に入っているか（費用が大きい理由の文に使う）
    rail_included: bool = True
    # 鉄道の駅と駅の運賃表。None なら経路計算の答えの運賃のまま
    rail_fares: RailFareTable | None = None
    # 自宅の市町村にある、予約して乗る乗り物（時刻は計算に入っていない）
    on_demand: Sequence[OnDemandService] = ()


def trip_key(direction: Direction, place_id: str, day: date) -> str:
    return f"{direction.value}|{place_id}|{day.isoformat()}"


def _place_of(key: str) -> str:
    return key.split("|")[1]


def needs_less_walking(outcome: DayOutcome, wait_minutes: float) -> bool:
    """あまり歩かない経路も探す日か（行けない・片道だけの日と、待ちの長い日）。"""
    if not outcome.assessment.available:
        return False
    if outcome.assessment.status is not Status.GREEN:
        return True
    plans = [p for p in (outcome.outbound, outcome.return_trip) if p is not None]
    return sum(p.wait_minutes for p in plans) >= wait_minutes


def has_unreached(week: Sequence[DayPlan], errands: Sequence[ErrandResult]) -> bool:
    """公共交通と歩き（と家族の車）だけでは済まない用事が、1週間に1回でもあるか。"""
    return any(e.unassigned > 0 for e in errands) or any(
        v.status not in REACHED for d in week for v in d.visits
    )


def car_key(direction: Direction, place_id: str) -> str:
    return f"{direction.value}|{place_id}"


def place_location(place: Place) -> Location:
    return Location(lat=place.lat, lon=place.lon, label=place.name)


def open_on(place: Place, day: date) -> bool:
    return place.open_windows is None or weekday_of(day) in place.open_windows


@dataclass(frozen=True)
class TripQueries:
    """経路の問い合わせと、問い合わせずに別の日の結果を日付だけずらして使う分。"""

    queries: list[TripQuery]
    copies: dict[str, tuple[str, timedelta]]  # キー → (問い合わせたキー, ずらす日数)

    def source(self, key: str) -> str:
        """この日の経路を、実際に問い合わせたキー。"""
        return self.copies[key][0] if key in self.copies else key


def build_trip_queries(
    places: Sequence[Place],
    week: Sequence[date],
    home: Location,
    settings: RehearsalSettings,
    tz: tzinfo,
    calendar: ServiceCalendar | None = None,
) -> TripQueries:
    """行き先ごと・日ごとに、行き（家→行き先）と帰り（行き先→家）の問い合わせ。休みの日は除く。

    時刻表が同じ日（timetable_key が同じで、時差も同じ日）は、その行き先の最初の日だけ問い合わせ、
    ほかの日は copies に入れる（平日の5日なら1日分で済む）。
    """
    walk = WalkOptions(speed_mps=settings.walk_speed_mps, max_distance_m=settings.query_max_walk_m)
    start, limit = hhmm_to_minutes(settings.day_start), hhmm_to_minutes(settings.return_limit)
    queries: list[TripQuery] = []
    copies: dict[str, tuple[str, timedelta]] = {}
    for place in places:
        there = place_location(place)
        first_day: dict[Hashable, date] = {}
        for day in week:
            if not open_on(place, day):
                continue
            earliest, latest = at_minutes(day, start, tz), at_minutes(day, limit, tz)
            same = (timetable_key(calendar, day), earliest.utcoffset(), latest.utcoffset())
            source = first_day.setdefault(same, day)
            for direction, origin, destination in (
                (Direction.OUTBOUND, home, there),
                (Direction.RETURN, there, home),
            ):
                key = trip_key(direction, place.id, day)
                if source != day:
                    copies[key] = (trip_key(direction, place.id, source), day - source)
                    continue
                queries.append(
                    TripQuery(
                        key=key,
                        origin=origin,
                        destination=destination,
                        earliest=earliest,
                        latest=latest,
                        walk=walk,
                    )
                )
    return TripQueries(queries=queries, copies=copies)


def with_copies(
    results: Mapping[str, Sequence[Itinerary]], copies: Mapping[str, tuple[str, timedelta]]
) -> dict[str, Sequence[Itinerary]]:
    """問い合わせた日の結果を、時刻表が同じ日へ日付だけずらして写す。"""
    out = dict(results)
    for key, (source, delta) in copies.items():
        if source in results:
            out[key] = [shift_itinerary(it, delta) for it in results[source]]
    return out


M_PER_KM = 1000.0
S_PER_HOUR = 3600.0


def car_seconds(route: CarRoute, fallback_kmh: float) -> float:
    """車の所要時間。経路エンジンが出さなければ、道のりと速さから見積もる。"""
    if route.duration_s is not None:
        return route.duration_s
    return round(route.distance_m / (fallback_kmh * M_PER_KM / S_PER_HOUR))


def taxi_leg(
    leg_id: str,
    route: CarRoute | None,
    *,
    straight_m: float,
    fallback_kmh: float,
    outbound: bool,
    errand_start: datetime,
    errand_end: datetime,
    origin: str,
    destination: str,
    fare: TaxiFare,
    from_municipality_code: str | None = None,
    to_municipality_code: str | None = None,
) -> Leg:
    """タクシーの区間。車の道がつながらない（route が None）ときは、概算にする。

    仮：道のりは直線距離の fare.detour_ratio 倍、時間は車の速さから。docs/open-questions.md #69
    """
    known = route or CarRoute(distance_m=straight_m * fare.detour_ratio, geometry="")
    ride = timedelta(seconds=car_seconds(known, fallback_kmh))
    start = errand_start - ride if outbound else errand_end
    return Leg(
        id=leg_id,
        mode=LegMode.TAXI,
        from_name=origin,
        to_name=destination,
        start_time=start,
        end_time=start + ride,
        distance_m=round(known.distance_m, 1),
        geometry=known.geometry,
        fare_yen=taxi_fare_yen(known.distance_m, fare),
        fare_estimated=route is None,
        from_municipality_code=from_municipality_code,
        to_municipality_code=to_municipality_code,
    )


@dataclass(frozen=True)
class _Errand:
    errand_id: str
    candidates: list[NearbyPlace]
    outcomes: dict[str, dict[date, DayOutcome]]  # 行き先 → 日 → 公共交通で行けるかの判定
    primary: NearbyPlace | None  # 代表の行き先（choose_primary）


def visits_per_week(errand: Errand) -> int:
    """1週間の予定に入れる回数。曜日を決めた用事は、その曜日の数。"""
    if errand.weekdays:
        return len(set(errand.weekdays))
    return errand.times_per_week


def choose_primary(
    candidates: Sequence[NearbyPlace],
    statuses: Mapping[str, Mapping[date, Status]],
    *,
    times: int,
    fixed: Collection[date] | None = None,
) -> NearbyPlace | None:
    """代表の行き先：候補（近い順）のうち、バス・列車と歩きで行きやすい所。

    予定に入れる回数だけ良い日から（曜日を決めた用事はその曜日で）数えて、
    行けない回数が少ない → 片道だけの回数が少ない → 近い、の順に選ぶ。
    statuses は 行き先 → 用事ができる日 → 判定。休みで入れられない回は「行けない」と数える。
    行き先を指定した用事は候補が1つなので、それになる。
    """

    def difficulty(n: NearbyPlace) -> tuple[int, int]:
        by_day = statuses[n.place.id]
        if fixed is None:
            used = sorted(by_day.values(), key=STATUS_ORDER.__getitem__)[:times]
            wanted = times
        else:
            used = [by_day[d] for d in fixed if d in by_day]
            wanted = len(fixed)
        closed = wanted - len(used)
        return closed + used.count(Status.RED), used.count(Status.YELLOW)

    # min は同じ値なら先のもの（近いほう）を返す
    return min(candidates, key=difficulty, default=None)


type Span = tuple[datetime, datetime]
# これより多い用事が同じ日にあるときは、並べ替えを全部は試さず、用事の始まる順だけにする
MAX_ERRANDS_TO_REORDER = 4


def _span(outcome: DayOutcome, ride: timedelta) -> Span:
    """家を出てから帰るまで。送迎かタクシーの片道は ride かかるとみる。"""
    a = outcome.assessment
    assert a.errand_start is not None and a.errand_end is not None
    out, back = outcome.outbound, outcome.return_trip
    return (
        out.start_time if out else a.errand_start - ride,
        back.end_time if back else a.errand_end + ride,
    )


def _overlapping(spans: Sequence[Span]) -> bool:
    ordered = sorted(spans)
    return any(b[0] < a[1] for a, b in pairwise(ordered))


def without_overlap(
    outcomes: Sequence[DayOutcome],
    rides: Sequence[timedelta],
    refit: Callable[[int, tuple[Span, ...]], DayOutcome | None],
) -> list[DayOutcome]:
    """同じ日の用事を、出かけている時間が重ならない行き方に選び直す。

    用事ごとにいちばん良い行き方を選ぶと、同じ時間に2か所へ行く予定になることがある。
    1つ目はそのまま、2つ目からは空いている時間で選び直す。順番を全部試し、出かけている時間の
    合計がいちばん短いものを使う。行ける・行けないの判定が変わる組は使わない。
    重ならない組が無ければ、元のまま（画面が「時間が重なっています」と注意を出す）。
    """
    if not _overlapping([_span(o, r) for o, r in zip(outcomes, rides, strict=True)]):
        return list(outcomes)
    indexes = sorted(range(len(outcomes)), key=lambda i: (_span(outcomes[i], rides[i]), i))
    orders = permutations(indexes) if len(indexes) <= MAX_ERRANDS_TO_REORDER else [tuple(indexes)]
    best: tuple[timedelta, dict[int, DayOutcome]] | None = None
    for order in orders:
        picked: dict[int, DayOutcome] = {}
        busy: tuple[Span, ...] = ()
        for i in order:
            choice = refit(i, busy) if busy else outcomes[i]
            if choice is None or choice.assessment.status is not outcomes[i].assessment.status:
                break
            picked[i] = choice
            busy = (*busy, _span(choice, rides[i]))
        else:
            away = sum((end - start for start, end in busy), timedelta(0))
            if best is None or away < best[0]:
                best = (away, picked)
    return list(outcomes) if best is None else [best[1][i] for i in range(len(outcomes))]


def run_rehearsal(
    request: RehearsalRequest,
    settings: RehearsalSettings,
    context: RehearsalContext,
    planners: Planners,
    memo: Memo | None = None,
) -> RehearsalResult:
    """memo：経路を変えずに何度も計算するとき（案を試すとき）だけ渡す。"""
    tz = context.tz
    base = select_base_week(
        context.calendar,
        context.holidays,
        settings.base_week_start,
        settings.base_week_search_weeks,
    )
    week = base.dates
    assumptions = [
        f"基準週：{week[0].isoformat()}〜{week[-1].isoformat()}",
        *base.assumptions,
        f"歩く速さ {settings.walk_speed_mps:g} m/秒、"
        f"上り坂 1m ごとに {settings.uphill_seconds_per_meter:g} 秒を足す",
        f"急坂：勾配 {settings.steep_grade_percent:g}% 以上が "
        f"{settings.steep_min_length_m:g}m 以上続くところ",
        f"帰宅の限度 {settings.return_limit}、1日の用事は {settings.max_errands_per_day} 件まで",
        "費用は、この1週間に乗った分をそのまま足した額（月には直していない）",
    ]
    home = Location(lat=request.home.lat, lon=request.home.lon, label=HOME_LABEL)

    # 1. 行き先の候補
    candidates: list[list[NearbyPlace]] = []
    for i, errand in enumerate(request.errands):
        found = select_candidates(
            context.places,
            request.home,
            errand.category,
            limit=settings.candidates_per_category,
            max_distance_m=settings.candidate_max_distance_m,
            place_id=errand.place_id,
        )
        if not found:
            assumptions.append(f"用事{i + 1}：行き先が見つからない（{errand.category.value}）")
        candidates.append(found)
    places = list({n.place.id: n.place for found in candidates for n in found}.values())
    if any(p.open_windows is None for p in places):
        w = settings.default_open_window
        assumptions.append(MSG_UNKNOWN_HOURS.format(start=w.start, end=w.end))

    # 2. 経路（行きと帰りをまとめて問い合わせる）
    trip_calendar = context.trip_calendar or context.calendar
    trips = build_trip_queries(places, week, home, settings, tz, trip_calendar)
    found_trips = planners.transit(trips.queries)

    def with_fares(found: Mapping[str, Sequence[Itinerary]]) -> dict[str, Sequence[Itinerary]]:
        table = context.rail_fares
        if table is None:
            return dict(found)
        return {k: [apply_rail_fares(i, table) for i in v] for k, v in found.items()}

    found_trips = with_fares(found_trips)
    results = with_copies(found_trips, trips.copies)

    # 3. 曜日ごとの判定
    def served(direction: Direction, place_id: str) -> bool:
        return any(
            it.has_transit
            for day in week
            for it in results.get(trip_key(direction, place_id, day), [])
        )

    served_in_week = {
        p.id: (served(Direction.OUTBOUND, p.id), served(Direction.RETURN, p.id)) for p in places
    }

    def assess(i: int, place: Place) -> dict[date, DayOutcome]:
        return {
            day: assess_day(
                errand=request.errands[i],
                place=place,
                day=day,
                outbound=results.get(trip_key(Direction.OUTBOUND, place.id, day), []),
                returns=results.get(trip_key(Direction.RETURN, place.id, day), []),
                walk=request.walk,
                settings=settings,
                tz=tz,
                id_prefix=f"e{i + 1}-{place.id}-{day:%Y%m%d}",
                served_in_week=served_in_week[place.id],
                memo=memo,
            )
            for day in week
        }

    assessed = {
        (i, n.place.id): assess(i, n.place) for i, found in enumerate(candidates) for n in found
    }
    if planners.less_walking is not None:
        # 行けない日と待ちの長い日だけ、あまり歩かない経路も探して判定し直す
        again = {
            trips.source(trip_key(direction, place_id, day))
            for (_, place_id), days in assessed.items()
            for day, o in days.items()
            if needs_less_walking(o, settings.less_walking_search_wait_minutes)
            for direction in Direction
        }
        walkable = {"walkable_m": float(request.walk.max_meters)}
        easy_queries = [
            q.model_copy(update={"walk": q.walk.model_copy(update=walkable)})
            for q in trips.queries
            if q.key in again
        ]
        more = with_fares(planners.less_walking(easy_queries))
        found_trips |= {k: merge_itineraries(found_trips.get(k, []), v) for k, v in more.items()}
        results = with_copies(found_trips, trips.copies)
        changed = {p.id for p in places if any(more.get(k) for k in again if _place_of(k) == p.id)}
        for place_id in changed:
            served_in_week[place_id] = (
                served(Direction.OUTBOUND, place_id),
                served(Direction.RETURN, place_id),
            )
        for i, found in enumerate(candidates):
            for n in found:
                if n.place.id in changed:
                    assessed[(i, n.place.id)] = assess(i, n.place)

    # 家族が送れる日は、公共交通で行けるときも家族の車を使う
    family_dates = {d for d in week if weekday_of(d) in request.family_pickup_days}

    def usable_days(days: Mapping[date, DayOutcome]) -> dict[date, Status]:
        """用事ができる日と、その日の行き方。"""
        return {
            d: Status.FAMILY if d in family_dates else o.assessment.status
            for d, o in days.items()
            if o.assessment.available
        }

    errands: list[_Errand] = []
    for i, (errand, found) in enumerate(zip(request.errands, candidates, strict=True)):
        errand_id = f"e{i + 1}"
        outcomes = {n.place.id: assessed[(i, n.place.id)] for n in found}
        primary = choose_primary(
            found,
            {place_id: usable_days(days) for place_id, days in outcomes.items()},
            times=visits_per_week(errand),
            fixed=[d for d in week if weekday_of(d) in errand.weekdays]
            if errand.weekdays
            else None,
        )
        if primary is not None and primary is not found[0]:
            assumptions.append(
                f"用事{i + 1}：いちばん近い「{found[0].place.name}」より、"
                f"バス・列車と歩きで行きやすい「{primary.place.name}」を選んだ"
            )
        errands.append(_Errand(errand_id, found, outcomes, primary))

    # 4. 割り当て
    plan = assign_week(
        [
            ErrandDays(
                errand_id=e.errand_id,
                times=visits_per_week(r) if e.primary else 0,
                statuses=usable_days(e.outcomes[e.primary.place.id] if e.primary else {}),
                fixed=frozenset(d for d in week if weekday_of(d) in r.weekdays)
                if r.weekdays
                else None,
            )
            for e, r in zip(errands, request.errands, strict=True)
        ],
        week,
        max_per_day=settings.max_errands_per_day,
    )

    planned: dict[tuple[str, date], DayOutcome] = {}  # (用事, 日) → 予定に入れる行き方
    for e, r in zip(errands, request.errands, strict=True):
        for day in plan.days[e.errand_id]:
            assert e.primary is not None
            o: DayOutcome | None = e.outcomes[e.primary.place.id][day]
            if day in family_dates:
                o = family_day(
                    errand=r,
                    place=e.primary.place,
                    day=day,
                    walk=request.walk,
                    settings=settings,
                    tz=tz,
                )
            assert o is not None  # ほかの用事（busy）を渡していないので、必ずある
            planned[(e.errand_id, day)] = o

    # 同じ日の用事は、時間が重ならない行き方に選び直す
    for day in week:
        same_day = [
            (e, r, e.primary)
            for e, r in zip(errands, request.errands, strict=True)
            if e.primary is not None and day in plan.days[e.errand_id]
        ]
        if len(same_day) < 2:
            continue
        rides = [
            timedelta(
                seconds=round(
                    n.distance_m
                    * context.taxi_fare.detour_ratio
                    / (settings.taxi_speed_kmh * M_PER_KM / S_PER_HOUR)
                )
            )
            for _, _, n in same_day
        ]

        def refit(
            i: int,
            busy: tuple[Span, ...],
            day: date = day,
            same_day: list[tuple[_Errand, Errand, NearbyPlace]] = same_day,
            rides: list[timedelta] = rides,
        ) -> DayOutcome | None:
            e, errand, n = same_day[i]
            if day in family_dates:
                return family_day(
                    errand=errand,
                    place=n.place,
                    day=day,
                    walk=request.walk,
                    settings=settings,
                    tz=tz,
                    busy=busy,
                    ride=rides[i],
                )
            return assess_day_around(
                errand=errand,
                place=n.place,
                day=day,
                outbound=results.get(trip_key(Direction.OUTBOUND, n.place.id, day), []),
                returns=results.get(trip_key(Direction.RETURN, n.place.id, day), []),
                walk=request.walk,
                settings=settings,
                tz=tz,
                id_prefix=f"{e.errand_id}-{n.place.id}-{day:%Y%m%d}",
                served_in_week=served_in_week[n.place.id],
                busy=busy,
                ride=rides[i],
                memo=memo,
            )

        before = [planned[(e.errand_id, day)] for e, _, _ in same_day]
        for (e, _, n), fitted in zip(same_day, without_overlap(before, rides, refit), strict=True):
            planned[(e.errand_id, day)] = fitted
            if day not in family_dates:
                e.outcomes[n.place.id][day] = fitted

    # 5. 予定（タクシーの道のりはまとめて問い合わせる）
    chosen: list[tuple[_Errand, NearbyPlace, date, DayOutcome]] = []
    for e in errands:
        if e.primary is None:
            continue
        for day in plan.days[e.errand_id]:
            chosen.append((e, e.primary, day, planned[(e.errand_id, day)]))
    car_needs = {
        car_key(direction, n.place.id): (direction, n.place)
        for _, n, day, o in chosen
        for direction, trip in ((Direction.OUTBOUND, o.outbound), (Direction.RETURN, o.return_trip))
        if trip is None and day not in family_dates
    }
    car_routes = (
        planners.car(
            [
                CarQuery(
                    key=key,
                    origin=home if d is Direction.OUTBOUND else place_location(p),
                    destination=place_location(p) if d is Direction.OUTBOUND else home,
                )
                for key, (d, p) in car_needs.items()
            ]
        )
        if car_needs
        else {}
    )

    legs: dict[str, Leg] = {}
    ridden: list[Leg] = []
    visits_by_day: dict[date, list[Visit]] = {d: [] for d in week}
    missing_elevation = fare_unknown = no_car_road = False
    for e, n, day, o in chosen:
        a = o.assessment
        assert a.errand_start is not None and a.errand_end is not None
        by_family = day in family_dates
        out_by = travel_by(o.outbound is not None, by_family)
        ret_by = travel_by(o.return_trip is not None, by_family)
        visit_legs = list(o.legs)
        taxi_ids: dict[Direction, str] = {}
        prefix = f"{e.errand_id}-{n.place.id}-{day:%Y%m%d}"
        for direction, by in ((Direction.OUTBOUND, out_by), (Direction.RETURN, ret_by)):
            if by is not TravelBy.TAXI:
                continue
            route = car_routes[car_key(direction, n.place.id)]
            outbound = direction is Direction.OUTBOUND
            home_code, there_code = context.home_municipality_code, n.place.municipality_code
            leg = taxi_leg(
                f"{prefix}-{'out' if outbound else 'ret'}-taxi",
                route,
                straight_m=n.distance_m,
                fallback_kmh=settings.taxi_speed_kmh,
                outbound=outbound,
                errand_start=a.errand_start,
                errand_end=a.errand_end,
                origin=HOME_LABEL if outbound else n.place.name,
                destination=n.place.name if outbound else HOME_LABEL,
                fare=context.taxi_fare,
                from_municipality_code=home_code if outbound else there_code,
                to_municipality_code=there_code if outbound else home_code,
            )
            no_car_road |= route is None
            visit_legs.append(leg)
            taxi_ids[direction] = leg.id
        for leg in visit_legs:
            legs[leg.id] = leg
            ridden.append(leg)
        missing_elevation |= o.missing_elevation
        fare_unknown |= o.fare_unknown
        visits_by_day[day].append(
            Visit(
                errand_id=e.errand_id,
                category=n.place.category,
                place_id=n.place.id,
                place_name=n.place.name,
                status=a.status,
                reasons=a.reasons,
                errand_start=a.errand_start,
                errand_end=a.errand_end,
                outbound_by=out_by,
                return_by=ret_by,
                outbound=o.outbound,
                return_trip=o.return_trip,
                outbound_taxi_leg_id=taxi_ids.get(Direction.OUTBOUND),
                return_taxi_leg_id=taxi_ids.get(Direction.RETURN),
            )
        )
    week_plan = [
        DayPlan(
            date=d,
            weekday=weekday_of(d),
            family_pickup=d in family_dates,
            visits=sorted(visits_by_day[d], key=lambda v: (v.errand_start, v.errand_id)),
        )
        for d in week
    ]
    if missing_elevation:
        assumptions.append(MSG_NO_ELEVATION)
    if fare_unknown:
        assumptions.append(MSG_FARE_UNKNOWN)
    if no_car_road:
        fare = context.taxi_fare
        assumptions.append(MSG_NO_CAR_ROAD.format(ratio=fare.detour_ratio, source=fare.source))

    # 6. 支援と費用
    summary = summarize_support_rules(
        list(context.support_rules), table_is_empty=context.support_table_empty
    )
    assumptions += summary.assumptions
    eligibility = [
        (
            rule,
            check_eligibility(
                rule,
                age_range=AGE_RANGES[request.age_group],
                home_municipality_code=context.home_municipality_code,
                prefecture_wide_code=context.prefecture_wide_code,
            ),
        )
        for rule in summary.rules
    ]
    cost_rules = [
        r for r, res in eligibility if res.status is Eligibility.ELIGIBLE and applies_to_cost(r)
    ]
    unscoped = [r.support_id for r in cost_rules if missing_scope(r)]
    if unscoped:
        assumptions.append(f"{MSG_UNSCOPED}：{', '.join(unscoped)}")
    not_in_cost = [
        r.support_id
        for r, res in eligibility
        if res.status is Eligibility.ELIGIBLE
        and r.usable_for_cost
        and not r.needs_review
        and not applies_to_cost(r)
    ]
    if not_in_cost:
        assumptions.append(f"費用に入れていない支援（種類が対象外）：{', '.join(not_in_cost)}")
    cost = week_cost(
        ridden,
        cost_rules,
        round_unit_yen=settings.fare_round_unit_yen,
    )

    pieces = [p for leg in ridden for p in fare_pieces(leg)]

    # 7. 結果
    errand_results = []
    alternatives = []
    for e, r in zip(errands, request.errands, strict=True):
        primary = e.primary
        days = e.outcomes[primary.place.id] if primary else {}
        times = visits_per_week(r)
        unassigned = plan.unassigned[e.errand_id] if primary else times
        if unassigned:
            assumptions.append(f"{e.errand_id}：1週間に入れられなかった回数 {unassigned}")
        errand_results.append(
            ErrandResult(
                errand_id=e.errand_id,
                category=r.category,
                place_id=primary.place.id if primary else None,
                place_name=primary.place.name if primary else None,
                distance_m=round(primary.distance_m, 1) if primary else None,
                place_location=GeoPoint(lat=primary.place.lat, lon=primary.place.lon)
                if primary
                else None,
                candidate_place_ids=[n.place.id for n in e.candidates],
                times_per_week=times,
                days=[days[d].assessment for d in week] if primary else [],
                assigned_days=plan.days.get(e.errand_id, []),
                unassigned=unassigned,
            )
        )
        alt = suggest_alternative(
            e,
            r.place_id is not None,
            [d for d in plan.days.get(e.errand_id, []) if d not in family_dates],
            days_fixed=r.weekdays is not None,
        )
        if alt is not None:
            alternatives.append(alt)

    # 割り当てなかった日の判定の経路も、地図で「なぜその色か」を見せるために返す
    for e in errands:
        if e.primary is None:
            continue
        for o in e.outcomes[e.primary.place.id].values():
            for leg in o.legs:
                legs.setdefault(leg.id, leg)

    return RehearsalResult(
        base_week=BaseWeekInfo(
            start=week[0],
            end=week[-1],
            skipped=[
                SkippedWeek(monday=m, reason=r)
                for m, r in zip(base.skipped_weeks, base.skip_reasons, strict=True)
            ],
            uses_service_calendar=context.calendar is not None,
        ),
        week=week_plan,
        errands=errand_results,
        legs=list(legs.values()),
        week_cost=cost,
        family_burden=family_burden(week_plan),
        todo=build_todo(
            eligibility,
            cost.savings_yen,
            alternatives,
            home=HomeArea(
                municipality_code=context.home_municipality_code,
                municipality_name=context.home_municipality_name,
                prefecture_wide_code=context.prefecture_wide_code,
                prefecture_name=context.prefecture_name,
            ),
            used_agency_ids={p.agency_id for p in pieces if p.agency_id is not None},
            on_demand=context.on_demand if has_unreached(week_plan, errand_results) else (),
        ),
        taxi_rides=taxi_rides(week_plan, legs),
        high_cost_reason=high_cost_reason(
            cost,
            week_plan,
            legs,
            threshold_yen=settings.high_cost_yen,
            rail_included=context.rail_included,
        ),
        one_time_supports=one_time_supports(eligibility, context.home_municipality_code),
        support_uses=support_uses(eligibility, pieces, cost.applied_support_ids),
        assumptions=assumptions,
    )


def suggest_alternative(
    errand: _Errand, place_fixed: bool, assigned: Sequence[date], days_fixed: bool = False
) -> Alternative | None:
    """赤の日に割り当てた用事に、緑の日が割り当てた回数以上ある別の候補を1つ選ぶ。
    いちばん緑の日が多いもの（同じなら近いもの）。行き先を指定した用事には出さない（仮）。
    曜日を決めた用事（days_fixed）には、その曜日がすべて緑の候補だけを出す。"""
    primary = errand.primary
    if primary is None or place_fixed:
        return None
    outcomes = errand.outcomes[primary.place.id]
    if not any(outcomes[d].assessment.status is Status.RED for d in assigned):
        return None
    best: tuple[int, NearbyPlace, list[date]] | None = None
    for n in errand.candidates:
        if n is primary:
            continue
        greens = [
            d for d, o in errand.outcomes[n.place.id].items() if o.assessment.status is Status.GREEN
        ]
        if days_fixed and not set(assigned) <= set(greens):
            continue
        if len(greens) >= len(assigned) and (best is None or len(greens) > best[0]):
            best = (len(greens), n, sorted(greens))
    if best is None:
        return None
    _, n, greens = best
    return Alternative(
        errand_id=errand.errand_id,
        category=n.place.category,
        current_place_name=primary.place.name,
        place_id=n.place.id,
        place_name=n.place.name,
        green_days=greens,
    )
