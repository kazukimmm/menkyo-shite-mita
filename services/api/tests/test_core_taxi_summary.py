"""タクシー代の内訳と、1週間の費用が大きい理由。架空の小さな町で確かめる。"""

from __future__ import annotations

from typing import Any

from rehearsal.core.taxi_summary import high_cost_reason, taxi_rides
from rehearsal.domain.rehearsal import ReasonCode, RehearsalResult
from rehearsal_testkit import TownPlanners
from test_core_rehearsal import DAILY_H1, request, run


def _result(town: TownPlanners | None = None, **kw: Any) -> RehearsalResult:
    return run(request(DAILY_H1), town, **kw)[0]


def _taxi_yen(result: RehearsalResult) -> int:
    return next(
        i.amount_yen for i in result.week_cost.without_support.items if i.category.value == "taxi"
    )


def test_trips_times_fare_is_the_taxi_cost() -> None:
    result = _result()
    assert result.taxi_rides
    total = sum(r.trips * r.yen_per_trip for r in result.taxi_rides)
    assert total == _taxi_yen(result)
    assert sum(r.trips for r in result.taxi_rides) == result.family_burden.taxi_one_ways
    assert not any(r.estimated for r in result.taxi_rides)


def test_estimated_rides_are_counted_apart() -> None:
    result = _result()
    first, *_ = result.taxi_rides
    legs = {
        leg.id: leg.model_copy(update={"fare_estimated": leg.id == first.leg_ids[0]})
        for leg in result.legs
    }
    rides = taxi_rides(result.week, legs)
    assert sum(len(r.leg_ids) for r in rides if r.estimated) == 1
    assert sum(r.trips for r in rides) == sum(r.trips for r in result.taxi_rides)


def test_reason_only_when_the_cost_is_high() -> None:
    result = _result()
    legs = {leg.id: leg for leg in result.legs}
    total = result.week_cost.without_support.total_yen

    def reason(threshold: int, reasons: list[ReasonCode] | None = None) -> str | None:
        week = result.week
        if reasons is not None:
            week = [
                d.model_copy(
                    update={"visits": [v.model_copy(update={"reasons": reasons}) for v in d.visits]}
                )
                for d in week
            ]
        return high_cost_reason(result.week_cost, week, legs, threshold_yen=threshold)

    assert reason(total + 1) is None
    far = reason(total, [ReasonCode.NO_SERVICE_THAT_DAY])
    late = reason(total, [ReasonCode.NO_RETURN_TRIP])
    assert far is not None and "バスや鉄道が届かない場所" in far
    bus_only = high_cost_reason(
        result.week_cost, result.week, legs, threshold_yen=0, rail_included=False
    )
    assert bus_only is not None and "鉄道" not in bus_only
    assert late is not None and "時間に合うバスが無く" in late
