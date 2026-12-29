"""用事の種類ごとに、自宅から近い行き先を絞る（直線距離）。"""

from __future__ import annotations

from collections.abc import Iterable

from rehearsal.core.geo import haversine_m
from rehearsal.domain import NearbyPlace, Place, PlaceCategory
from rehearsal.domain.rehearsal import GeoPoint


def select_candidates(
    places: Iterable[Place],
    home: GeoPoint,
    category: PlaceCategory,
    *,
    limit: int,
    max_distance_m: float,
    place_id: str | None = None,
) -> list[NearbyPlace]:
    """近い順に最大 limit 件。place_id があればその行き先だけ（種類・距離は問わない）。

    同じ距離なら id の順（結果を毎回同じにする）。
    """

    def nearby(place: Place) -> NearbyPlace:
        return NearbyPlace(
            place=place, distance_m=haversine_m(home.lat, home.lon, place.lat, place.lon)
        )

    if place_id is not None:
        return [nearby(p) for p in places if p.id == place_id][:1]
    found = [
        n
        for n in (nearby(p) for p in places if p.category == category)
        if n.distance_m <= max_distance_m
    ]
    found.sort(key=lambda n: (n.distance_m, n.place.id))
    return found[:limit]
