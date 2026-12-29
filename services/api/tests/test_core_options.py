"""「バスや列車に合わせると、行ける」の案（core/options.py）。"""

from __future__ import annotations

from typing import Any

from rehearsal.core.options import KnownRoutes, outcome_of, suggest_options
from rehearsal.core.rehearsal import Planners, run_rehearsal
from rehearsal.domain.rehearsal import (
    OptionKind,
    RehearsalOption,
    RehearsalRequest,
    Status,
    Suggestions,
)
from rehearsal.service import RecordingPlanners
from rehearsal_testkit import TownPlanners, settings
from test_core_rehearsal import context, request

# 近い病院（h1）は平日だけバスがある。行きは 8 時、帰りは 10 時半の 1 本ずつ
SUNDAY_H1 = {"category": "hospital", "times_per_week": 1, "place_id": "h1", "weekdays": ["sun"]}
AFTERNOON = {"start": "12:00", "end": "18:00"}
MORNING = {"start": "06:00", "end": "12:00"}


def suggest(
    req: RehearsalRequest, **overrides: Any
) -> tuple[Suggestions, TownPlanners, RecordingPlanners]:
    town = TownPlanners()
    recording = RecordingPlanners(Planners(transit=town.transit, car=town.car))
    s = settings(**overrides)
    result = run_rehearsal(req, s, context(), recording.planners())
    found = suggest_options(req, result, s, context(), recording.known(), recording.inner)
    return found, town, recording


def timetable(found: Suggestions) -> list[RehearsalOption]:
    return [o for o in found.options if o.kind is OptionKind.TIMETABLE]


def test_nothing_is_suggested_when_every_errand_is_reachable() -> None:
    found, _, _ = suggest(request({"category": "hospital", "times_per_week": 1}, family=[]))
    assert found.options == []


def test_moving_a_sunday_errand_to_a_bus_day_shows_which_bus_to_take() -> None:
    found, _, _ = suggest(request(SUNDAY_H1, family=[]))
    option = timetable(found)[0]
    assert (option.outcome.reachable, option.outcome.total) == (1, 1)
    assert option.request.errands[0].weekdays == ["mon"]
    [change] = option.changes
    assert (change.errand_id, change.from_weekday, change.weekday) == ("e1", "sun", "mon")
    assert change.outbound_ride is not None and change.return_ride is not None
    # 家を出て 100 秒歩き、2 分待って乗る
    assert f"{change.leaves_home_at:%H:%M}" == "08:00"
    assert f"{change.outbound_ride.departs_at:%H:%M}" == "08:03"
    assert change.leaves_home_at < change.arrives_at < change.return_ride.departs_at
    assert change.return_ride.departs_at < change.back_home_at


def test_changing_only_the_time_is_suggested_when_the_day_already_has_a_bus() -> None:
    req = request({**SUNDAY_H1, "weekdays": ["mon"], "window": AFTERNOON}, family=[])
    found, _, _ = suggest(req)
    option = timetable(found)[0]
    assert option.request.errands[0].weekdays == ["mon"]
    assert option.request.errands[0].window is not None
    assert option.request.errands[0].window.model_dump() == MORNING
    assert [(c.from_weekday, c.weekday) for c in option.changes] == [("mon", "mon")]


def test_two_errands_are_fitted_together_first() -> None:
    clinic = {"category": "hospital", "times_per_week": 1, "place_id": "h1", "weekdays": ["sat"]}
    found, _, _ = suggest(request(SUNDAY_H1, clinic, family=[]))
    both, *singles = timetable(found)
    assert (both.outcome.reachable, both.outcome.total) == (2, 2)
    assert {c.errand_id for c in both.changes} == {"e1", "e2"}
    # 同じバスに2つの用事は入れない（出かける時間が重なるので、別の曜日にする）
    assert len({c.weekday for c in both.changes}) == 2
    assert singles and all(o.outcome.reachable == 1 for o in singles)


