"""性質のテスト（hypothesis）：どんな入力でも
- 費用が負にならない（支援ありは支援なし以下）
- 割り当てた回数（＋入れられなかった回数）が頻度と合う
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from rehearsal.core.cost import week_cost
from rehearsal.core.rehearsal import Planners, RehearsalContext, run_rehearsal
from rehearsal.core.weekly import ErrandDays, assign_week
from rehearsal.domain import PlaceCategory, SupportRule, SupportType
from rehearsal.domain.rehearsal import RehearsalRequest, Status
from rehearsal_testkit import (
    HOME_POINT,
    MONDAY,
    TZ,
    TownPlanners,
    at,
    bus,
    rule,
    taxi,
    taxi_fare,
    town_places,
)
from rehearsal_testkit import settings as rehearsal_settings

WEEK = [MONDAY + timedelta(days=i) for i in range(7)]

status_or_closed = st.sampled_from([Status.GREEN, Status.YELLOW, Status.RED, None])


@given(
    st.lists(
        st.tuples(st.integers(1, 7), st.lists(status_or_closed, min_size=7, max_size=7)),
        min_size=1,
        max_size=6,
    ),
    st.integers(1, 4),
    st.sets(st.integers(0, 6)),
)
def test_assignment_matches_frequency_and_limits(
    errands: list[tuple[int, list[Status | None]]], cap: int, family: set[int]
) -> None:
    items = [
        ErrandDays(
            f"e{n}",
            times,
            {
                d: Status.FAMILY if i in family else s
                for i, (d, s) in enumerate(zip(WEEK, ss, strict=True))
                if s is not None
            },
        )
        for n, (times, ss) in enumerate(errands)
    ]
    result = assign_week(items, WEEK, max_per_day=cap)
    for e in items:
        assigned = result.days[e.errand_id]
        assert len(assigned) + result.unassigned[e.errand_id] == e.times
        assert len(set(assigned)) == len(assigned)  # 同じ日に2回入れない
        assert all(d in e.statuses for d in assigned)  # 休みの日には入れない
        # 入れられなかった回数があるなら、空いている（同じ用事が無く上限に余裕のある）できる日は無い
        if result.unassigned[e.errand_id]:
            load = {d: sum(d in v for v in result.days.values()) for d in WEEK}
            assert all(d in assigned or load[d] >= cap for d in e.statuses)
    for d in WEEK:
        assert sum(d in v for v in result.days.values()) <= cap


charge = st.tuples(st.sampled_from(["bus", "taxi"]), st.integers(0, 5000))
agency = st.sampled_from(["ag-1", "ag-2"])
area = st.sampled_from(["00001", "00002", None])
support = st.builds(
    lambda i, kind, value, unit, modes, agencies, areas: rule(
        i,
        type=kind,
        value_min=value,
        value_unit=unit,
        modes=sorted(modes),
        agency_ids=sorted(agencies),
        applies_in_municipalities=sorted(areas),
    ),
    st.sampled_from(["a", "b", "c", "d"]),
    st.sampled_from([t.value for t in SupportType]),
    st.none() | st.floats(0, 200_000),
    st.sampled_from(["percent", "yen", "none"]),
    st.sets(st.sampled_from(["bus", "taxi", "tram", "demand"]), min_size=1),
    st.sets(st.sampled_from(["ag-1", "ag-2"])),
    st.sets(st.sampled_from(["00001", "00002"])),
)


@given(
    st.lists(st.tuples(charge, agency, area, area), max_size=20),
    st.lists(support, max_size=4, unique_by=lambda r: r.support_id),
)
def test_cost_is_never_negative(charges: list[Any], rules: list[SupportRule]) -> None:
    legs = [
        bus(at(9), at(9, 20), fare=fare, leg_id=f"b{i}", agency=ag)
        if kind == "bus"
        else taxi(f"t{i}", fare, start=start, end=end)
        for i, ((kind, fare), ag, start, end) in enumerate(charges)
    ]
    result = week_cost(legs, rules, round_unit_yen=10)
    for breakdown in (result.without_support, result.with_support):
        assert breakdown.total_yen >= 0
        assert all(i.amount_yen >= 0 for i in breakdown.items)
        assert all(v.amount_yen >= 0 for v in breakdown.vouchers)
    assert result.with_support.total_yen <= result.without_support.total_yen
    assert all(v >= 0 for v in result.savings_yen.values())


errand = st.fixed_dictionaries(
    {
        "category": st.sampled_from(list(PlaceCategory)),
        "times_per_week": st.integers(1, 7),
    },
    optional={"stay_minutes": st.integers(10, 300)},
)


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    st.lists(errand, min_size=1, max_size=4),
    st.floats(min_value=50, max_value=3000),
    st.booleans(),
    st.lists(st.sampled_from(["mon", "tue", "wed", "thu", "fri", "sat", "sun"]), unique=True),
)
def test_whole_rehearsal_keeps_its_promises(
    errands: list[dict[str, object]], max_walk: float, avoid_steep: bool, family: list[str]
) -> None:
    req = RehearsalRequest.model_validate(
        {
            "home": {"lat": HOME_POINT[0], "lon": HOME_POINT[1]},
            "errands": errands,
            "walk": {"max_meters": max_walk, "avoid_steep": avoid_steep},
            "age_group": "75_84",
            "family_pickup_days": family,
        }
    )
    town = TownPlanners()
    context = RehearsalContext(
        places=town_places(),
        support_rules=[
            rule("half"),
            rule("v", type="annual_voucher", value_unit="yen", value_min=6000, modes=["taxi"]),
        ],
        support_table_empty=False,
        taxi_fare=taxi_fare(),
        home_municipality_code="00001",
        prefecture_wide_code="00000",
        holidays=frozenset(),
        calendar=None,
        tz=TZ,
    )
    s = rehearsal_settings()
    result = run_rehearsal(req, s, context, Planners(transit=town.transit, car=town.car))

    cost = result.week_cost
    assert cost.without_support.total_yen >= 0
    assert 0 <= cost.with_support.total_yen <= cost.without_support.total_yen
    visits = [v for d in result.week for v in d.visits]
    for e, r in zip(result.errands, errands, strict=True):
        mine = [v for v in visits if v.errand_id == e.errand_id]
        assert len(mine) + e.unassigned == e.times_per_week
        assert e.times_per_week == r["times_per_week"]
    assert all(len(d.visits) <= s.max_errands_per_day for d in result.week)
    assert result.family_burden.one_ways >= 0
