from __future__ import annotations

from datetime import timedelta

from rehearsal.core.burden import family_burden, travel_by
from rehearsal.domain import PlaceCategory, Weekday
from rehearsal.domain.rehearsal import DayPlan, Status, TravelBy, Visit
from rehearsal_testkit import MONDAY, at


def visit(out_by: TravelBy, ret_by: TravelBy) -> Visit:
    return Visit(
        errand_id="e1",
        category=PlaceCategory.HOSPITAL,
        place_id="p1",
        place_name="行き先",
        status=Status.YELLOW,
        reasons=[],
        errand_start=at(9),
        errand_end=at(10),
        outbound_by=out_by,
        return_by=ret_by,
    )


def test_travel_by() -> None:
    assert travel_by(True, False) is TravelBy.TRANSIT
    assert travel_by(True, True) is TravelBy.FAMILY
    assert travel_by(False, True) is TravelBy.FAMILY
    assert travel_by(False, False) is TravelBy.TAXI


def test_one_ways_are_split_between_family_and_taxi() -> None:
    sat = MONDAY + timedelta(days=5)
    week = [
        DayPlan(
            date=MONDAY,
            weekday=Weekday.MON,
            family_pickup=False,
            visits=[visit(TravelBy.TRANSIT, TravelBy.TAXI)],
        ),
        DayPlan(
            date=sat,
            weekday=Weekday.SAT,
            family_pickup=True,
            visits=[visit(TravelBy.FAMILY, TravelBy.FAMILY)],
        ),
        DayPlan(
            date=MONDAY + timedelta(days=1),
            weekday=Weekday.TUE,
            family_pickup=False,
            visits=[visit(TravelBy.TRANSIT, TravelBy.TRANSIT)],
        ),
    ]
    result = family_burden(week)
    assert result.taxi_one_ways == 1
    assert result.family_one_ways == 2
    assert result.one_ways == 3
    assert result.family_days == [sat]


def test_no_burden_when_everything_is_transit() -> None:
    week = [DayPlan(date=MONDAY, weekday=Weekday.MON, family_pickup=True, visits=[])]
    result = family_burden(week)
    assert (result.one_ways, result.family_days) == (0, [])
