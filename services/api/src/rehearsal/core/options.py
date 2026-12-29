"""行けない用事に、公共交通で行けるようにする案を出す。

中心は「用事の曜日や時刻を、バスや列車に合わせる」案。家族やタクシーに頼む案・用事の回数を減らす案は
出さない。どの案も、入力を変えて同じ計算をやり直し、行けない回数が本当に減るものだけを返す。

経路の問い合わせは1日の全部の便を聞いているので、曜日・時間帯・歩ける距離・坂を変えても同じ。
はじめの計算で求めた経路（transit）をそのまま使い、新しく聞くのは、足りないタクシーの道のりだけ。
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from rehearsal.core.rehearsal import Planners, RehearsalContext, run_rehearsal
from rehearsal.core.round_trip import Memo
from rehearsal.domain import CarRoute, Itinerary, Leg, Weekday
from rehearsal.domain.place import TimeWindow
from rehearsal.domain.rehearsal import (
    REACHED,
    CarQuery,
    DayPlan,
    Errand,
    OptionChange,
    OptionKind,
    Outcome,
    RehearsalOption,
    RehearsalRequest,
    RehearsalResult,
    RehearsalSettings,
    Ride,
    Status,
    Suggestions,
    TransitDay,
    TripPlan,
    Visit,
)

WEEKDAYS = list(Weekday)


@dataclass(frozen=True)
class KnownRoutes:
    """はじめの計算で求めた経路。"""

    transit: Mapping[str, Sequence[Itinerary]]
    car: Mapping[str, CarRoute | None]


def outcome_of(result: RehearsalResult) -> Outcome:
    visits = [v for d in result.week for v in d.visits]
    burden = result.family_burden
    return Outcome(
        reachable=sum(v.status in REACHED for v in visits),
        total=len(visits) + sum(e.unassigned for e in result.errands),
        yen_with_support=result.week_cost.with_support.total_yen,
        yen_without_support=result.week_cost.without_support.total_yen,
        taxi_one_ways=burden.taxi_one_ways,
        family_one_ways=burden.family_one_ways,
    )


def _missing(o: Outcome) -> int:
    return o.total - o.reachable


def _with_errand(request: RehearsalRequest, index: int, **update: object) -> RehearsalRequest:
    errands = [
        e.model_copy(update=update) if i == index else e for i, e in enumerate(request.errands)
    ]
    return request.model_copy(update={"errands": errands})


# --- どの曜日・どの時間帯なら行けるか ---


@dataclass(frozen=True)
class _Fit:
    """この時間帯にすると、この曜日に行ける。"""

    window: TimeWindow | None
    day: TransitDay


Fits = dict[Weekday, list[_Fit]]  # 曜日 → 行ける時間帯（いまの時間帯が先）


def _windows(errand: Errand, settings: RehearsalSettings) -> list[TimeWindow | None]:
    """試す時間帯。いまの時間帯が先、「いつでも」が最後（重なりなし）。"""
    return list(dict.fromkeys([errand.window, *settings.option_windows, None]))


def _fits(
    request: RehearsalRequest,
    result: RehearsalResult,
    index: int,
    settings: RehearsalSettings,
    context: RehearsalContext,
    known: KnownRoutes,
    memo: Memo,
) -> Fits:
    # 判定だけを見るので、タクシーの道のりは聞かない
    planners = Planners(
        transit=lambda queries: {q.key: known.transit[q.key] for q in queries},
        car=lambda queries: {q.key: None for q in queries},
    )
    errand, out = request.errands[index], result.errands[index]
    # 同じ時間帯なら、いまの行き先を先に
    places = sorted(out.candidate_place_ids, key=lambda p: p != out.place_id)
    found: Fits = {}
    for window in _windows(errand, settings):
        for place_id in places:
            only = errand.model_copy(
                update={"window": window, "weekdays": None, "place_id": place_id}
            )
            alone = request.model_copy(update={"errands": [only]})
            tried = run_rehearsal(alone, settings, context, planners, memo).errands[0]
            for d in tried.days:
                if not d.available or d.status is not Status.GREEN:
                    continue
                if d.outbound is None or d.return_trip is None:
                    continue
                same = found.setdefault(d.weekday, [])
                if any(f.window == window for f in same):
                    continue  # 先に見た行き先で行ける
                same.append(
                    _Fit(
                        window,
                        TransitDay(
                            weekday=d.weekday,
                            place_name=tried.place_name or "",
                            leaves_home_at=d.outbound.start_time,
                            back_home_at=d.return_trip.end_time,
                            fare_yen=d.outbound.fare_yen + d.return_trip.fare_yen,
                            fare_unknown=d.outbound.fare_unknown or d.return_trip.fare_unknown,
                            walk_distance_m=d.outbound.walk_distance_m
                            + d.return_trip.walk_distance_m,
                            wait_minutes=d.outbound.wait_minutes + d.return_trip.wait_minutes,
                        ),
                    )
                )
    # 用事ごとに行き先が違い、この先では使わない（街なかでは1つの用事で数十MB）
    memo.options.clear()
    return found


# --- 案 ---


@dataclass(frozen=True)
class _Idea:
    request: RehearsalRequest
    index: int
    # 変える大きさ：0 = 時刻だけ、1 = 曜日だけ、2 = 曜日と時刻
    size: int


def _ideas(request: RehearsalRequest, result: RehearsalResult, fits: Sequence[Fits]) -> list[_Idea]:
    """行けない用事を、行ける曜日・時間帯へ動かす入力。"""
    ideas = []
    for i, errand in enumerate(request.errands):
        errand_id = result.errands[i].errand_id
        bad = [
            d.weekday
            for d in result.week
            for v in d.visits
            if v.errand_id == errand_id and v.status not in REACHED
        ]
        if not bad:
            continue
        if errand.weekdays is None:
            windows = dict.fromkeys(f.window for by in fits[i].values() for f in by)
            ideas += [
                _Idea(_with_errand(request, i, window=w), i, 0)
                for w in windows
                if w != errand.window
            ]
            continue
        for old in bad:
            for new in WEEKDAYS:
                # 家族が送れる日へ動かす案は出さない（公共交通で行ける案だけにする）
                if new in request.family_pickup_days or (new != old and new in errand.weekdays):
                    continue
                days = [new if w == old else w for w in errand.weekdays]
                # 同じ曜日なら時刻のちがう全部を、別の曜日ならいまの時刻に近いもの1つを試す
                usable = fits[i].get(new, [])
                for fit in usable if new == old else usable[:1]:
                    if new == old and fit.window == errand.window:
                        continue
                    ideas.append(
                        _Idea(
                            _with_errand(request, i, weekdays=days, window=fit.window),
                            i,
                            (new != old) + (new != old and fit.window != errand.window),
                        )
                    )
    return ideas


def _span(visit: Visit) -> tuple[datetime, datetime]:
    """家を出てから帰るまで。"""
    start = visit.outbound.start_time if visit.outbound else visit.errand_start
    end = visit.return_trip.end_time if visit.return_trip else visit.errand_end
    return start, end


def _overlaps(week: Iterable[DayPlan]) -> int:
    """同じ日に、出かけている時間が重なる用事の組の数。"""
    count = 0
    for day in week:
        spans = sorted(_span(v) for v in day.visits)
        count += sum(b[0] < a[1] for i, a in enumerate(spans) for b in spans[i + 1 :])
    return count


def _ride(plan: TripPlan, legs: Mapping[str, Leg]) -> Ride | None:
    first = next((legs[i] for i in plan.leg_ids if legs[i].is_transit), None)
    if first is None:
        return None
    return Ride(
        mode=first.mode,
        route_name=first.route_name,
        stop_name=first.from_name,
        departs_at=first.start_time,
    )


def _changes(before: RehearsalResult, after: RehearsalResult) -> list[OptionChange]:
    """前と曜日か時刻が変わった用事。曜日が変わった分は、なくなった曜日と順に組にする。"""
    legs = {leg.id: leg for leg in after.legs}
    changes = []
    for errand in before.errands:

        def by_day(
            result: RehearsalResult, errand_id: str = errand.errand_id
        ) -> dict[Weekday, Visit]:
            return {d.weekday: v for d in result.week for v in d.visits if v.errand_id == errand_id}

        old, new = by_day(before), by_day(after)
        gone = iter([w for w in old if w not in new])
        for weekday, v in new.items():
            was = old.get(weekday)
            if was is not None and _span(was) == _span(v) and was.place_id == v.place_id:
                continue
            from_weekday = weekday if was is not None else next(gone, weekday)
            if v.outbound is None or v.return_trip is None:
                continue
            changes.append(
                OptionChange(
                    errand_id=v.errand_id,
                    category=v.category,
                    from_weekday=from_weekday,
                    weekday=weekday,
                    place_name=v.place_name,
                    outbound_ride=_ride(v.outbound, legs),
                    return_ride=_ride(v.return_trip, legs),
                    leaves_home_at=v.outbound.start_time,
                    arrives_at=v.outbound.end_time,
                    back_home_at=v.return_trip.end_time,
                )
            )
    return sorted(changes, key=lambda c: c.leaves_home_at)


def suggest_options(
    request: RehearsalRequest,
    result: RehearsalResult,
    settings: RehearsalSettings,
    context: RehearsalContext,
    known: KnownRoutes,
    planners: Planners,
) -> Suggestions:
    """公共交通で行けるようにする案と、行けない用事ごとの行ける日。

    案の順：全部まとめて合わせる案 → 用事ごとの案
    （行けない回数が減る順、変える所が少ない順、安い順）。
    用事ごとの案は、時刻だけを変えるものと曜日を変えるものを1つずつまで。
    それでも行けない用事が残るときだけ、もう少し歩く・急な坂も歩く案を足す。
    """
    base = outcome_of(result)
    if _missing(base) == 0:
        return Suggestions(options=[], transit_days={})
    # 行けない用事だけ、行ける日を探す
    stuck = {v.errand_id for d in result.week for v in d.visits if v.status not in REACHED}
    memo = Memo()
    fits = [
        _fits(request, result, i, settings, context, known, memo) if out.errand_id in stuck else {}
        for i, out in enumerate(result.errands)
    ]
    transit_days = {
        out.errand_id: [fits[i][w][0].day for w in WEEKDAYS if w in fits[i]]
        for i, out in enumerate(result.errands)
    }

    cars = dict(known.car)

    def car(queries: Sequence[CarQuery]) -> Mapping[str, CarRoute | None]:
        new = [q for q in queries if q.key not in cars]
        if new:
            cars.update(planners.car(new))
        return {q.key: cars[q.key] for q in queries}

    reuse = Planners(
        transit=lambda queries: {q.key: known.transit[q.key] for q in queries}, car=car
    )

    def tries(
        now_request: RehearsalRequest, now: RehearsalResult
    ) -> Iterator[tuple[tuple[int, int, int], _Idea, RehearsalResult]]:
        """行けない回数が減り、出かける時間が新しく重ならないもの。"""
        for idea in _ideas(now_request, now, fits):
            after = run_rehearsal(idea.request, settings, context, reuse, memo)
            o = outcome_of(after)
            if _missing(o) < _missing(outcome_of(now)) and _overlaps(after.week) <= _overlaps(
                now.week
            ):
                yield (_missing(o), idea.size, o.yen_with_support), idea, after

    def option(idea: RehearsalRequest, after: RehearsalResult) -> RehearsalOption:
        return RehearsalOption(
            kind=OptionKind.TIMETABLE,
            request=idea,
            outcome=outcome_of(after),
            changes=_changes(result, after),
        )

    singles = sorted(tries(request, result), key=lambda t: t[0])
    picked: dict[tuple[int, bool], RehearsalOption] = {}
    for _, idea, after in singles:
        picked.setdefault((idea.index, idea.size > 0), option(idea.request, after))
    options = list(picked.values())

    # 1つ合わせても行けない用事が残るなら、続けて合わせてみる
    if singles:
        _, step, after = singles[0]
        changed = step.request
        steps = 1
        while _missing(outcome_of(after)) > 0:
            more = min(tries(changed, after), key=lambda t: t[0], default=None)
            if more is None:
                break
            _, step, after = more
            changed = step.request
            steps += 1
        if steps > 1:
            options.insert(0, option(changed, after))

    best = min((_missing(o.outcome) for o in options), default=_missing(base))
    if best > 0:
        memo.options.clear()
        options += _body_options(request, settings, context, reuse, best)
    return Suggestions(options=options, transit_days=transit_days)


def _body_options(
    request: RehearsalRequest,
    settings: RehearsalSettings,
    context: RehearsalContext,
    planners: Planners,
    best: int,
) -> Iterator[RehearsalOption]:
    """体力しだいの案：もう少し歩く（いちばん短い効く距離）・急な坂も歩く。
    曜日や時刻を合わせる案（best）より多く行けるものだけ。

    歩き方が毎回変わり、途中の結果は使い回せないので、控え（Memo）は渡さない。
    """

    def tried(
        kind: OptionKind, update: dict[str, object], meters: float | None = None
    ) -> RehearsalOption | None:
        changed = request.model_copy(update={"walk": request.walk.model_copy(update=update)})
        outcome = outcome_of(run_rehearsal(changed, settings, context, planners))
        if _missing(outcome) >= best:
            return None
        return RehearsalOption(kind=kind, request=changed, outcome=outcome, walk_meters=meters)

    for meters in sorted(settings.option_walk_meters):
        if meters > request.walk.max_meters:
            found = tried(OptionKind.WALK_MORE, {"max_meters": float(meters)}, float(meters))
            if found is not None:
                yield found
                break
    if request.walk.avoid_steep:
        found = tried(OptionKind.ALLOW_STEEP, {"avoid_steep": False})
        if found is not None:
            yield found
