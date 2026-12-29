from __future__ import annotations

from rehearsal.core.candidates import select_candidates
from rehearsal.domain import PlaceCategory
from rehearsal.domain.rehearsal import GeoPoint
from rehearsal_testkit import place

HOME = GeoPoint(lat=10.0, lon=20.0)
# 緯度 0.001 度 ≒ 111m
PLACES = [
    place("h-far", lat=10.009),
    place("h-near", lat=10.001),
    place("h-mid-b", lat=10.003),
    place("h-mid-a", lat=10.003),
    place("s-1", PlaceCategory.SUPERMARKET, lat=10.0005),
    place("h-very-far", lat=10.2),
]


def ids(found: list) -> list[str]:  # type: ignore[type-arg]
    return [n.place.id for n in found]


def test_nearest_of_the_category_up_to_limit() -> None:
    found = select_candidates(PLACES, HOME, PlaceCategory.HOSPITAL, limit=3, max_distance_m=10_000)
    # 同じ距離なら id の順
    assert ids(found) == ["h-near", "h-mid-a", "h-mid-b"]
    assert found[0].distance_m < found[1].distance_m


def test_far_places_are_dropped() -> None:
    found = select_candidates(PLACES, HOME, PlaceCategory.HOSPITAL, limit=10, max_distance_m=500)
    assert ids(found) == ["h-near", "h-mid-a", "h-mid-b"]


def test_place_id_returns_only_that_place() -> None:
    found = select_candidates(
        PLACES,
        HOME,
        PlaceCategory.HOSPITAL,
        limit=3,
        max_distance_m=500,
        place_id="h-very-far",
    )
    assert ids(found) == ["h-very-far"]  # 距離の上限は問わない
    assert (
        select_candidates(
            PLACES, HOME, PlaceCategory.HOSPITAL, limit=3, max_distance_m=500, place_id="none"
        )
        == []
    )


def test_no_place_of_the_category() -> None:
    assert (
        select_candidates(PLACES, HOME, PlaceCategory.PHARMACY, limit=3, max_distance_m=1e6) == []
    )