def test_options_never_ask_for_family_taxi_or_fewer_errands() -> None:
    req = request(
        SUNDAY_H1, {**SUNDAY_H1, "times_per_week": 2, "weekdays": ["sat", "sun"]}, family=[]
    )
    found, _, _ = suggest(req)
    assert found.options
    for o in found.options:
        assert o.request.family_pickup_days == req.family_pickup_days
        assert [e.times_per_week for e in o.request.errands] == [
            e.times_per_week for e in req.errands
        ]
        assert [len(e.weekdays or []) for e in o.request.errands] == [
            len(e.weekdays or []) for e in req.errands
        ]


def test_every_option_shows_what_a_real_calculation_gives() -> None:
    """案に書いた結果は、その入力で計算し直した結果と同じ。経路は1回しか聞かない。"""
    req = request(SUNDAY_H1, {**SUNDAY_H1, "weekdays": ["sat"]}, family=[])
    base, _, _ = suggest(req)
    found, town, _ = suggest(req)
    assert found == base
    assert found.options and len(town.transit_calls) == 1
    for o in found.options:
        again = TownPlanners()
        planners = Planners(transit=again.transit, car=again.car)
        result = run_rehearsal(o.request, settings(), context(), planners)
        assert outcome_of(result) == o.outcome
        for c in o.changes:
            visits = {(d.weekday, v.errand_id): v for d in result.week for v in d.visits}
            visit = visits[(c.weekday, c.errand_id)]
            assert visit.outbound is not None
            assert visit.outbound.start_time == c.leaves_home_at


def test_transit_days_list_the_weekdays_with_a_way_there_and_back() -> None:
    found, _, _ = suggest(request({**SUNDAY_H1, "window": AFTERNOON}, family=[]))
    days = found.transit_days["e1"]
    assert [d.weekday for d in days] == ["mon", "tue", "wed", "thu", "fri"]
    assert days[0].fare_yen == 400
    assert not days[0].fare_unknown


def test_walking_more_is_suggested_only_when_no_day_works() -> None:
    walk = {"max_meters": 50, "avoid_steep": True}
    monday = {**SUNDAY_H1, "weekdays": ["mon"]}
    found, _, _ = suggest(request(monday, family=[], walk=walk))
    assert found.transit_days["e1"] == []
    kinds = [o.kind for o in found.options]
    assert kinds and OptionKind.TIMETABLE not in kinds
    assert all(o.outcome.reachable > 0 for o in found.options)
    # 平日に動かせば行けるなら、歩く距離をのばす案は出さない
    found, _, _ = suggest(request(SUNDAY_H1, family=[]))
    assert {o.kind for o in found.options} == {OptionKind.TIMETABLE}


def test_known_routes_are_enough_for_every_option() -> None:
    """経路の表に無いものを聞いたら KeyError になる。案の計算では起きない。"""
    req = request(
        SUNDAY_H1, {"category": "clinic", "times_per_week": 1, "weekdays": ["wed"]}, family=[]
    )
    town = TownPlanners()
    recording = RecordingPlanners(Planners(transit=town.transit, car=town.car))
    result = run_rehearsal(req, settings(), context(), recording.planners())
    assert any(v.status is not Status.GREEN for d in result.week for v in d.visits)
    known = KnownRoutes(transit=dict(recording.trips), car={})
    assert suggest_options(req, result, settings(), context(), known, recording.inner).options


def test_no_option_moves_an_errand_to_a_family_day() -> None:
    """案は、バスや列車で行ける日だけ。家族が送れる日（月曜）には動かさない。"""
    found, _, _ = suggest(request(SUNDAY_H1, family=["mon"]))
    moved = [c.weekday.value for o in timetable(found) for c in o.changes]
    assert moved
    assert "mon" not in moved


def test_no_options_when_the_family_can_drive() -> None:
    found, _, _ = suggest(request(SUNDAY_H1, family=["sun"]))
    assert found.options == []
