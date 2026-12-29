"""1つの用事・1つの行き先・1つの日について、行きと帰りから「緑・黄・赤」を判定する。

- 緑：行きも帰りも公共交通（と徒歩）で行ける
- 黄：片道だけ行ける（もう片道は家族の送迎かタクシー）
- 赤：行きも帰りも行けない
- 行き先が休み（用事の時間帯と開いている時間が合わない）日は available=False で、用事を入れない

行きは「時間帯の中で用事を終えられるように着く」、帰りは「用事が終わってから出て、帰宅の限度時刻
までに着く」ものを使える経路とする。限度時刻ちょうどの到着は間に合う。
緑が複数あれば、合計時間 → 待ち時間 → 費用の順で代表を選ぶ。合計時間は、家を出てから帰るまでのうち
用事をしている時間を除いたもの（乗る・歩く時間と、用事の前後や乗り換えで待つ時間）。乗る時間だけで
比べると、数分早い便のために何時間も待つ行き方を選んでしまう。
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, tzinfo
from itertools import pairwise

from rehearsal.core.routing import move_to
from rehearsal.core.slope import SlopeResult, apply_slope
from rehearsal.domain import Itinerary, Leg, Place, TimeMode, Weekday
from rehearsal.domain.place import TimeWindow, hhmm_to_minutes
from rehearsal.domain.rehearsal import (
    DayAssessment,
    Direction,
    Errand,
    ReasonCode,
    RehearsalSettings,
    Status,
    TripPlan,
    WalkPreference,
)

WEEKDAYS: list[Weekday] = list(Weekday)  # date.weekday() の順（月=0）
SHORT = {Direction.OUTBOUND: "out", Direction.RETURN: "ret"}
SECONDS_PER_MINUTE = 60


def weekday_of(day: date) -> Weekday:
    return WEEKDAYS[day.weekday()]


def at_minutes(day: date, minutes: int, tz: tzinfo) -> datetime:
    """その日の 0:00 から minutes 分後（24:00 も書ける）。"""
    return datetime.combine(day, time(0), tzinfo=tz) + timedelta(minutes=minutes)


def stay_minutes(errand: Errand, place: Place) -> int:
    return errand.stay_minutes or place.default_stay_minutes


def errand_windows(
    errand: Errand, place: Place, day: date, settings: RehearsalSettings
) -> list[tuple[int, int]]:
    """その日に用事ができる時間帯（分）。行き先の開いている時間と用事の時間帯の重なりで、
    滞在時間より短いものは除く。営業時間が不明な行き先は default_open_window を使う。"""
    if place.open_windows is None:
        base = [settings.default_open_window]
    else:
        base = place.open_windows.get(weekday_of(day), [])
    windows = [(w.start_minutes, w.end_minutes) for w in base]
    if errand.window is not None:
        ws, we = errand.window.start_minutes, errand.window.end_minutes
        windows = [(max(s, ws), min(e, we)) for s, e in windows]
    stay = stay_minutes(errand, place)
    return [(s, e) for s, e in windows if e - s >= stay]


def rename_legs(itinerary: Itinerary, prefix: str) -> Itinerary:
    legs = [leg.model_copy(update={"id": f"{prefix}-{i}"}) for i, leg in enumerate(itinerary.legs)]
    return itinerary.model_copy(update={"legs": legs})


def inner_wait_seconds(itinerary: Itinerary) -> float:
    """経路の中の待ち時間（区間と区間のすき間の合計）。"""
    legs = itinerary.legs
    return sum(max(0.0, (b.start_time - a.end_time).total_seconds()) for a, b in pairwise(legs))


def fare_of(itinerary: Itinerary) -> int:
    return sum(leg.fare_yen or 0 for leg in itinerary.legs if leg.is_transit)


def fare_unknown(itinerary: Itinerary) -> bool:
    return any(leg.is_transit and leg.fare_yen is None for leg in itinerary.legs)


def duration_seconds(itinerary: Itinerary) -> float:
    return (itinerary.end_time - itinerary.start_time).total_seconds()


@dataclass(frozen=True)
class Option:
    """片道の候補（坂で歩く時間を補正したもの）。"""

    slope: SlopeResult
    walk_ok: bool

    @property
    def itinerary(self) -> Itinerary:
        return self.slope.itinerary

    @property
    def flexible(self) -> bool:
        """徒歩だけ（出発の時刻を自由に動かせる）。"""
        return not self.itinerary.has_transit

    def usable(self, *, relax_steep: bool, relax_walk: bool, transit_only: bool) -> bool:
        if transit_only and self.flexible:
            return False
        if self.slope.connection_lost:
            return False
        if self.slope.blocked_by_steep and not relax_steep:
            return False
        return self.walk_ok or relax_walk


def make_options(
    itineraries: Sequence[Itinerary],
    prefix: str,
    walk: WalkPreference,
    settings: RehearsalSettings,
) -> list[Option]:
    options = []
    for it in itineraries:
        slope = apply_slope(rename_legs(it, prefix), settings, avoid_steep=walk.avoid_steep)
        walk_ok = it.walk_distance_m < walk.max_meters + settings.walk_limit_slack_m
        options.append(Option(slope=slope, walk_ok=walk_ok))
    return options


@dataclass(frozen=True)
class Fit:
    """時刻を合わせた片道（行きなら用事の始まりと終わりも）。"""

    option: Option
    itinerary: Itinerary
    errand_start: datetime
    errand_end: datetime
    wait_s: float  # 行き：着いてから用事が始まるまで／帰り：用事の後、出発まで


@dataclass(frozen=True)
class Day:
    """判定に使うその日の値。"""

    windows: list[tuple[datetime, datetime]]
    stay: timedelta
    day_start: datetime
    return_limit: datetime
    max_early: timedelta
    # ほかの用事で出かけている時間（家を出てから帰るまで）。ここに重ならないようにする
    busy: tuple[tuple[datetime, datetime], ...] = ()
    # タクシーや送迎の片道にかかる時間の見積もり（重ならないかを見るためだけに使う）
    ride: timedelta = timedelta(0)

    def free(self, leave: datetime, back: datetime) -> bool:
        return all(back <= start or end <= leave for start, end in self.busy)


Relax = tuple[bool, bool, bool]  # (急坂を許す, 歩く距離を許す, 公共交通だけ)


def outbound_fits(
    options: Sequence[Option], day: Day, relax: Relax, starts: Collection[datetime] = ()
) -> list[Fit]:
    """starts：歩いて行くとき、時間帯の始まりのほかに試す、用事の始まり（帰りの便に合わせる）。"""
    fits = []
    for o in options:
        if not o.usable(relax_steep=relax[0], relax_walk=relax[1], transit_only=relax[2]):
            continue
        for ws, we in day.windows:
            if o.flexible:
                # 徒歩だけ：時間帯の始まりに着くように出る（1日の始まりより前には出ない）
                walk = timedelta(seconds=duration_seconds(o.itinerary))
                others = {*starts, *(end + walk for _, end in day.busy)}
                arrivals = [ws, *sorted(s for s in others if ws < s < we)]
                trips = [move_to(o.itinerary, TimeMode.ARRIVE, s) for s in arrivals]
                if trips[0].start_time < day.day_start:
                    trips[0] = move_to(o.itinerary, TimeMode.DEPART, day.day_start)
            else:
                trips = [o.itinerary]
                if (
                    o.itinerary.start_time < day.day_start
                    or o.itinerary.end_time < ws - day.max_early
                ):
                    continue
            for it in trips:
                start = max(it.end_time, ws)
                end = start + day.stay
                if end > we or end > day.return_limit:
                    continue
                fits.append(Fit(o, it, start, end, (start - it.end_time).total_seconds()))
    return fits


def return_fit(option: Option, errand_end: datetime, day: Day) -> tuple[Itinerary, float] | None:
    """用事が errand_end に終わったときに、この帰りの経路が使えるか。
    使えるなら、時刻を合わせた経路と、出発までの待ち時間（秒）。"""
    it = option.itinerary
    if option.flexible:
        it = move_to(it, TimeMode.DEPART, errand_end)
    if it.start_time < errand_end or it.end_time > day.return_limit:
        return None
    return it, (it.start_time - errand_end).total_seconds()


def return_fits_after(
    options: Sequence[Option], errand_end: datetime, day: Day, relax: Relax
) -> list[tuple[Option, Itinerary, float]]:
    found = []
    for o in options:
        if not o.usable(relax_steep=relax[0], relax_walk=relax[1], transit_only=relax[2]):
            continue
        fit = return_fit(o, errand_end, day)
        if fit is not None:
            found.append((o, *fit))
    return found


def taxi_starts(day: Day, ws: datetime) -> list[datetime]:
    """行きが送迎かタクシーのときに試す、用事の始まり（時間帯の始まりと、ほかの用事から帰ったあと）。"""
    return [ws, *sorted(end + day.ride for _, end in day.busy if end + day.ride > ws)]


def return_only_fits(options: Sequence[Option], day: Day, relax: Relax) -> list[Fit]:
    """行きは送迎かタクシーで、帰りだけ公共交通にするときの候補。
    帰りの便に合わせて、用事をできるだけ遅く（待ちが短く）する。"""
    fits = []
    for o in options:
        if not o.usable(relax_steep=relax[0], relax_walk=relax[1], transit_only=relax[2]):
            continue
        for ws, we in day.windows:
            if o.flexible:
                ends = [s + day.stay for s in taxi_starts(day, ws)]
            else:
                ends = [min(we, o.itinerary.start_time)]
            for end in ends:
                if end - day.stay < ws or end > we:
                    continue
                fit = return_fit(o, end, day)
                if fit is not None:
                    fits.append(Fit(o, fit[0], end - day.stay, end, fit[1]))
    return fits


def failure_reasons(
    feasible: Callable[[Relax], bool],
    has_transit: bool,
    timing: ReasonCode,
    *,
    served_other_days: bool = True,
) -> list[ReasonCode]:
    """片道が使えない理由。重い順に並べる。
    その日に公共交通の経路が無く、ほかの曜日にはあるときだけ NO_SERVICE_THAT_DAY にする
    （どの曜日にも無いなら、そもそもバスでは行けない場所なので、歩けない理由だけを出す）。"""
    codes: list[ReasonCode] = []
    if not has_transit:
        if served_other_days:
            codes.append(ReasonCode.NO_SERVICE_THAT_DAY)
    elif not feasible((True, True, True)):
        codes.append(timing)
    if feasible((True, False, False)):
        codes.append(ReasonCode.TOO_STEEP)
    elif feasible((False, True, False)):
        codes.append(ReasonCode.TOO_FAR_WALK)
    elif feasible((True, True, False)):
        codes += [ReasonCode.TOO_STEEP, ReasonCode.TOO_FAR_WALK]
    if not codes:
        codes.append(timing)  # 乗り継げないなど
    return codes


def trip_plan(direction: Direction, option: Option, it: Itinerary, wait_s: float) -> TripPlan:
    return TripPlan(
        direction=direction,
        leg_ids=[leg.id for leg in it.legs],
        start_time=it.start_time,
        end_time=it.end_time,
        walk_distance_m=round(it.walk_distance_m, 1),
        wait_minutes=round((inner_wait_seconds(it) + wait_s) / SECONDS_PER_MINUTE, 1),
        fare_yen=fare_of(it),
        fare_unknown=fare_unknown(it),
        extra_walk_seconds=option.slope.extra_seconds,
        steep_sections=option.slope.steep_sections,
    )


def one_way_key(fit: Fit) -> tuple[float, float, int]:
    it = fit.itinerary
    return (
        duration_seconds(it) + fit.wait_s,
        inner_wait_seconds(it) + fit.wait_s,
        fare_of(it),
    )


@dataclass(frozen=True)
class DayOutcome:
    assessment: DayAssessment
    outbound: TripPlan | None = None
    return_trip: TripPlan | None = None
    legs: list[Leg] = field(default_factory=list)
    missing_elevation: bool = False
    fare_unknown: bool = False


STRICT: Relax = (False, False, False)


@dataclass
class Memo:
    """同じ経路を使って条件だけを変え、何度も計算するときの、途中の結果の控え。

    id_prefix（用事・行き先・日）が同じなら経路も同じ、という間だけ使い回せる。

    options は場所を取る（街なかでは1つの歩き方で数百MB）ので、いまの歩き方の分だけを持つ。
    歩き方ごとに続けて計算するので、前の歩き方の分はもう使わない（使っても、作り直すだけ）。
    """

    options: dict[str, list[Option]] = field(default_factory=dict)
    options_walk: tuple[float, bool] | None = None
    days: dict[tuple[str, TimeWindow | None, int, float, bool], DayOutcome] = field(
        default_factory=dict
    )

    def make_options(
        self,
        itineraries: Sequence[Itinerary],
        prefix: str,
        walk: WalkPreference,
        settings: RehearsalSettings,
    ) -> list[Option]:
        now = (walk.max_meters, walk.avoid_steep)
        if now != self.options_walk:
            self.options.clear()
            self.options_walk = now
        if prefix not in self.options:
            self.options[prefix] = make_options(itineraries, prefix, walk, settings)
        return self.options[prefix]


def assess_day(
    *,
    errand: Errand,
    place: Place,
    day: date,
    outbound: Sequence[Itinerary],
    returns: Sequence[Itinerary],
    walk: WalkPreference,
    settings: RehearsalSettings,
    tz: tzinfo,
    id_prefix: str,
    served_in_week: tuple[bool, bool] = (True, True),
    memo: Memo | None = None,
) -> DayOutcome:
    """served_in_week：行き・帰りのそれぞれに、週のどこかで公共交通の経路があるか。"""
    memo = memo or Memo()
    key = (id_prefix, errand.window, stay_minutes(errand, place), walk.max_meters, walk.avoid_steep)
    if key not in memo.days:
        assessed = _assess_day(
            errand=errand,
            place=place,
            day=day,
            outbound=outbound,
            returns=returns,
            walk=walk,
            settings=settings,
            tz=tz,
            id_prefix=id_prefix,
            served_in_week=served_in_week,
            memo=memo,
        )
        assert assessed is not None  # ほかの用事（busy）を渡していないので、必ず判定がある
        memo.days[key] = assessed
    return memo.days[key]


def family_day(
    *,
    errand: Errand,
    place: Place,
    day: date,
    walk: WalkPreference,
    settings: RehearsalSettings,
    tz: tzinfo,
    busy: tuple[tuple[datetime, datetime], ...] = (),
    ride: timedelta = timedelta(0),
) -> DayOutcome | None:
    """行きも帰りも家族の車のとき。便を待たないので、時間帯の始まりから用事をする。
    ほかの用事の時間（busy）に重ならない始まりが無いときだけ None。"""
    # 公共交通の便が1つも無い日と、用事の時刻の決め方は同じ
    found = _assess_day(
        errand=errand,
        place=place,
        day=day,
        outbound=[],
        returns=[],
        walk=walk,
        settings=settings,
        tz=tz,
        id_prefix="",
        served_in_week=(False, False),
        memo=Memo(),
        busy=busy,
        ride=ride,
    )
    if found is None or not found.assessment.available:
        return found
    update = {"status": Status.FAMILY, "reasons": []}
    return replace(found, assessment=found.assessment.model_copy(update=update))


def assess_day_around(
    *,
    errand: Errand,
    place: Place,
    day: date,
    outbound: Sequence[Itinerary],
    returns: Sequence[Itinerary],
    walk: WalkPreference,
    settings: RehearsalSettings,
    tz: tzinfo,
    id_prefix: str,
    served_in_week: tuple[bool, bool],
    busy: tuple[tuple[datetime, datetime], ...],
    ride: timedelta,
    memo: Memo | None = None,
) -> DayOutcome | None:
    """assess_day と同じ判定で、ほかの用事の時間（busy）に重ならない行き方。無ければ None。"""
    return _assess_day(
        errand=errand,
        place=place,
        day=day,
        outbound=outbound,
        returns=returns,
        walk=walk,
        settings=settings,
        tz=tz,
        id_prefix=id_prefix,
        served_in_week=served_in_week,
        memo=memo or Memo(),
        busy=busy,
        ride=ride,
    )


def _assess_day(
    *,
    errand: Errand,
    place: Place,
    day: date,
    outbound: Sequence[Itinerary],
    returns: Sequence[Itinerary],
    walk: WalkPreference,
    settings: RehearsalSettings,
    tz: tzinfo,
    id_prefix: str,
    served_in_week: tuple[bool, bool],
    memo: Memo,
    busy: tuple[tuple[datetime, datetime], ...] = (),
    ride: timedelta = timedelta(0),
) -> DayOutcome | None:
    """busy が空なら必ず判定を返す。busy に重ならない行き方が無いときだけ None。"""
    weekday = weekday_of(day)
    windows = errand_windows(errand, place, day, settings)
    if not windows:
        return DayOutcome(
            DayAssessment(
                date=day,
                weekday=weekday,
                available=False,
                status=Status.RED,
                reasons=[ReasonCode.PLACE_CLOSED],
            )
        )

    ctx = Day(
        windows=[(at_minutes(day, s, tz), at_minutes(day, e, tz)) for s, e in windows],
        stay=timedelta(minutes=stay_minutes(errand, place)),
        day_start=at_minutes(day, hhmm_to_minutes(settings.day_start), tz),
        return_limit=at_minutes(day, hhmm_to_minutes(settings.return_limit), tz),
        max_early=timedelta(minutes=settings.max_early_arrival_minutes),
        busy=busy,
        ride=ride,
    )
    out_opts = memo.make_options(outbound, f"{id_prefix}-out", walk, settings)
    ret_opts = memo.make_options(returns, f"{id_prefix}-ret", walk, settings)
    missing = any(o.slope.missing_elevation for o in out_opts + ret_opts)

    # 歩いて行くときは、帰りの便に合わせて遅く出てもよい（用事のあとの待ちが減る）
    ret_starts = {
        o.itinerary.start_time - ctx.stay
        for o in ret_opts
        if not o.flexible and o.usable(relax_steep=False, relax_walk=False, transit_only=False)
    }
    out_fits = outbound_fits(out_opts, ctx, STRICT, ret_starts)
    pairs = [
        (f, r, it, w)
        for f in out_fits
        for r, it, w in return_fits_after(ret_opts, f.errand_end, ctx, STRICT)
    ]

    def outcome(
        status: Status,
        reasons: list[ReasonCode],
        start: datetime,
        end: datetime,
        out: tuple[Option, Itinerary, float] | None,
        ret: tuple[Option, Itinerary, float] | None,
    ) -> DayOutcome:
        legs = [leg for x in (out, ret) if x is not None for leg in x[1].legs]
        its = [x[1] for x in (out, ret) if x is not None]
        out_plan = trip_plan(Direction.OUTBOUND, *out) if out else None
        ret_plan = trip_plan(Direction.RETURN, *ret) if ret else None
        return DayOutcome(
            DayAssessment(
                date=day,
                weekday=weekday,
                available=True,
                status=status,
                reasons=reasons,
                errand_start=start,
                errand_end=end,
                outbound=out_plan,
                return_trip=ret_plan,
            ),
            outbound=out_plan,
            return_trip=ret_plan,
            legs=legs,
            missing_elevation=missing,
            fare_unknown=any(fare_unknown(it) for it in its),
        )

    if pairs:
        pairs = [p for p in pairs if ctx.free(p[0].itinerary.start_time, p[2].end_time)]
        if not pairs:
            return None
        f, r, it, w = min(
            pairs,
            key=lambda p: (
                one_way_key(p[0])[0] + duration_seconds(p[2]) + p[3],
                one_way_key(p[0])[1] + inner_wait_seconds(p[2]) + p[3],
                fare_of(p[0].itinerary) + fare_of(p[2]),
            ),
        )
        return outcome(
            Status.GREEN,
            [],
            f.errand_start,
            f.errand_end,
            (f.option, f.itinerary, f.wait_s),
            (r, it, w),
        )

    def out_feasible(relax: Relax) -> bool:
        return bool(outbound_fits(out_opts, ctx, relax))

    def ret_feasible_after_out(relax: Relax) -> bool:
        return any(return_fits_after(ret_opts, f.errand_end, ctx, relax) for f in out_fits)

    def ret_feasible_alone(relax: Relax) -> bool:
        return bool(return_only_fits(ret_opts, ctx, relax))

    out_has_transit = any(not o.flexible for o in out_opts)
    ret_has_transit = any(not o.flexible for o in ret_opts)

    if out_fits:
        # 行きは行ける・帰りが無い → 黄（帰りは送迎かタクシー）
        reasons = failure_reasons(
            ret_feasible_after_out,
            ret_has_transit,
            ReasonCode.NO_RETURN_TRIP,
            served_other_days=served_in_week[1],
        )
        free = [x for x in out_fits if ctx.free(x.itinerary.start_time, x.errand_end + ride)]
        if not free:
            return None
        best = min(free, key=one_way_key)
        out = (best.option, best.itinerary, best.wait_s)
        return outcome(Status.YELLOW, reasons, best.errand_start, best.errand_end, out, None)

    out_reasons = failure_reasons(
        out_feasible,
        out_has_transit,
        ReasonCode.NO_OUTBOUND_TRIP,
        served_other_days=served_in_week[0],
    )
    ret_only = return_only_fits(ret_opts, ctx, STRICT)
    if ret_only:
        # 帰りだけ行ける → 黄（行きは送迎かタクシー）
        ret_only = [x for x in ret_only if ctx.free(x.errand_start - ride, x.itinerary.end_time)]
        if not ret_only:
            return None
        best = min(ret_only, key=one_way_key)
        ret = (best.option, best.itinerary, best.wait_s)
        return outcome(Status.YELLOW, out_reasons, best.errand_start, best.errand_end, None, ret)

    ret_reasons = failure_reasons(
        ret_feasible_alone,
        ret_has_transit,
        ReasonCode.NO_RETURN_TRIP,
        served_other_days=served_in_week[1],
    )
    reasons = list(dict.fromkeys(out_reasons + ret_reasons))
    start = next(
        (
            s
            for ws, we in ctx.windows
            for s in taxi_starts(ctx, ws)
            if s + ctx.stay <= we and ctx.free(s - ride, s + ctx.stay + ride)
        ),
        None,
    )
    if start is None:
        return None
    return outcome(Status.RED, reasons, start, start + ctx.stay, None, None)
