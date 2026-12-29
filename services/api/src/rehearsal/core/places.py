"""近くの行き先を種類ごとに選ぶ（純粋な関数）。"""

from __future__ import annotations

from collections.abc import Iterable

from rehearsal.core.geo import haversine_m
from rehearsal.domain.place import NearbyPlace, Place, PlaceCategory


def nearby_by_category(
    places: Iterable[Place],
    lat: float,
    lon: float,
    *,
    radius_m: float,
    categories: Iterable[PlaceCategory] | None = None,
    limit_per_category: int | None = None,
) -> dict[PlaceCategory, list[NearbyPlace]]:
    """半径 radius_m 以内の行き先を、種類ごとに近い順で返す。該当なしの種類は空のリスト。"""
    wanted = list(categories) if categories is not None else list(PlaceCategory)
    result: dict[PlaceCategory, list[NearbyPlace]] = {c: [] for c in wanted}
    for place in places:
        if place.category not in result:
            continue
        distance = haversine_m(lat, lon, place.lat, place.lon)
        if distance <= radius_m:
            result[place.category].append(NearbyPlace(place=place, distance_m=distance))
    for category, items in result.items():
        items.sort(key=lambda n: (n.distance_m, n.place.id))
        if limit_per_category is not None:
            result[category] = items[:limit_per_category]
    return result
