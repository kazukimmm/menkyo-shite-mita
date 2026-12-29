"""用事を、1週間の曜日に割り当てる。

- 家族が送れる曜日 → 緑 → 黄 → 赤 の順に埋める。同じ用事を同じ日に2回入れない。1日の上限を守る
- 曜日を決めた用事（fixed）は、状態や1日の上限によらず、その曜日すべてに先に入れる
- 日がいっぱいで入れられないときは、先に入れた用事を、同じ状態の別の日へ動かして空ける
  （別の日でもよい用事が、その日しか行けない用事をふさがないように）
- 同じ条件なら、その日の用事が少ない日 → 同じ用事の日から離れた日 → 早い日 の順
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from rehearsal.domain.rehearsal import Status

DAYS_IN_WEEK = 7
TIERS: tuple[Status, ...] = (Status.FAMILY, Status.GREEN, Status.YELLOW, Status.RED)


@dataclass(frozen=True)
class ErrandDays:
    errand_id: str
    times: int
    statuses: dict[date, Status]  # 用事ができる日だけ（休みの日は入れない）。送れる日は FAMILY
    fixed: frozenset[date] | None = None  # 行く日を決めているとき、その日すべて


@dataclass(frozen=True)
class Assignment:
    days: dict[str, list[date]]  # 用事ごとに割り当てた日（早い順）
    unassigned: dict[str, int]  # 入れられなかった回数


def _gap(day: date, taken: Sequence[date]) -> int:
    return min((abs((day - d).days) for d in taken), default=DAYS_IN_WEEK)


def assign_week(
    errands: Sequence[ErrandDays],
    week: Sequence[date],
    *,
    max_per_day: int,
) -> Assignment:
    load = {d: 0 for d in week}
    taken: dict[str, list[date]] = {e.errand_id: [] for e in errands}

    for e in errands:
        for d in sorted(e.fixed or ()):
            if d in e.statuses:
                taken[e.errand_id].append(d)
                load[d] += 1

    def make_room(day: date, seen: set[date]) -> bool:
        """いっぱいの日の用事を1つ、その用事にとって同じ状態の別の日へ動かす。"""
        for e in errands:
            mine = taken[e.errand_id]
            if e.fixed is not None or day not in mine:
                continue
            for other in week:
                if other in seen or other in mine or e.statuses.get(other) is not e.statuses[day]:
                    continue
                seen.add(other)
                if load[other] < max_per_day or make_room(other, seen):
                    mine.remove(day)
                    mine.append(other)
                    load[day] -= 1
                    load[other] += 1
                    return True
        return False

    for tier in TIERS:
        # 選べる日が少ない用事から（同じなら入力の順）
        order = sorted(
            range(len(errands)),
            key=lambda i: (sum(s is tier for s in errands[i].statuses.values()), i),
        )
        progress = True
        while progress:
            progress = False
            for i in order:  # 1回ずつ順番に入れる（偏らないように）
                e = errands[i]
                mine = taken[e.errand_id]
                if e.fixed is not None or len(mine) >= e.times:
                    continue
                choices = [
                    d
                    for d in week
                    if e.statuses.get(d) is tier and d not in mine and load[d] < max_per_day
                ]
                if not choices:
                    freed = next(
                        (
                            d
                            for d in week
                            if e.statuses.get(d) is tier and d not in mine and make_room(d, {d})
                        ),
                        None,
                    )
                    if freed is None:
                        continue
                    choices = [freed]
                best = min(
                    choices,
                    key=lambda d: (
                        load[d],
                        -_gap(d, mine),
                        d,
                    ),
                )
                mine.append(best)
                load[best] += 1
                progress = True

    return Assignment(
        days={k: sorted(v) for k, v in taken.items()},
        unassigned={e.errand_id: e.times - len(taken[e.errand_id]) for e in errands},
    )
