"""「車なしの1週間」の入力（RehearsalRequest）・設定（RehearsalSettings）・出力（RehearsalResult）。"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Annotated

from pydantic import AwareDatetime, Field, model_validator

from rehearsal.domain.common import Frozen, Latitude, Longitude
from rehearsal.domain.place import HhMm, PlaceCategory, TimeWindow, Weekday
from rehearsal.domain.routing import Leg, LegMode, Location, WalkOptions

# --- 入力 ---


class AgeGroup(StrEnum):
    UNDER_65 = "under_65"
    AGE_65_74 = "65_74"
    AGE_75_84 = "75_84"
    AGE_85_PLUS = "85_plus"


# 年齢の区分 → (下限, 上限)。上限 None は上限なし
AGE_RANGES: dict[AgeGroup, tuple[int, int | None]] = {
    AgeGroup.UNDER_65: (0, 64),
    AgeGroup.AGE_65_74: (65, 74),
    AgeGroup.AGE_75_84: (75, 84),
    AgeGroup.AGE_85_PLUS: (85, None),
}


# 入力の上限（仮: docs/open-questions.md #30）。
# packages/contracts/openapi.yaml の RehearsalRequest と同じ値にする（test_contract が確かめる）
MAX_ERRANDS = 10
MAX_TIMES_PER_WEEK = 7
MAX_STAY_MINUTES = 720
MAX_WALK_METERS = 3000
PLACE_ID_MAX_LENGTH = 100


class GeoPoint(Frozen):
    lat: Latitude
    lon: Longitude


class Errand(Frozen):
    """いつもの用事。times_per_week は、曜日を決めていないときに1週間に行く回数。"""

    category: PlaceCategory
    times_per_week: Annotated[int, Field(ge=1, le=MAX_TIMES_PER_WEEK)] = 1
    place_id: Annotated[str, Field(min_length=1, max_length=PLACE_ID_MAX_LENGTH)] | None = None
    stay_minutes: Annotated[int, Field(gt=0, le=MAX_STAY_MINUTES)] | None = None
    window: TimeWindow | None = Field(default=None, description="用事をしたい時間帯")
    # 行く曜日を決めているとき。1週間の予定には、この曜日すべてに1回ずつ入れる
    weekdays: Annotated[list[Weekday], Field(min_length=1, max_length=7)] | None = None


class WalkPreference(Frozen):
    max_meters: Annotated[float, Field(gt=0, le=MAX_WALK_METERS)]
    avoid_steep: bool = False


class RehearsalRequest(Frozen):
    home: GeoPoint
    errands: Annotated[list[Errand], Field(min_length=1, max_length=MAX_ERRANDS)]
    walk: WalkPreference
    age_group: AgeGroup
    family_pickup_days: list[Weekday] = Field(default_factory=list, max_length=7)


# --- 設定（既定値は config/rehearsal.yaml） ---


class RehearsalSettings(Frozen):
    walk_speed_mps: Annotated[float, Field(gt=0)]
    uphill_seconds_per_meter: Annotated[float, Field(ge=0)]
    steep_grade_percent: Annotated[float, Field(gt=0)]
    steep_min_length_m: Annotated[float, Field(ge=0)]
    steep_counts_downhill: bool
    return_limit: HhMm
    day_start: HhMm
    max_early_arrival_minutes: Annotated[int, Field(ge=0)]
    # 行き帰りの待ちがこの分以上の日と、行けない日は、あまり歩かない経路も探す
    less_walking_search_wait_minutes: Annotated[float, Field(ge=0)]
    # 歩ける距離の上限を、この長さ未満だけ超えてもよい（画面の距離の丸めの幅）
    walk_limit_slack_m: Annotated[float, Field(gt=0)]
    max_errands_per_day: Annotated[int, Field(gt=0)]
    base_week_start: date
    base_week_search_weeks: Annotated[int, Field(gt=0)]
    candidates_per_category: Annotated[int, Field(gt=0)]
    candidate_max_distance_m: Annotated[float, Field(gt=0)]
    timetable_margin_km: Annotated[float, Field(ge=0)]
    default_open_window: TimeWindow
    query_interval_minutes: Annotated[int, Field(gt=0)]
    query_max_walk_m: Annotated[float, Field(gt=0)]
    taxi_speed_kmh: Annotated[float, Field(gt=0)]
    fare_round_unit_yen: Annotated[int, Field(gt=0)]
    high_cost_yen: Annotated[int, Field(gt=0)]
    option_walk_meters: Annotated[list[Annotated[int, Field(gt=0)]], Field(min_length=1)]
    option_windows: Annotated[list[TimeWindow], Field(min_length=1)]


# --- 判定 ---


class Status(StrEnum):
    GREEN = "GREEN"  # 行きも帰りも公共交通（と徒歩）で行ける
    YELLOW = "YELLOW"  # 片道だけ行ける（もう片道はタクシー）
    RED = "RED"  # 行きも帰りも行けない
    FAMILY = "FAMILY"  # 家族が送れる日なので、行きも帰りも家族の車（予定に入れた用事だけに付く）


STATUS_ORDER: dict[Status, int] = {
    Status.FAMILY: 0,
    Status.GREEN: 1,
    Status.YELLOW: 2,
    Status.RED: 3,
}
# タクシーを使わずに行って帰れる
REACHED = frozenset({Status.GREEN, Status.FAMILY})


class ReasonCode(StrEnum):
    NO_RETURN_TRIP = "NO_RETURN_TRIP"  # 帰りの便が限度時刻までに無い
    TOO_STEEP = "TOO_STEEP"  # 急坂を避けると使えない
    TOO_FAR_WALK = "TOO_FAR_WALK"  # 歩く距離が長すぎる
    NO_SERVICE_THAT_DAY = "NO_SERVICE_THAT_DAY"  # その日は公共交通の経路が無い
    NO_OUTBOUND_TRIP = "NO_OUTBOUND_TRIP"  # 行きの便が時間帯に合わない
    PLACE_CLOSED = "PLACE_CLOSED"  # 行き先が休み（その日は用事を入れない）


class Direction(StrEnum):
    OUTBOUND = "outbound"
    RETURN = "return"


class TravelBy(StrEnum):
    TRANSIT = "transit"  # 公共交通と徒歩
    FAMILY = "family"  # 家族の送迎
    TAXI = "taxi"


class SteepSection(Frozen):
    leg_id: str
    start_m: float = Field(description="区間の始まりからの距離")
    end_m: float
    grade_percent: float = Field(description="この範囲の平均の勾配（上りが正）")
    max_grade_percent: float


class TripPlan(Frozen):
    """片道の代表の経路。"""

    direction: Direction
    leg_ids: list[str]
    start_time: AwareDatetime
    end_time: AwareDatetime
    walk_distance_m: float
    wait_minutes: float
    fare_yen: int = Field(ge=0, description="支援なしの運賃のうち、分かる区間の合計")
    fare_unknown: bool = Field(default=False, description="運賃が分からない区間を含む")
    extra_walk_seconds: float = Field(ge=0, description="上り坂で増やした歩く時間")
    steep_sections: list[SteepSection] = Field(default_factory=list)


class DayAssessment(Frozen):
    """ある用事の、ある日の判定（代表の行き先について）。"""

    date: date
    weekday: Weekday
    available: bool = Field(
        description="行き先が開いていて用事ができる日か（できない日は入れない）"
    )
    status: Status
    reasons: list[ReasonCode] = Field(default_factory=list)
    errand_start: AwareDatetime | None = None
    errand_end: AwareDatetime | None = None
    outbound: TripPlan | None = None
    return_trip: TripPlan | None = None


class ErrandResult(Frozen):
    errand_id: str
    category: PlaceCategory
    place_id: str | None
    place_name: str | None
    distance_m: float | None = Field(description="自宅からの直線距離")
    place_location: GeoPoint | None = None
    candidate_place_ids: list[str]
    times_per_week: int
    days: list[DayAssessment]
    assigned_days: list[date]
    unassigned: int = Field(ge=0, description="上限などで入れられなかった回数")


class Visit(Frozen):
    """1週間の予定に入れた1回の用事。"""

    errand_id: str
    category: PlaceCategory
    place_id: str
    place_name: str
    status: Status
    reasons: list[ReasonCode]
    errand_start: AwareDatetime
    errand_end: AwareDatetime
    outbound_by: TravelBy
    return_by: TravelBy
    outbound: TripPlan | None = None
    return_trip: TripPlan | None = None
    outbound_taxi_leg_id: str | None = None
    return_taxi_leg_id: str | None = None

    @property
    def taxi_leg_ids(self) -> list[str]:
        return [i for i in (self.outbound_taxi_leg_id, self.return_taxi_leg_id) if i is not None]


class DayPlan(Frozen):
    date: date
    weekday: Weekday
    family_pickup: bool
    visits: list[Visit]


class CostCategory(StrEnum):
    TRANSIT = "transit"  # バス・電車
    TAXI = "taxi"


class CostItem(Frozen):
    category: CostCategory
    amount_yen: int = Field(ge=0)
    leg_ids: list[str]


class VoucherUse(Frozen):
    support_id: str
    category: CostCategory
    amount_yen: int = Field(ge=0, description="1週間の費用から差し引いた額")


class CostBreakdown(Frozen):
    total_yen: int = Field(ge=0)
    items: list[CostItem]
    vouchers: list[VoucherUse] = Field(default_factory=list)


class SupportSaving(Frozen):
    """支援で安くなった額（1週間）と、安くなった区間。"""

    support_id: str
    category: CostCategory
    amount_yen: int = Field(ge=0)
    leg_ids: list[str]


class WeekCost(Frozen):
    without_support: CostBreakdown
    with_support: CostBreakdown
    applied_support_ids: list[str]
    savings_yen: dict[str, int] = Field(
        default_factory=dict, description="支援ごとの1週間の割引額（支援なしとの差）"
    )
    support_items: list[SupportSaving] = Field(
        default_factory=list,
        description="支援ごと・費用の種類ごとの割引。支援なしの合計からこれを引くと支援ありの合計",
    )
    fare_unknown_leg_ids: list[str] = Field(
        default_factory=list,
        description="運賃が分からない公共交通の区間（0 円とせず、どの額にも入れない）",
    )


class TaxiRide(Frozen):
    """同じ行き先・同じ運賃のタクシー（片道を1回と数える）。"""

    place_name: str
    trips: int = Field(ge=0)
    yen_per_trip: int = Field(ge=0)
    distance_m: float = Field(ge=0, description="1回あたりの道のり（平均）")
    estimated: bool = Field(description="車の道のりが分からず、直線距離から見積もったか")
    leg_ids: list[str]


class FamilyBurden(Frozen):
    """家族の車かタクシーを使う片道の、1週間の回数。"""

    one_ways: int
    family_one_ways: int
    taxi_one_ways: int
    family_days: list[date]


class TodoKind(StrEnum):
    APPLY_SUPPORT = "apply_support"
    CHECK_SUPPORT = "check_support"
    GET_CERTIFICATE = "get_certificate"
    ALTERNATIVE_PLACE = "alternative_place"
    CHECK_ON_DEMAND = "check_on_demand"


class TodoItem(Frozen):
    kind: TodoKind
    title: str
    detail: str = ""
    reason: str | None = None
    needs_review: bool = False
    support_id: str | None = None
    errand_id: str | None = None
    place_id: str | None = None
    source_url: str | None = None


class SupportUse(Frozen):
    """支援を1週間の移動費に使ったか。使わなかったときはその理由。"""

    support_id: str
    used: bool
    reason: str = ""


class OneTimeSupport(Frozen):
    """1回だけもらえる補助（券など）。1週間の移動費には入れない。"""

    support_id: str
    amount_yen: int = Field(gt=0)


class SkippedWeek(Frozen):
    monday: date
    reason: str


class BaseWeekInfo(Frozen):
    """計算に使った基準週。"""

    start: date
    end: date
    skipped: list[SkippedWeek] = Field(description="祝日などで飛ばした週")
    uses_service_calendar: bool = Field(description="時刻表の運行日（calendar）を見て選んだか")


class RehearsalResult(Frozen):
    base_week: BaseWeekInfo
    week: list[DayPlan]
    errands: list[ErrandResult]
    legs: list[Leg]
    week_cost: WeekCost
    family_burden: FamilyBurden
    todo: list[TodoItem]
    one_time_supports: list[OneTimeSupport] = Field(default_factory=list)
    taxi_rides: list[TaxiRide] = Field(default_factory=list)
    high_cost_reason: str | None = None
    support_uses: list[SupportUse] = Field(default_factory=list)
    assumptions: list[str]

    @model_validator(mode="after")
    def _check_leg_ids(self) -> RehearsalResult:
        ids = [leg.id for leg in self.legs]
        if len(ids) != len(set(ids)):
            raise ValueError("区間の ID が重なっています")
        return self


# --- こうすると良くなる案（core/options.py） ---


class OptionKind(StrEnum):
    TIMETABLE = "timetable"  # 用事の曜日や時刻を、バスや列車に合わせる
    WALK_MORE = "walk_more"  # もう少し歩く
    ALLOW_STEEP = "allow_steep"  # 急な坂も歩く


class Outcome(Frozen):
    """1週間の結果の要点。"""

    reachable: int = Field(ge=0, description="行きも帰りも公共交通と徒歩で行ける回数")
    total: int = Field(ge=0, description="行きたい回数（入れられなかった分も数える）")
    yen_with_support: int = Field(ge=0)
    yen_without_support: int = Field(ge=0)
    taxi_one_ways: int = Field(ge=0)
    family_one_ways: int = Field(ge=0)


class Ride(Frozen):
    """片道で、はじめに乗る便。"""

    mode: LegMode
    route_name: str | None
    stop_name: str
    departs_at: AwareDatetime


class OptionChange(Frozen):
    """案で変わる用事1回分：いつ（from_weekday → weekday）、どの便で行って帰るか。"""

    errand_id: str
    category: PlaceCategory
    from_weekday: Weekday
    weekday: Weekday
    place_name: str
    outbound_ride: Ride | None = Field(description="歩いて行けるなら None")
    return_ride: Ride | None
    leaves_home_at: AwareDatetime
    arrives_at: AwareDatetime
    back_home_at: AwareDatetime


class RehearsalOption(Frozen):
    """公共交通で行けるようにする案と、そのときの結果。"""

    kind: OptionKind
    request: RehearsalRequest
    outcome: Outcome
    changes: list[OptionChange] = Field(default_factory=list)
    walk_meters: float | None = None


class TransitDay(Frozen):
    """その用事に、行きも帰りも公共交通と徒歩で行ける日と、そのときの時刻。"""

    weekday: Weekday
    place_name: str
    leaves_home_at: AwareDatetime
    back_home_at: AwareDatetime
    fare_yen: int = Field(ge=0, description="往復の運賃（支援なし）")
    fare_unknown: bool
    walk_distance_m: float
    wait_minutes: float


class Suggestions(Frozen):
    options: list[RehearsalOption]
    # 用事の ID → 行ける日（曜日順）。時間帯の希望は外して探す
    transit_days: dict[str, list[TransitDay]]


# --- 経路の問い合わせ（core から、経路エンジンを包んだ関数へ渡す） ---


class TripQuery(Frozen):
    """earliest〜latest に出発する経路を1日分まとめて求める問い合わせ。"""

    key: str
    origin: Location
    destination: Location
    earliest: AwareDatetime
    latest: AwareDatetime
    walk: WalkOptions


class CarQuery(Frozen):
    key: str
    origin: Location
    destination: Location


# --- 運行日（GTFS の calendar / calendar_dates） ---


class ServicePeriod(Frozen):
    start: date
    end: date
    weekdays: frozenset[int] = Field(description="運行する曜日（月=0〜日=6）")


class ServiceCalendar(Frozen):
    periods: list[ServicePeriod]
    added: frozenset[date] = frozenset()
    removed: frozenset[date] = frozenset()
    date_services: tuple[frozenset[date], ...] = Field(
        default=(),
        description="calendar.txt に無く calendar_dates.txt だけで書かれた便の、走る日（便ごと）",
    )
