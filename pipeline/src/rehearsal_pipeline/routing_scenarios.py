"""偽物の経路エンジンが返すシナリオを、動いている OTP の結果から作る。

    make otp-build-sample && make otp-up
    make routing-scenarios      # = rehearsal-pipeline routing-scenarios --otp-url http://localhost:8080

架空町の家3軒 × 行き先7か所について、平日と土日の
「行き（家→行き先）」と「帰り（行き先→家）」を作る。
1日分の経路を集めるため、朝から夜まで出発時刻をずらしながら OTP に問い合わせる。

あわせて、OTP の応答そのもの（変換部分の単体テストの見本）を
data/fixtures/otp_responses/ に保存する。
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from rehearsal.adapters.routing.otp import (
    CAR_QUERY,
    GRAPHQL_PATH,
    OTP_VERSION,
    TRANSIT_QUERY,
    OtpRoutingEngine,
    location_input,
)
from rehearsal.adapters.routing.scenarios import (
    DayType,
    RoutingScenario,
    ScenarioPoint,
    dump_scenario,
    scenario_file_name,
)
from rehearsal.core.routing import DEFAULT_DESTINATION_NAME, DEFAULT_ORIGIN_NAME, merge_itineraries
from rehearsal.domain import Itinerary, Location, TimeMode, WalkOptions
from rehearsal.planning import collect_departures
from rehearsal.ports import RoutingEngine
from rehearsal_pipeline.fixtures import spec

# 見本の日（架空町の GTFS の期間 2026-04-01〜2027-03-31 の中）。平日は水曜日、土日は土曜日
REFERENCE_WEEKDAY = date(2027, 1, 13)
REFERENCE_WEEKEND = date(2027, 1, 16)
REFERENCE_DAYS: tuple[tuple[DayType, date], ...] = (
    ("weekday", REFERENCE_WEEKDAY),
    ("weekend", REFERENCE_WEEKEND),
)
DAY_START = time(4, 0)
DAY_END = time(23, 30)
# 見つからなかったときに、次に探し始める時刻までの間
EMPTY_STEP = timedelta(minutes=30)
# 歩く合計の上限で絞るのは偽物が問い合わせのときに行うので、保存するときは絞らない
UNLIMITED_WALK_M = 100_000.0
NOTE = "架空（SAMPLE）：架空町のグラフで OpenTripPlanner が出した経路。手で直さない"


@dataclass(frozen=True)
class Endpoint:
    id: str
    label: str
    lat: float
    lon: float

    def location(self) -> Location:
        return Location(lat=self.lat, lon=self.lon, label=self.label)

    def point(self) -> ScenarioPoint:
        return ScenarioPoint(id=self.id, label=self.label, lat=self.lat, lon=self.lon)


def sample_pairs() -> list[tuple[Endpoint, Endpoint]]:
    """（出発, 到着）の組：家→行き先（行き）と行き先→家（帰り）。"""
    homes = [Endpoint(h.id, h.label, h.lat, h.lon) for h in spec.HOMES]
    places = [Endpoint(p.id, p.name, p.lat, p.lon) for p in spec.PLACES]
    pairs = []
    for home in homes:
        for place in places:
            pairs.append((home, place))
            pairs.append((place, home))
    return pairs


def collect_day(
    engine: RoutingEngine,
    origin: Location,
    destination: Location,
    day: date,
    timezone: str,
    walk: WalkOptions,
) -> tuple[list[Itinerary], Itinerary | None]:
    """1日分の公共交通の経路（重なりなし・出発順）と、徒歩だけの経路1本を集める。"""
    tz = ZoneInfo(timezone)

    def collect(walk: WalkOptions) -> tuple[list[Itinerary], Itinerary | None]:
        return collect_departures(
            engine,
            origin,
            destination,
            earliest=datetime.combine(day, DAY_START, tzinfo=tz),
            latest=datetime.combine(day, DAY_END, tzinfo=tz),
            walk=walk,
            empty_step=EMPTY_STEP,
        )

    transit, walk_only = collect(walk)
    # 偽物の経路エンジンは探し方を区別しないので、あまり歩かない経路も一緒に入れておく
    easy, _ = collect(walk.model_copy(update={"less_walking": True}))
    return merge_itineraries(transit, easy), walk_only


def build_scenarios(
    engine: RoutingEngine,
    *,
    timezone: str,
    day: date = REFERENCE_WEEKDAY,
    day_type: DayType = "weekday",
    walk: WalkOptions | None = None,
    pairs: Iterable[tuple[Endpoint, Endpoint]] | None = None,
) -> list[RoutingScenario]:
    walk = walk or WalkOptions()
    query_walk = walk.model_copy(update={"max_distance_m": UNLIMITED_WALK_M})
    scenarios = []
    for origin, destination in pairs or sample_pairs():
        transit, walk_only = collect_day(
            engine, origin.location(), destination.location(), day, timezone, query_walk
        )
        scenarios.append(
            RoutingScenario(
                is_sample=True,
                note=NOTE,
                source=f"OpenTripPlanner {OTP_VERSION}",
                day_type=day_type,
                reference_date=day,
                origin=origin.point(),
                destination=destination.point(),
                walk_options=walk,
                transit_itineraries=transit,
                walk_only=walk_only,
            )
        )
    return scenarios


def write_scenarios(scenarios: Iterable[RoutingScenario], out_dir: Path) -> list[Path]:
    """シナリオを書き出す。前に作った *.json は消してから書く（古いものを残さない）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.json"):
        old.unlink()
    written = []
    for s in scenarios:
        path = out_dir / scenario_file_name(s.day_type, s.origin.id, s.destination.id)
        path.write_text(dump_scenario(s), encoding="utf-8", newline="\n")
        written.append(path)
    return written


