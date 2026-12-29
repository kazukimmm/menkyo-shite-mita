"""家の近くに、時刻表が無く計算に入っていない鉄道の駅があるかを調べる。"""

from __future__ import annotations

from rehearsal.core.geo import haversine_m
from rehearsal.domain.region import UncoveredRail


def near_uncovered_station(lat: float, lon: float, rail: UncoveredRail | None) -> str | None:
    """近い（near_station_m 以内の）駅のうち、いちばん近い駅の名前。無ければ None。"""
    if rail is None:
        return None
    distances = [(haversine_m(lat, lon, s.lat, s.lon), s.name) for s in rail.stations]
    near = [d for d in distances if d[0] <= rail.near_station_m]
    return min(near)[1] if near else None
