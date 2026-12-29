"""徒歩区間の坂：標高から勾配を計算し、歩く時間を補正し、急坂を見つける。

- (a) 上り坂の高さ（m）× 坂の係数（秒/m）だけ、その徒歩区間の時間を増やす。
  経路エンジンが自分で坂の分を時間に入れているとき（engine_slope_seconds）は、先にそれを除く。
  乗る前の徒歩は家を早く出る（出発を前へずらす）、降りた後の徒歩は着くのが遅れる、
  乗り換えの徒歩は次の便に間に合わなくなれば「乗り継げない」にする
- (b) 勾配がしきい値以上の範囲を急坂（steep_sections）として返す
- (c) avoid_steep のときは、急坂を含む経路を「使えない」にする
- 標高が無い徒歩区間は補正なしで通し、missing_elevation で知らせる
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from functools import lru_cache

from rehearsal.domain import ElevationPoint, Itinerary, Leg, LegMode
from rehearsal.domain.rehearsal import RehearsalSettings, SteepSection

MSG_NO_ELEVATION = "標高データなし（坂の補正をしていない徒歩区間がある）"
PERCENT = 100.0
# 朝から夕方までの便はどれも同じ道を歩くので、同じ標高の計算は控えを使い回す（この種類の数まで）
SAME_WALKS = 2048

Profile = tuple[ElevationPoint, ...]


@dataclass(frozen=True)
class Segment:
    start_m: float
    end_m: float
    rise_m: float

    @property
    def length_m(self) -> float:
        return self.end_m - self.start_m

    @property
    def grade_percent(self) -> float:
        return self.rise_m / self.length_m * PERCENT if self.length_m > 0 else 0.0


def segments(profile: Sequence[ElevationPoint]) -> list[Segment]:
    """標高の点を順につないだ区間。距離が前の点より増えない点は飛ばす。"""
    return list(_segments(tuple(profile)))


@lru_cache(maxsize=SAME_WALKS)
def _segments(profile: Profile) -> tuple[Segment, ...]:
    result: list[Segment] = []
    if not profile:
        return ()
    d0, z0 = profile[0]
    for d1, z1 in profile[1:]:
        if d1 > d0:
            result.append(Segment(d0, d1, z1 - z0))
            d0, z0 = d1, z1
    return tuple(result)


def uphill_rise_m(profile: Sequence[ElevationPoint]) -> float:
    return _uphill_rise_m(tuple(profile))


@lru_cache(maxsize=SAME_WALKS)
def _uphill_rise_m(profile: Profile) -> float:
    return sum(s.rise_m for s in _segments(profile) if s.rise_m > 0)


def extra_walk_seconds(profile: Sequence[ElevationPoint] | None, seconds_per_meter: float) -> float:
    if not profile:
        return 0.0
    return round(uphill_rise_m(profile) * seconds_per_meter)


def find_steep_sections(
    leg_id: str,
    profile: Sequence[ElevationPoint],
    *,
    threshold_percent: float,
    min_length_m: float,
    counts_downhill: bool,
) -> list[SteepSection]:
    """勾配がしきい値以上の区間が続く範囲。min_length_m より短い範囲は数えない。"""
    found = _steep(tuple(profile), threshold_percent, min_length_m, counts_downhill)
    return [
        SteepSection(
            leg_id=leg_id, start_m=start, end_m=end, grade_percent=grade, max_grade_percent=top
        )
        for start, end, grade, top in found
    ]


@lru_cache(maxsize=SAME_WALKS)
def _steep(
    profile: Profile, threshold_percent: float, min_length_m: float, counts_downhill: bool
) -> tuple[tuple[float, float, float, float], ...]:
    """急坂の（始まり m・終わり m・平均の勾配 %・いちばん急な所の勾配 %）。"""

    def is_steep(s: Segment) -> bool:
        grade = s.grade_percent if not counts_downhill else abs(s.grade_percent)
        return grade >= threshold_percent

    runs: list[list[Segment]] = []
    for seg in _segments(profile):
        if is_steep(seg):
            if runs and runs[-1][-1].end_m == seg.start_m:
                runs[-1].append(seg)
            else:
                runs.append([seg])
    sections = []
    for run in runs:
        length = run[-1].end_m - run[0].start_m
        if length < min_length_m:
            continue
        rise = sum(s.rise_m for s in run)
        sections.append(
            (
                round(run[0].start_m, 1),
                round(run[-1].end_m, 1),
                round(rise / length * PERCENT, 1),
                round(max(s.grade_percent for s in run), 1),
            )
        )
    return tuple(sections)


@dataclass(frozen=True)
class SlopeResult:
    itinerary: Itinerary  # 歩く時間を補正したもの
    extra_seconds: float
    steep_sections: list[SteepSection] = field(default_factory=list)
    missing_elevation: bool = False
    connection_lost: bool = False  # 乗り換えの徒歩が延びて次の便に間に合わない
    blocked_by_steep: bool = False  # avoid_steep で急坂を含む

    @property
    def usable(self) -> bool:
        return not (self.connection_lost or self.blocked_by_steep)


def _shift(leg: Leg, start: float, end: float) -> Leg:
    return leg.model_copy(
        update={
            "start_time": leg.start_time + timedelta(seconds=start),
            "end_time": leg.end_time + timedelta(seconds=end),
        }
    )


def apply_slope(
    itinerary: Itinerary, settings: RehearsalSettings, *, avoid_steep: bool
) -> SlopeResult:
    legs = itinerary.legs
    extras = [
        extra_walk_seconds(leg.elevation_profile, settings.uphill_seconds_per_meter)
        if leg.mode is LegMode.WALK
        else 0.0
        for leg in legs
    ]
    # 時刻をずらす秒数：経路エンジンが入れた坂の分を、こちらの坂の分に置き換える
    shifts = [
        extra - leg.engine_slope_seconds if leg.mode is LegMode.WALK else 0.0
        for leg, extra in zip(legs, extras, strict=True)
    ]
    missing = any(
        leg.mode is LegMode.WALK and leg.distance_m > 0 and not leg.elevation_profile
        for leg in legs
    )
    steep = [
        section
        for leg in legs
        if leg.mode is LegMode.WALK and leg.elevation_profile
        for section in find_steep_sections(
            leg.id,
            leg.elevation_profile,
            threshold_percent=settings.steep_grade_percent,
            min_length_m=settings.steep_min_length_m,
            counts_downhill=settings.steep_counts_downhill,
        )
    ]

    transit = [i for i, leg in enumerate(legs) if leg.is_transit]
    new_legs: list[Leg] = []
    lost = False
    if not transit:
        # 徒歩だけ：出発はそのまま、順に遅らせる
        delay = 0.0
        for leg, extra in zip(legs, shifts, strict=True):
            new_legs.append(_shift(leg, delay, delay + extra))
            delay += extra
    else:
        first, last = transit[0], transit[-1]
        for i, (leg, extra) in enumerate(zip(legs, shifts, strict=True)):
            if i < first:
                # 乗る前：その後ろの徒歩の延び（自分を含む）だけ早く出る
                before = sum(shifts[i:first])
                new_legs.append(_shift(leg, -before, -(before - extra)))
            elif i > last:
                # 降りた後：前の徒歩の延びの分だけ遅れる
                after = sum(shifts[last + 1 : i])
                new_legs.append(_shift(leg, after, after + extra))
            elif leg.mode is LegMode.WALK and extra:
                # 乗り換え：延びた分で次の便に間に合うか
                moved = _shift(leg, 0, extra)
                following = [legs[j] for j in transit if j > i]
                if following and moved.end_time > following[0].start_time:
                    lost = True
                new_legs.append(moved)
            else:
                new_legs.append(leg)

    adjusted = Itinerary(
        start_time=new_legs[0].start_time, end_time=new_legs[-1].end_time, legs=new_legs
    )
    return SlopeResult(
        itinerary=adjusted,
        extra_seconds=sum(extras),
        steep_sections=steep,
        missing_elevation=missing,
        connection_lost=lost,
        blocked_by_steep=avoid_steep and bool(steep),
    )
