"""タクシー代の内訳（行き先ごとの回数・1回の運賃・道のり）と、1週間の費用が大きい理由。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import NamedTuple

from rehearsal.domain import Leg, LegMode
from rehearsal.domain.rehearsal import DayPlan, ReasonCode, TaxiRide, Visit, WeekCost

M_PER_KM = 1000
# バスや電車がその場所に届いていない（時刻が合わないのとは違う）ことを表す理由
OUT_OF_REACH = frozenset(
    {ReasonCode.NO_SERVICE_THAT_DAY, ReasonCode.TOO_FAR_WALK, ReasonCode.TOO_STEEP}
)


class _Key(NamedTuple):
    place_name: str
    fare_yen: int
    estimated: bool


def _taxi_legs(week: Sequence[DayPlan], legs: Mapping[str, Leg]) -> list[tuple[Visit, Leg]]:
    return [
        (visit, legs[leg_id])
        for day in week
        for visit in day.visits
        for leg_id in visit.taxi_leg_ids
    ]


def taxi_rides(week: Sequence[DayPlan], legs: Mapping[str, Leg]) -> list[TaxiRide]:
    """行き先・運賃・概算かどうかが同じものをまとめる。額の大きい順。

    回数 × 1回の運賃を全部足すと、支援を使う前のタクシー代になる。
    """
    groups: dict[_Key, list[Leg]] = {}
    for visit, leg in _taxi_legs(week, legs):
        key = _Key(visit.place_name, leg.fare_yen or 0, leg.fare_estimated)
        groups.setdefault(key, []).append(leg)
    rides = []
    for key, items in groups.items():
        rides.append(
            TaxiRide(
                place_name=key.place_name,
                trips=len(items),
                yen_per_trip=key.fare_yen,
                distance_m=sum(leg.distance_m for leg in items) / len(items),
                estimated=key.estimated,
                leg_ids=[leg.id for leg in items],
            )
        )
    return sorted(rides, key=lambda r: (-r.trips * r.yen_per_trip, r.place_name))


def high_cost_reason(
    cost: WeekCost,
    week: Sequence[DayPlan],
    legs: Mapping[str, Leg],
    *,
    threshold_yen: int,
    rail_included: bool = True,
) -> str | None:
    """支援なしの1週間の費用が threshold_yen 以上のとき、その理由を1行で。額は変えない。

    rail_included が偽（鉄道が計算に入っていない地域）なら、鉄道が届かないとは言わない。
    """
    total = cost.without_support.total_yen
    if total < threshold_yen:
        return None
    taxi = sum(
        i.amount_yen
        for i in cost.without_support.items
        if any(legs[leg_id].mode is LegMode.TAXI for leg_id in i.leg_ids)
    )
    if taxi * 2 < total:
        return "バスや電車に乗る回数が多いか、運賃の高い路線を使うため"
    rides = _taxi_legs(week, legs)
    unreachable = sum(bool(OUT_OF_REACH & set(visit.reasons)) for visit, _ in rides)
    km = sum(leg.distance_m for _, leg in rides) / len(rides) / M_PER_KM
    if unreachable * 2 >= len(rides):
        modes = "バスや鉄道" if rail_included else "バス"
        return f"{modes}が届かない場所への移動が多いため（タクシーは1回 平均 約{km:.0f}km）"
    return f"用事の時間に合うバスが無く、タクシーを使う回が多いため（1回 平均 約{km:.0f}km）"
