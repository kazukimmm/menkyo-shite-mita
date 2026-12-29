"""API の応答の型。

packages/contracts/openapi.yaml（正本）の components.schemas と同じ名前・同じ形にする。

入力（RehearsalRequest など）は domain の型をそのまま使う（検証と上限を1か所にまとめるため）。
ずれは services/api/tests/test_contract.py が検出する。
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from rehearsal.domain import LegMode, PlaceCategory, SupportType, TransportMode, ValueUnit
from rehearsal.domain.dataset import FeedStatus
from rehearsal.domain.place import TimeWindow, Weekday
from rehearsal.domain.rehearsal import (
    OptionKind,
    ReasonCode,
    RehearsalRequest,
    Status,
    TodoKind,
    TravelBy,
)


class Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- 共通 ---


class ErrorResponse(Out):
    detail: str


class ValidationErrorItem(Out):
    loc: list[str | int]
    msg: str
    type: str


class ValidationErrorResponse(Out):
    detail: list[ValidationErrorItem]


# --- 住所・行き先 ---


class GeocodeCandidate(Out):
    label: str
    lat: float
    lon: float
    source: str
    is_sample: bool


class GeocodeResponse(Out):
    candidates: list[GeocodeCandidate]


class PlaceOut(Out):
    id: str
    category: PlaceCategory
    name: str
    lat: float
    lon: float
    distance_m: float
    municipality_code: str
    default_stay_minutes: int
    open_windows: dict[Weekday, list[TimeWindow]] | None
    source: str
    is_sample: bool


class PlacesResponse(Out):
    places: list[PlaceOut]


# --- 返納支援 ---


class SupportConditionsOut(Out):
    min_age: int | None
    residence_required: bool | None
    needs_driving_history_certificate: bool | None
    other: str | None


class SupportRuleOut(Out):
    support_id: str
    municipality_code: str
    is_prefecture_wide: bool
    provider: str
    modes: list[TransportMode]
    type: SupportType
    area_label: str
    service_names: list[str]
    value_unit: ValueUnit
    value_min: float | None
    value_max: float | None
    conditions: SupportConditionsOut
    how_to_apply: str
    needs_review: bool
    review_note: str
    source_url: str
    as_of: date | None
    is_sample: bool


class SupportResponse(Out):
    municipality_code: str
    municipality_name: str | None
    table_empty: bool
    needs_review: bool
    is_sample: bool
    rules: list[SupportRuleOut]


# --- 車なしの1週間：結果 ---


class SteepSectionOut(Out):
    start_m: float
    end_m: float
    max_grade_percent: float
    grade_percent: float


class FarePartOut(Out):
    from_name: str
    to_name: str
    fare_yen: int
    express_fee_yen: int
    needs_review: bool


class LegOut(Out):
    id: str
    mode: LegMode
    from_name: str
    to_name: str
    start_time: datetime
    end_time: datetime
    distance_m: float
    geometry: str
    route_name: str | None
    fare_yen: int | None
    fare_estimated: bool
    fare_parts: list[FarePartOut]
    fare_with_previous: bool
    wait_minutes: float
    elevation: list[tuple[float, float]] | None
    steep_sections: list[SteepSectionOut]


class ErrandPlace(Out):
    id: str
    name: str
    distance_m: float
    lat: float
    lon: float


class ErrandDay(Out):
    date: date
    weekday: Weekday
    available: bool
    status: Status
    reasons: list[ReasonCode]
    errand_start: datetime | None
    errand_end: datetime | None
    outbound_leg_ids: list[str]
    return_leg_ids: list[str]


class TransitDayOut(Out):
    weekday: Weekday
    place_name: str
    leaves_home_at: datetime
    back_home_at: datetime
    fare_yen: int
    fare_unknown: bool
    walk_distance_m: float
    wait_minutes: float


class ErrandOut(Out):
    errand_id: str
    category: PlaceCategory
    times_per_week: int
    place: ErrandPlace | None
    candidate_place_ids: list[str]
    days: list[ErrandDay]
    assigned_dates: list[date]
    unassigned: int
    transit_days: list[TransitDayOut]


class TripOut(Out):
    by: TravelBy
    leg_ids: list[str]
    start_time: datetime | None
    end_time: datetime | None
    fare_yen: int
    fare_unknown: bool
    walk_distance_m: float
    wait_minutes: float


class VisitOut(Out):
    errand_id: str
    category: PlaceCategory
    place_id: str
    place_name: str
    status: Status
    reasons: list[ReasonCode]
    errand_start: datetime
    errand_end: datetime
    outbound: TripOut
    return_trip: TripOut


class DayPlanOut(Out):
    date: date
    weekday: Weekday
    family_pickup: bool
    visits: list[VisitOut]


class CostLine(Out):
    kind: Literal["fare", "support"]
    category: Literal["transit", "taxi"]
    label: str
    yen: int
    leg_ids: list[str]
    support_id: str | None


class TaxiRideOut(Out):
    place_name: str
    trips: int
    yen_per_trip: int = Field(ge=0)
    distance_km: float
    estimated: bool
    leg_ids: list[str]


class TaxiSummaryOut(Out):
    rides: list[TaxiRideOut]
    trips: int
    estimated_trips: int


class HighCostOut(Out):
    threshold_yen: int = Field(ge=0)
    reason: str | None


class WeekCostOut(Out):
    without_support: int = Field(ge=0)
    with_support: int = Field(ge=0)
    items: list[CostLine]
    taxi: TaxiSummaryOut
    high_cost: HighCostOut
    fare_unknown: bool
    fare_unknown_leg_ids: list[str]


class FamilyBurdenOut(Out):
    pickups: int
    taxi_trips: int
    one_ways: int
    family_days: list[date]


class TodoOut(Out):
    kind: TodoKind
    title: str
    detail: str
    reason: str | None
    needs_review: bool
    support_id: str | None
    errand_id: str | None
    place_id: str | None
    source_url: str | None


class DataSourceOut(Out):
    operator: str
    title: str
    revised: str
    url: str
    used_for: str


class HandmadeRailOut(Out):
    text: str
    station_attribution: str | None
    sources: list[DataSourceOut]


class RegionSummary(Out):
    id: str
    name: str
    timezone: str
    uncovered_rail: str | None
    handmade_rail: HandmadeRailOut | None


class SkippedWeekOut(Out):
    monday: date
    reason: str


class BaseWeekOut(Out):
    start: date
    end: date
    skipped: list[SkippedWeekOut]
    uses_service_calendar: bool


class DataAsOf(Out):
    name: str
    as_of: date | None
    version: str | None
    valid_from: date | None
    valid_to: date | None
    is_sample: bool


class FeedOut(Out):
    id: str
    name: str
    status: FeedStatus
    valid_from: date | None
    valid_to: date | None
    is_sample: bool


class FeedsResponse(Out):
    feeds: list[FeedOut]


class ComponentUse(Out):
    name: str
    active: str
    is_fake: bool


class AssumptionsOut(Out):
    region: RegionSummary
    base_week: BaseWeekOut
    settings: dict[str, Any]
    data_as_of: list[DataAsOf]
    components: list[ComponentUse]
    fake_components: list[str]
    uses_sample_data: bool
    notice: str | None
    needs_review_support_ids: list[str]
    near_uncovered_station: str | None
    notes: list[str]


class OneTimeSupportOut(Out):
    support_id: str
    label: str
    yen: int = Field(ge=1)


class OutcomeOut(Out):
    reachable: int = Field(ge=0)
    total: int = Field(ge=0)
    yen_with_support: int = Field(ge=0)
    yen_without_support: int = Field(ge=0)
    taxi_trips: int = Field(ge=0)
    pickups: int = Field(ge=0)


class RideOut(Out):
    mode: LegMode
    route_name: str | None
    stop_name: str
    departs_at: datetime


class OptionChangeOut(Out):
    errand_id: str
    category: PlaceCategory
    from_weekday: Weekday
    weekday: Weekday
    place_name: str
    outbound_ride: RideOut | None
    return_ride: RideOut | None
    leaves_home_at: datetime
    arrives_at: datetime
    back_home_at: datetime


class OptionOut(Out):
    kind: OptionKind
    changes: list[OptionChangeOut]
    walk_meters: float | None
    request: RehearsalRequest
    outcome: OutcomeOut


class RehearsalResponse(Out):
    legs: list[LegOut]
    errands: list[ErrandOut]
    week: list[DayPlanOut]
    week_cost: WeekCostOut
    one_time_supports: list[OneTimeSupportOut]
    family_burden: FamilyBurdenOut
    todo: list[TodoOut]
    options: list[OptionOut]
    assumptions: AssumptionsOut


# --- 状態（/health） ---


class ComponentStatus(Out):
    setting: str
    selected: str
    active: str
    is_fake: bool
    warning: str | None


class Components(Out):
    data: ComponentStatus
    routing: ComponentStatus
    geocoder: ComponentStatus
    support_rules: ComponentStatus
    storage: ComponentStatus


class DatasetStatus(Out):
    name: str
    count: int | None
    note: str | None
    needs_review: bool
    is_sample: bool


class ApiKeys(Out):
    """鍵が設定済みかどうか（値は返さない）。"""

    ODPT_API_KEY: bool
    REINFOLIB_API_KEY: bool


class RealPart(Out):
    """DATA_MODE=real のときに使う部品1つの状態。"""

    name: str
    adapter: str
    implemented: bool
    has_data: bool | None
    note: str | None


class HealthResponse(Out):
    status: Literal["ok", "degraded"]
    region: RegionSummary
    components: Components
    api_keys: ApiKeys
    unset: list[str]
    datasets: list[DatasetStatus]
    real_parts: list[RealPart]
    unimplemented: list[str]


# --- 受け付けた計算（ジョブ）・見本の住所 ---


class JobStatus(StrEnum):
    WAITING = "waiting"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class JobProgress(Out):
    done: int = Field(ge=0)
    total: int = Field(ge=0)
    percent: int = Field(ge=0, le=100)


class RehearsalJob(Out):
    job_id: str
    status: JobStatus
    position: int | None
    progress: JobProgress
    result: RehearsalResponse | None
    error: str | None


class DemoHomeOut(Out):
    home_id: str
    label: str
    reading: str
    municipality: str
    municipality_reading: str
    address: str
    expected: str
    is_sample: bool
    ready: bool
    request: RehearsalRequest
    outcome: OutcomeOut | None


class DemosResponse(Out):
    demos: list[DemoHomeOut]
