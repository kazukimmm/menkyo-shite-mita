"""鉄道の区間の運賃を、駅と駅の運賃表から引く。

- 運賃表に直通の行（乗る駅 → 降りる駅）があればそれを使う。無ければ、境目の駅で区切って
  会社ごとの運賃を足す（境目の駅は地域設定 rail_fares.junctions）
- 2つの会社の合算と書いてある行も、境目の駅で区切って会社ごとに分ける（割引が会社ごとのため）
- 特急（limited_express_routes）は、その区間の自由席特急料金を足す
- 続けて列車に乗り換えるときは、同じ会社の区間を通しの運賃（1枚の切符）にする。
  特急料金は列車ごと
- 運賃が見つからなければ None（不明）のままにする
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property

from rehearsal.domain import FarePart, Itinerary, Leg, LegMode


@dataclass(frozen=True)
class RailFare:
    # その区間の運賃を受け取る会社（GTFS の agency_id）。2つ以上なら合算の行
    agency_ids: tuple[str, ...]
    fare_yen: int
    # 自由席特急料金。None は特急が止まらない区間
    express_yen: int | None = None
    needs_review: bool = False


@dataclass(frozen=True)
class RailFareTable:
    fares: Mapping[tuple[str, str], RailFare] = field(default_factory=dict)
    # 会社の境目の駅（先に書いたものから試す）
    junctions: tuple[str, ...] = ()
    express_route_ids: frozenset[str] = frozenset()

    @cached_property
    def agency_ids(self) -> frozenset[str]:
        return frozenset(a for f in self.fares.values() for a in f.agency_ids)


def fare_parts(
    table: RailFareTable, start: str, end: str, *, express: bool = False
) -> list[FarePart] | None:
    """乗る駅から降りる駅までの運賃を、会社ごとに分けたもの。分からなければ None。"""
    row = table.fares.get((start, end))
    if row is not None and len(row.agency_ids) == 1:
        if express and row.express_yen is None:
            return None
        return [
            FarePart(
                agency_id=row.agency_ids[0],
                from_name=start,
                to_name=end,
                fare_yen=row.fare_yen,
                express_fee_yen=(row.express_yen or 0) if express else 0,
                needs_review=row.needs_review,
            )
        ]
    for junction in table.junctions:
        halves = table.fares.get((start, junction)), table.fares.get((junction, end))
        if None in halves:
            continue
        # 合算の行を分けるときは、1つの会社の行だけを使う（分け方がいつまでも続かないように）
        if row is not None and any(h and len(h.agency_ids) != 1 for h in halves):
            continue
        first = fare_parts(table, start, junction, express=express)
        second = fare_parts(table, junction, end, express=express)
        if first is None or second is None:
            continue
        parts = first + second
        if row is None or sum(p.fare_yen for p in parts) == row.fare_yen:
            return parts
    return None


def _through(table: RailFareTable, a: FarePart, b: FarePart) -> FarePart | None:
    """続けて乗る同じ会社の2区間を、通しの運賃にしたもの。できなければ None。"""
    if a.agency_id != b.agency_id or a.to_name != b.from_name:
        return None
    row = table.fares.get((a.from_name, b.to_name))
    if row is None or row.agency_ids != (a.agency_id,):
        return None
    # 仮: 通しの運賃がどちらかの区間より安いのは、折り返して乗るとき。通しにしない
    # （docs/open-questions.md #86）
    if row.fare_yen < max(a.fare_yen, b.fare_yen):
        return None
    return a.model_copy(
        update={
            "to_name": b.to_name,
            "fare_yen": row.fare_yen,
            "needs_review": row.needs_review,
        }
    )


def apply_rail_fares(itinerary: Itinerary, table: RailFareTable) -> Itinerary:
    """経路の中の鉄道の区間に、運賃表の運賃を入れる。ほかの区間は変えない。"""
    agencies = table.agency_ids
    legs: list[Leg] = []
    # 直前の列車の、最後の会社の区間（どの区間に入れたか・その中の何番目か）
    last: tuple[int, int] | None = None
    for leg in itinerary.legs:
        if leg.mode is not LegMode.RAIL or leg.agency_id not in agencies:
            legs.append(leg)
            # 駅の中を歩くだけなら、続けて乗るとみなす
            if leg.mode is not LegMode.WALK:
                last = None
            continue
        express = leg.route_id in table.express_route_ids
        parts = fare_parts(table, leg.from_name, leg.to_name, express=express)
        if parts is None:
            legs.append(leg.model_copy(update={"fare_yen": None, "fare_parts": []}))
            last = None
            continue
        joined = False
        if last is not None and (at := _through(table, _part(legs, last), parts[0])) is not None:
            # 通しの運賃は、先に乗った区間に入れる。特急料金は列車ごと
            _replace_part(legs, last, at)
            joined = True
            parts = [parts[0].model_copy(update={"fare_yen": 0}), *parts[1:]]
        legs.append(_with_parts(leg, parts, joined))
        if not (joined and len(parts) == 1):
            last = (len(legs) - 1, len(parts) - 1)
    return itinerary.model_copy(update={"legs": legs})


def _part(legs: Sequence[Leg], at: tuple[int, int]) -> FarePart:
    return legs[at[0]].fare_parts[at[1]]


def _with_parts(leg: Leg, parts: list[FarePart], joined: bool) -> Leg:
    return leg.model_copy(
        update={
            "fare_yen": sum(p.fare_yen + p.express_fee_yen for p in parts),
            "fare_parts": parts,
            "fare_with_previous": joined,
        }
    )


def _replace_part(legs: list[Leg], at: tuple[int, int], part: FarePart) -> None:
    leg = legs[at[0]]
    parts = [part if i == at[1] else p for i, p in enumerate(leg.fare_parts)]
    legs[at[0]] = _with_parts(leg, parts, leg.fare_with_previous)


def unknown_rail_legs(legs: Sequence[Leg]) -> int:
    """運賃が分からない鉄道の区間の数。"""
    return sum(1 for leg in legs if leg.mode is LegMode.RAIL and leg.fare_yen is None)
