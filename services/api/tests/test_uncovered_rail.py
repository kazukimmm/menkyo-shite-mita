"""時刻表が無く計算に入っていない鉄道の駅が近いとき、結果にそう書く。"""

from __future__ import annotations

import pytest

from rehearsal.api.convert import region_summary
from rehearsal.core.uncovered_rail import near_uncovered_station
from rehearsal.domain import RailStation, UncoveredRail
from rehearsal.regions import load_region
from rehearsal.settings import Settings

RAIL = UncoveredRail(
    label="架空鉄道（SAMPLE）",
    near_station_m=1000,
    stations=[
        RailStation(name="遠い", lat=35.008, lon=135.0),
        RailStation(name="近い", lat=35.001, lon=135.0),
    ],
)


@pytest.mark.parametrize(
    ("lat", "expected"), [(35.0, "近い"), (35.006, "遠い"), (35.0165, "遠い"), (35.02, None)]
)
def test_nearest_station_within_the_limit(lat: float, expected: str | None) -> None:
    assert near_uncovered_station(lat, 135.0, RAIL) == expected


def test_no_uncovered_rail() -> None:
    assert near_uncovered_station(35.0, 135.0, None) is None


def test_region_file_lists_rail_that_has_no_timetable() -> None:
    """設定ファイルの検査：未収録の鉄道の駅は、地域の範囲の中にある。"""
    region = load_region(Settings(_env_file=None).config_dir / "regions", "kochi")
    rail = region.uncovered_rail
    assert rail is not None and rail.stations
    assert all(region.bbox.contains(s.lat, s.lon) for s in rail.stations)
    assert len({s.name for s in rail.stations}) == len(rail.stations)
    assert region_summary(region).uncovered_rail == rail.label
    # 時刻表を取り込めたら、設定で注記を消せる
    hidden = region.model_copy(
        update={"uncovered_rail": rail.model_copy(update={"show_notice": False})}
    )
    assert region_summary(hidden).uncovered_rail is None
    assert [f.id for f in region.gtfs_feeds if f.source == "none"]


def test_stations_of_the_handmade_timetable_are_not_listed() -> None:
    """手で作った時刻表にある駅の近くの家に「計算に入っていない駅」と出さない。"""
    region = load_region(Settings(_env_file=None).config_dir / "regions", "kochi")
    rail = region.uncovered_rail
    assert rail is not None and region.rail_fares is not None
    names = {s.name for s in rail.stations}
    assert names.isdisjoint(region.rail_fares.junctions)
    homes = {h.id: h for h in region.demo_homes}
    home = homes["kubokawa-station"]
    assert near_uncovered_station(home.lat, home.lon, rail) is None