@dataclass(frozen=True)
class ResponseSample:
    """保存する OTP の応答の見本（ファイル名に SAMPLE を入れる）。"""

    file_name: str
    origin_id: str
    destination_id: str
    kind: str  # transit / car
    time_mode: TimeMode = TimeMode.DEPART
    clock: time = time(8, 0)


RESPONSE_SAMPLES: tuple[ResponseSample, ...] = (
    # 坂の上の家→病院：徒歩だけ（標高あり）と、坂下からバス（運賃あり）
    ResponseSample(
        "transit_home-hill_hosp-1_depart0800_SAMPLE.json", "home-hill", "hosp-1", "transit"
    ),
    # 奥集落の家→病院を 17 時着で：公共交通は WALKING_BETTER_THAN_TRANSIT で消える例
    ResponseSample(
        "transit_home-hamlet_hosp-1_arrive1700_SAMPLE.json",
        "home-hamlet",
        "hosp-1",
        "transit",
        TimeMode.ARRIVE,
        time(17, 0),
    ),
    ResponseSample("car_home-hill_hosp-1_SAMPLE.json", "home-hill", "hosp-1", "car"),
)


def save_otp_responses(
    base_url: str, out_dir: Path, *, timezone: str, day: date = REFERENCE_WEEKDAY
) -> list[Path]:
    """RESPONSE_SAMPLES の問い合わせを OTP に送り、応答をそのまま保存する。"""
    endpoints = {e.id: e for pair in sample_pairs() for e in pair}
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    with httpx.Client() as client:
        engine = OtpRoutingEngine(base_url, client=client)
        for sample in RESPONSE_SAMPLES:
            origin = endpoints[sample.origin_id].location()
            destination = endpoints[sample.destination_id].location()
            if sample.kind == "car":
                query = CAR_QUERY
                variables = {
                    "origin": location_input(origin, DEFAULT_ORIGIN_NAME),
                    "destination": location_input(destination, DEFAULT_DESTINATION_NAME),
                }
            else:
                query = TRANSIT_QUERY
                when = datetime.combine(day, sample.clock, tzinfo=ZoneInfo(timezone))
                variables = engine.transit_variables(
                    origin, destination, sample.time_mode, when, WalkOptions()
                )
            response = client.post(
                base_url.rstrip("/") + GRAPHQL_PATH,
                json={"query": query, "variables": variables},
                timeout=30,
            )
            response.raise_for_status()
            path = out_dir / sample.file_name
            text = json.dumps(response.json(), ensure_ascii=False, indent=1) + "\n"
            path.write_text(text, encoding="utf-8", newline="\n")
            written.append(path)
    return written
