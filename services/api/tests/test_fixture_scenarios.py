"""DATA_MODE=fixture：サンプル住所3つそれぞれで、市町村コード・近くの行き先・支援ルールが取れる。"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from rehearsal.adapters.factory import Adapters, build_adapters
from rehearsal.adapters.geocoder import FixtureGeocoder
from rehearsal.core.support import summarize_support_rules
from rehearsal.domain import PlaceCategory, SupportType
from rehearsal.settings import Settings

MakeSettings = Callable[..., Settings]

# 架空町の中なら、どの家からも全種類の行き先が見つかる半径
RADIUS_M = 3000
SAMPLE_HOMES = ["架空町本町1-2", "坂の上の家", "奥集落7"]


@pytest.fixture
def adapters(make_settings: MakeSettings) -> Adapters:
    return build_adapters(make_settings())


def test_fixture_mode_uses_sample_region(adapters: Adapters) -> None:
    assert adapters.region.is_sample
    for status in adapters.datasets():
        assert status.is_sample, f"{status.name} がサンプルになっていない"
        assert status.count, f"{status.name} が読めていない：{status.note}"


@pytest.mark.parametrize("query", SAMPLE_HOMES)
def test_each_sample_home_gets_municipality_places_and_support(
    adapters: Adapters, query: str
) -> None:
    candidates = adapters.geocoder.search(query)
    assert len(candidates) == 1
    home = candidates[0]
    assert home.is_sample

    # 市町村コード
    code = adapters.municipalities.resolve(home.lat, home.lon)
    town = adapters.municipalities.get(code or "")
    assert town is not None and town.is_sample
    assert code == town.code

    # 近くの行き先（種類ごと、近い順）
    nearby = adapters.places.find_nearby(home.lat, home.lon, radius_m=RADIUS_M)
    expected_counts = {
        PlaceCategory.HOSPITAL: 2,
        PlaceCategory.CLINIC: 1,
        PlaceCategory.SUPERMARKET: 2,
        PlaceCategory.CITY_OFFICE: 1,
        PlaceCategory.PHARMACY: 1,
        PlaceCategory.COMMUNITY_CENTER: 1,
        PlaceCategory.SENIOR_CENTER: 1,
        PlaceCategory.OTHER: 0,
    }
    assert {c: len(items) for c, items in nearby.items()} == expected_counts
    for items in nearby.values():
        distances = [n.distance_m for n in items]
        assert distances == sorted(distances)
        assert all(n.place.is_sample for n in items)

    # 支援ルール（町の2つ + 県全域の1つ）
    rules = adapters.support_rules.find_by_municipality(code or "")
    assert {r.type for r in rules} == {
        SupportType.HALF_FARE,
        SupportType.ANNUAL_VOUCHER,
        SupportType.PERCENT_OFF,
    }
    assert {r.municipality_code for r in rules} == {code, adapters.region.prefecture_wide_code}
    assert all(r.is_sample and r.source_url == "SAMPLE" for r in rules)
    summary = summarize_support_rules(rules, table_is_empty=adapters.support_rules.is_empty())
    assert summary.assumptions == []
    assert len(summary.cost_rules) == 3


def test_station_home_is_closest_to_town_center(adapters: Adapters) -> None:
    """駅前の家は、坂の上・奥集落の家より役場に近い（サンプルの配置の確認）。"""

    def office_distance(query: str) -> float:
        home = adapters.geocoder.search(query)[0]
        nearby = adapters.places.find_nearby(
            home.lat, home.lon, radius_m=RADIUS_M, categories=[PlaceCategory.CITY_OFFICE]
        )
        return nearby[PlaceCategory.CITY_OFFICE][0].distance_m

    station, hill, hamlet = (office_distance(q) for q in SAMPLE_HOMES)
    assert station < hill < hamlet


def test_outside_town_has_no_municipality(adapters: Adapters) -> None:
    bbox = adapters.region.bbox
    assert adapters.municipalities.resolve(bbox.south - 0.01, bbox.west - 0.01) is None


def test_meshes_cover_the_town(adapters: Adapters) -> None:
    town_code = adapters.municipalities.resolve(*_first_home(adapters))
    cells = adapters.meshes.find_by_municipality(town_code or "")
    assert 15 <= len(cells) <= 25
    assert all(c.is_sample and c.pop_75plus is not None for c in cells)


def test_fixture_geocoder_unknown_address_returns_nothing(adapters: Adapters) -> None:
    assert isinstance(adapters.geocoder, FixtureGeocoder)
    assert adapters.geocoder.search("どこにもない住所") == []
    assert adapters.geocoder.search("   ") == []


def _first_home(adapters: Adapters) -> tuple[float, float]:
    home = adapters.geocoder.search(SAMPLE_HOMES[0])[0]
    return home.lat, home.lon
