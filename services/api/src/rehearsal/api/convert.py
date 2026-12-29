"""計算の結果（domain の RehearsalResult）を API の応答（RehearsalResponse）の形に変える。

外部に触れない純粋な関数だけ。表示に使う数（距離・分・標高）はここで丸める。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

from rehearsal.api.schemas import (
    AssumptionsOut,
    BaseWeekOut,
    ComponentUse,
    CostLine,
    DataAsOf,
    DataSourceOut,
    DayPlanOut,
    ErrandDay,
    ErrandOut,
    ErrandPlace,
    FamilyBurdenOut,
    FarePartOut,
    GeocodeCandidate,
    HandmadeRailOut,
    HighCostOut,
    LegOut,
    OneTimeSupportOut,
    OptionChangeOut,
    OptionOut,
    OutcomeOut,
    PlaceOut,
    RegionSummary,
    RehearsalResponse,
    RideOut,
    SkippedWeekOut,
    SteepSectionOut,
    SupportConditionsOut,
    SupportRuleOut,
    TaxiRideOut,
    TaxiSummaryOut,
    TodoOut,
    TransitDayOut,
    TripOut,
    VisitOut,
    WeekCostOut,
)
from rehearsal.core.todo import support_label
from rehearsal.domain import GeocodeCandidate as DomainCandidate
from rehearsal.domain import Leg, LegMode, NearbyPlace, RegionConfig, SupportRule
from rehearsal.domain.rehearsal import (
    REACHED,
    CostCategory,
    DayAssessment,
    Outcome,
    RehearsalOption,
    RehearsalResult,
    Ride,
    Suggestions,
    TaxiRide,
    TransitDay,
    TravelBy,
    TripPlan,
    Visit,
)

SAMPLE_NOTICE = "サンプルデータで表示中"
FAKE_NOTICE = "一部の部品を偽物で計算しています"
COST_LABELS: dict[CostCategory, str] = {
    CostCategory.TRANSIT: "バス・電車の運賃",
    CostCategory.TAXI: "タクシー代",
}
DISTANCE_DIGITS = 1
MINUTE_DIGITS = 1
ELEVATION_DIGITS = 1
M_PER_KM = 1000


@dataclass(frozen=True)
class Component:
    name: str
    active: str
    is_fake: bool


@dataclass(frozen=True)
class ResponseMeta:
    """結果の assumptions に書く、計算の外側の情報。"""

    region: RegionConfig
    settings: Mapping[str, object]
    high_cost_yen: int
    components: Sequence[Component]
    data_as_of: Sequence[DataAsOf] = field(default_factory=list)
    support_rules: Sequence[SupportRule] = field(default_factory=list)
    uses_sample_places: bool = False
    near_uncovered_station: str | None = None


# --- 区間 ---


def _round(value: float, digits: int) -> float:
    return round(value, digits)


def leg_waits(
    plans: Iterable[tuple[TripPlan, datetime | None]], legs: Mapping[str, Leg]
) -> dict[str, float]:
    """区間ごとの、乗る前の待ち時間（分）。

    片道の中では前の区間の到着から数える。帰りの最初の区間は、用事が終わってから（plans の時刻）。
    行きの最初の区間は 0（家を出る時刻に合わせる）。
    """
    waits: dict[str, float] = {}
    for plan, ready in plans:
        previous_end = ready
        for leg_id in plan.leg_ids:
            leg = legs.get(leg_id)
            if leg is None:
                continue
            if previous_end is not None and leg_id not in waits:
                gap = (leg.start_time - previous_end).total_seconds() / 60
                waits[leg_id] = max(0.0, gap)
            previous_end = leg.end_time
    return waits


def _all_plans(result: RehearsalResult) -> list[tuple[TripPlan, datetime | None]]:
    """片道の経路と、その前に待ち始める時刻（帰りは用事の終わり、行きは None）。"""
    plans: list[tuple[TripPlan, datetime | None]] = []
    for errand in result.errands:
        for day in errand.days:
            if day.outbound is not None:
                plans.append((day.outbound, None))
            if day.return_trip is not None:
                plans.append((day.return_trip, day.errand_end))
    for day_plan in result.week:
        for visit in day_plan.visits:
            if visit.outbound is not None:
                plans.append((visit.outbound, None))
            if visit.return_trip is not None:
                plans.append((visit.return_trip, visit.errand_end))
    return plans


def to_legs(result: RehearsalResult) -> list[LegOut]:
    by_id = {leg.id: leg for leg in result.legs}
    plans = _all_plans(result)
    waits = leg_waits(plans, by_id)
    steep: dict[str, list[SteepSectionOut]] = {}
    seen: set[tuple[str, float, float]] = set()
    for plan, _ in plans:
        for s in plan.steep_sections:
            key = (s.leg_id, s.start_m, s.end_m)
            if key in seen:
                continue
            seen.add(key)
            steep.setdefault(s.leg_id, []).append(
                SteepSectionOut(
                    start_m=_round(s.start_m, DISTANCE_DIGITS),
                    end_m=_round(s.end_m, DISTANCE_DIGITS),
                    max_grade_percent=_round(s.max_grade_percent, DISTANCE_DIGITS),
                    grade_percent=_round(s.grade_percent, DISTANCE_DIGITS),
                )
            )
    return [
        LegOut(
            id=leg.id,
            mode=leg.mode,
            from_name=leg.from_name,
            to_name=leg.to_name,
            start_time=leg.start_time,
            end_time=leg.end_time,
            distance_m=_round(leg.distance_m, DISTANCE_DIGITS),
            geometry=leg.geometry,
            route_name=leg.route_name,
            fare_yen=leg.fare_yen,
            fare_estimated=leg.fare_estimated,
            fare_parts=[FarePartOut(**p.model_dump(exclude={"agency_id"})) for p in leg.fare_parts],
            fare_with_previous=leg.fare_with_previous,
            wait_minutes=_round(waits.get(leg.id, 0.0), MINUTE_DIGITS),
            elevation=[
                (_round(d, DISTANCE_DIGITS), _round(e, ELEVATION_DIGITS))
                for d, e in leg.elevation_profile
            ]
            if leg.elevation_profile
            else None,
            steep_sections=sorted(steep.get(leg.id, []), key=lambda s: s.start_m),
        )
        for leg in result.legs
    ]


# --- 用事と1週間 ---


def _day(day: DayAssessment) -> ErrandDay:
    return ErrandDay(
        date=day.date,
        weekday=day.weekday,
        available=day.available,
        status=day.status,
        reasons=list(day.reasons),
        errand_start=day.errand_start,
        errand_end=day.errand_end,
        outbound_leg_ids=list(day.outbound.leg_ids) if day.outbound else [],
        return_leg_ids=list(day.return_trip.leg_ids) if day.return_trip else [],
    )


def to_errands(
    result: RehearsalResult, transit_days: Mapping[str, Sequence[TransitDay]]
) -> list[ErrandOut]:
    return [
        ErrandOut(
            errand_id=e.errand_id,
            category=e.category,
            times_per_week=e.times_per_week,
            place=ErrandPlace(
                id=e.place_id,
                name=e.place_name,
                distance_m=e.distance_m or 0.0,
                lat=e.place_location.lat,
                lon=e.place_location.lon,
            )
            if e.place_id is not None and e.place_name is not None and e.place_location is not None
            else None,
            candidate_place_ids=list(e.candidate_place_ids),
            days=[_day(d) for d in e.days],
            assigned_dates=list(e.assigned_days),
            unassigned=e.unassigned,
            transit_days=[
                TransitDayOut(
                    weekday=t.weekday,
                    place_name=t.place_name,
                    leaves_home_at=t.leaves_home_at,
                    back_home_at=t.back_home_at,
                    fare_yen=t.fare_yen,
                    fare_unknown=t.fare_unknown,
                    walk_distance_m=_round(t.walk_distance_m, 1),
                    wait_minutes=_round(t.wait_minutes, 1),
                )
                for t in transit_days.get(e.errand_id, [])
            ],
        )
        for e in result.errands
    ]


def _trip(
    by: TravelBy, plan: TripPlan | None, taxi_leg_id: str | None, legs: Mapping[str, Leg]
) -> TripOut:
    if by is TravelBy.TRANSIT and plan is not None:
        return TripOut(
            by=by,
            leg_ids=list(plan.leg_ids),
            start_time=plan.start_time,
            end_time=plan.end_time,
            fare_yen=plan.fare_yen,
            fare_unknown=plan.fare_unknown,
            walk_distance_m=_round(plan.walk_distance_m, DISTANCE_DIGITS),
            wait_minutes=_round(plan.wait_minutes, MINUTE_DIGITS),
        )
    if by is TravelBy.TAXI and taxi_leg_id is not None and taxi_leg_id in legs:
        leg = legs[taxi_leg_id]
        return TripOut(
            by=by,
            leg_ids=[leg.id],
            start_time=leg.start_time,
            end_time=leg.end_time,
            fare_yen=leg.fare_yen or 0,
            fare_unknown=leg.fare_yen is None,
            walk_distance_m=0.0,
            wait_minutes=0.0,
        )
    return TripOut(
        by=by,
        leg_ids=[],
        start_time=None,
        end_time=None,
        fare_yen=0,
        fare_unknown=False,
        walk_distance_m=0.0,
        wait_minutes=0.0,
    )


def _visit(visit: Visit, legs: Mapping[str, Leg]) -> VisitOut:
    return VisitOut(
        errand_id=visit.errand_id,
        category=visit.category,
        place_id=visit.place_id,
        place_name=visit.place_name,
        status=visit.status,
        reasons=list(visit.reasons),
        errand_start=visit.errand_start,
        errand_end=visit.errand_end,
        outbound=_trip(visit.outbound_by, visit.outbound, visit.outbound_taxi_leg_id, legs),
        return_trip=_trip(visit.return_by, visit.return_trip, visit.return_taxi_leg_id, legs),
    )


def to_week(result: RehearsalResult) -> list[DayPlanOut]:
    legs = {leg.id: leg for leg in result.legs}
    return [
        DayPlanOut(
            date=d.date,
            weekday=d.weekday,
            family_pickup=d.family_pickup,
            visits=[_visit(v, legs) for v in d.visits],
        )
        for d in result.week
    ]


# --- 費用 ---


def support_line_label(rule: SupportRule | None, support_id: str) -> str:
    if rule is None:
        return f"支援（{support_id}）"
    return f"{rule.provider}：{support_label(rule)}"


def to_taxi_summary(rides: Sequence[TaxiRide]) -> TaxiSummaryOut:
    return TaxiSummaryOut(
        rides=[
            TaxiRideOut(
                place_name=r.place_name,
                trips=r.trips,
                yen_per_trip=r.yen_per_trip,
                distance_km=_round(r.distance_m / M_PER_KM, DISTANCE_DIGITS),
                estimated=r.estimated,
                leg_ids=list(r.leg_ids),
            )
            for r in rides
        ],
        trips=sum(r.trips for r in rides),
        estimated_trips=sum(r.trips for r in rides if r.estimated),
    )


def to_week_cost(
    result: RehearsalResult, rules: Sequence[SupportRule], high_cost_yen: int
) -> WeekCostOut:
    """支援なしの運賃（種類ごと）と、支援ごとの割引（負の額）を並べる。

    items を全部足すと支援ありの合計になる（core の week_cost がそうなるように丸めている）。
    """
    cost = result.week_cost
    by_id = {r.support_id: r for r in rules}
    items = [
        CostLine(
            kind="fare",
            category=item.category.value,
            label=COST_LABELS[item.category],
            yen=item.amount_yen,
            leg_ids=list(item.leg_ids),
            support_id=None,
        )
        for item in cost.without_support.items
        if item.amount_yen > 0
    ]
    items += [
        CostLine(
            kind="support",
            category=s.category.value,
            label=support_line_label(by_id.get(s.support_id), s.support_id),
            yen=-s.amount_yen,
            leg_ids=list(s.leg_ids),
            support_id=s.support_id,
        )
        for s in cost.support_items
        if s.amount_yen > 0
    ]
    return WeekCostOut(
        without_support=cost.without_support.total_yen,
        with_support=cost.with_support.total_yen,
        items=items,
        taxi=to_taxi_summary(result.taxi_rides),
        high_cost=HighCostOut(threshold_yen=high_cost_yen, reason=result.high_cost_reason),
        fare_unknown=bool(cost.fare_unknown_leg_ids),
        fare_unknown_leg_ids=list(cost.fare_unknown_leg_ids),
    )


# --- 前提 ---


def fake_component_labels(components: Iterable[Component]) -> list[str]:
    return [f"{c.name}={c.active}" for c in components if c.is_fake]


def uses_sample_data(meta: ResponseMeta) -> bool:
    return (
        meta.region.is_sample
        or meta.uses_sample_places
        or any(r.is_sample for r in meta.support_rules)
        or any(d.is_sample for d in meta.data_as_of)
    )


def notice_for(meta: ResponseMeta) -> str | None:
    if uses_sample_data(meta):
        return SAMPLE_NOTICE
    if any(c.is_fake for c in meta.components):
        return FAKE_NOTICE
    return None


def region_summary(region: RegionConfig) -> RegionSummary:
    rail, handmade = region.uncovered_rail, region.handmade_rail
    return RegionSummary(
        id=region.id,
        name=region.name,
        timezone=region.timezone,
        uncovered_rail=rail.label if rail is not None and rail.show_notice else None,
        handmade_rail=HandmadeRailOut(
            text=handmade.text,
            station_attribution=region.rail_stations.attribution if region.rail_stations else None,
            sources=[DataSourceOut(**s.model_dump()) for s in handmade.sources],
        )
        if handmade is not None
        else None,
    )


def to_assumptions(result: RehearsalResult, meta: ResponseMeta) -> AssumptionsOut:
    region = meta.region
    base = result.base_week
    return AssumptionsOut(
        region=region_summary(region),
        base_week=BaseWeekOut(
            start=base.start,
            end=base.end,
            skipped=[SkippedWeekOut(monday=s.monday, reason=s.reason) for s in base.skipped],
            uses_service_calendar=base.uses_service_calendar,
        ),
        settings=dict(meta.settings),
        data_as_of=list(meta.data_as_of),
        components=[
            ComponentUse(name=c.name, active=c.active, is_fake=c.is_fake) for c in meta.components
        ],
        fake_components=fake_component_labels(meta.components),
        uses_sample_data=uses_sample_data(meta),
        notice=notice_for(meta),
        needs_review_support_ids=[r.support_id for r in meta.support_rules if r.needs_review],
        near_uncovered_station=meta.near_uncovered_station,
        notes=list(result.assumptions),
    )


def to_outcome(o: Outcome) -> OutcomeOut:
    return OutcomeOut(
        reachable=o.reachable,
        total=o.total,
        yen_with_support=o.yen_with_support,
        yen_without_support=o.yen_without_support,
        taxi_trips=o.taxi_one_ways,
        pickups=o.family_one_ways,
    )


def _ride(r: Ride | None) -> RideOut | None:
    if r is None:
        return None
    return RideOut(
        mode=r.mode, route_name=r.route_name, stop_name=r.stop_name, departs_at=r.departs_at
    )


def to_option(o: RehearsalOption) -> OptionOut:
    return OptionOut(
        kind=o.kind,
        changes=[
            OptionChangeOut(
                errand_id=c.errand_id,
                category=c.category,
                from_weekday=c.from_weekday,
                weekday=c.weekday,
                place_name=c.place_name,
                outbound_ride=_ride(c.outbound_ride),
                return_ride=_ride(c.return_ride),
                leaves_home_at=c.leaves_home_at,
                arrives_at=c.arrives_at,
                back_home_at=c.back_home_at,
            )
            for c in o.changes
        ],
        walk_meters=o.walk_meters,
        request=o.request,
        outcome=to_outcome(o.outcome),
    )


def outcome_of_response(r: RehearsalResponse) -> OutcomeOut:
    """応答から要点だけを取り出す（見本の住所の一覧に使う）。"""
    visits = [v for d in r.week for v in d.visits]
    return OutcomeOut(
        reachable=sum(v.status in REACHED for v in visits),
        total=len(visits) + sum(e.unassigned for e in r.errands),
        yen_with_support=r.week_cost.with_support,
        yen_without_support=r.week_cost.without_support,
        taxi_trips=r.family_burden.taxi_trips,
        pickups=r.family_burden.pickups,
    )


def to_response(
    result: RehearsalResult, meta: ResponseMeta, suggestions: Suggestions | None = None
) -> RehearsalResponse:
    burden = result.family_burden
    found = suggestions or Suggestions(options=[], transit_days={})
    by_id = {r.support_id: r for r in meta.support_rules}
    return RehearsalResponse(
        legs=to_legs(result),
        errands=to_errands(result, found.transit_days),
        week=to_week(result),
        week_cost=to_week_cost(result, meta.support_rules, meta.high_cost_yen),
        one_time_supports=[
            OneTimeSupportOut(
                support_id=s.support_id,
                label=support_line_label(by_id.get(s.support_id), s.support_id),
                yen=s.amount_yen,
            )
            for s in result.one_time_supports
        ],
        family_burden=FamilyBurdenOut(
            pickups=burden.family_one_ways,
            taxi_trips=burden.taxi_one_ways,
            one_ways=burden.one_ways,
            family_days=list(burden.family_days),
        ),
        todo=[
            TodoOut(
                kind=t.kind,
                title=t.title,
                detail=t.detail,
                reason=t.reason,
                needs_review=t.needs_review,
                support_id=t.support_id,
                errand_id=t.errand_id,
                place_id=t.place_id,
                source_url=t.source_url,
            )
            for t in result.todo
        ],
        options=[to_option(o) for o in found.options],
        assumptions=to_assumptions(result, meta),
    )


# --- 住所・行き先・返納支援 ---


def to_geocode_candidate(c: DomainCandidate) -> GeocodeCandidate:
    return GeocodeCandidate(
        label=c.label, lat=c.lat, lon=c.lon, source=c.source, is_sample=c.is_sample
    )


def to_place(n: NearbyPlace) -> PlaceOut:
    p = n.place
    return PlaceOut(
        id=p.id,
        category=p.category,
        name=p.name,
        lat=p.lat,
        lon=p.lon,
        distance_m=_round(n.distance_m, DISTANCE_DIGITS),
        municipality_code=p.municipality_code,
        default_stay_minutes=p.default_stay_minutes,
        open_windows=p.open_windows,
        source=p.source,
        is_sample=p.is_sample,
    )


def to_support_rule(rule: SupportRule, prefecture_wide_code: str | None) -> SupportRuleOut:
    c = rule.conditions
    return SupportRuleOut(
        support_id=rule.support_id,
        municipality_code=rule.municipality_code,
        is_prefecture_wide=rule.municipality_code == prefecture_wide_code,
        provider=rule.provider,
        modes=list(rule.modes),
        type=rule.type,
        area_label=rule.area_label,
        service_names=list(rule.service_names),
        value_unit=rule.value_unit,
        value_min=rule.value_min,
        value_max=rule.value_max,
        conditions=SupportConditionsOut(
            min_age=c.min_age,
            residence_required=c.residence_required,
            needs_driving_history_certificate=c.needs_driving_history_certificate,
            other=c.other,
        ),
        how_to_apply=rule.how_to_apply,
        needs_review=rule.needs_review,
        review_note=rule.review_note,
        source_url=rule.source_url,
        as_of=rule.as_of,
        is_sample=rule.is_sample,
    )


def latest(dates: Iterable[date | None]) -> date | None:
    known = [d for d in dates if d is not None]
    return max(known) if known else None


__all__ = [
    "FAKE_NOTICE",
    "SAMPLE_NOTICE",
    "Component",
    "LegMode",
    "ResponseMeta",
    "latest",
    "leg_waits",
    "notice_for",
    "to_geocode_candidate",
    "to_place",
    "to_response",
    "to_support_rule",
]
