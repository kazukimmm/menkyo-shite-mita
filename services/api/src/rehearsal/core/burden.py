"""片道の行き方と、家族の車・タクシーを使う片道の1週間の数。

家族が送れる曜日は、公共交通で行けるときも「家族の送迎」。
それ以外の曜日は、公共交通で行けない片道だけ「タクシー」。
"""

from __future__ import annotations

from collections.abc import Sequence

from rehearsal.domain.rehearsal import DayPlan, FamilyBurden, TravelBy


def travel_by(has_transit_plan: bool, family_day: bool) -> TravelBy:
    if family_day:
        return TravelBy.FAMILY
    return TravelBy.TRANSIT if has_transit_plan else TravelBy.TAXI


def family_burden(week: Sequence[DayPlan]) -> FamilyBurden:
    family = taxi = 0
    family_days = []
    for day in week:
        used_family = False
        for visit in day.visits:
            for by in (visit.outbound_by, visit.return_by):
                if by is TravelBy.FAMILY:
                    family += 1
                    used_family = True
                elif by is TravelBy.TAXI:
                    taxi += 1
        if used_family:
            family_days.append(day.date)
    return FamilyBurden(
        one_ways=family + taxi,
        family_one_ways=family,
        taxi_one_ways=taxi,
        family_days=family_days,
    )
