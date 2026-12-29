"""架空町（SAMPLE）のサンプルデータの確認。

- data/fixtures が設計図（spec.py）から作り直したものと同じか（手で直していないか）
- GTFS の中身（本数・土日ダイヤ・運賃・参照のつながり）
- 地理（家・行き先・停留所が町の中、メッシュが町を覆う、坂の上が高い）
"""

from __future__ import annotations

import csv
import io
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

import numpy as np
import pytest
import rasterio
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from rehearsal.core.mesh import quarter_mesh_bounds
from rehearsal.settings import find_repo_root
from rehearsal_pipeline.fixtures import spec
from rehearsal_pipeline.fixtures.build import DEM_FILE, build_text_files, mesh_codes
from rehearsal_pipeline.fixtures.dem import elevation_grid
from rehearsal_pipeline.gtfs import summarize_report, zip_gtfs

FIXTURES = find_repo_root() / "data" / "fixtures"
TOWN = Polygon(spec.TOWN_BOUNDARY)


def _gtfs(name: str) -> list[dict[str, str]]:
    text = (FIXTURES / "gtfs" / name).read_text(encoding="utf-8")
    return list(csv.DictReader(io.StringIO(text)))


@pytest.mark.parametrize("name", sorted(build_text_files()))
def test_fixture_files_are_up_to_date(name: str) -> None:
    expected = build_text_files()[name]
    actual = (FIXTURES / name).read_text(encoding="utf-8").replace("\r\n", "\n")
    assert actual == expected, f"{name} が設計図と違います。make fixtures で作り直してください"


def test_dem_is_up_to_date() -> None:
    expected, _ = elevation_grid()
    with rasterio.open(FIXTURES / DEM_FILE) as src:
        assert src.crs.to_epsg() == 4326
        np.testing.assert_array_equal(src.read(1), expected)
        assert "架空 SAMPLE" in src.tags()["note"]


def test_every_text_fixture_is_marked_sample() -> None:
    for name, text in build_text_files().items():
        if name.startswith("gtfs/"):
            continue  # GTFS は表の形が決まっているので名前と feed_info で示す
        assert "架空" in text and "SAMPLE" in text, name
    assert "SAMPLE" in _gtfs("agency.txt")[0]["agency_name"]
    assert "架空" in _gtfs("feed_info.txt")[0]["feed_publisher_name"]


def test_gtfs_trip_counts_and_weekend_service() -> None:
    trips = _gtfs("trips.txt")
    count = Counter((t["route_id"], t["service_id"], t["direction_id"]) for t in trips)
    # 1番：1日8本（各方向）、土日は4本
    assert count[("R1", "WEEKDAY", "0")] == count[("R1", "WEEKDAY", "1")] == 8
    assert count[("R1", "WEEKEND", "0")] == count[("R1", "WEEKEND", "1")] == 4
    # 2番：1日3本、土日は集落へ1本だけ
    assert count[("R2", "WEEKDAY", "0")] + count[("R2", "WEEKDAY", "1")] == 3
    assert count[("R2", "WEEKEND", "0")] == 0 and count[("R2", "WEEKEND", "1")] == 1
    calendar = {c["service_id"]: c for c in _gtfs("calendar.txt")}
    assert calendar["WEEKDAY"]["monday"] == "1" and calendar["WEEKDAY"]["saturday"] == "0"
    assert calendar["WEEKEND"]["sunday"] == "1" and calendar["WEEKEND"]["friday"] == "0"


def test_gtfs_references_and_times() -> None:
    stops = {s["stop_id"] for s in _gtfs("stops.txt")}
    trips = {t["trip_id"] for t in _gtfs("trips.txt")}
    by_trip: dict[str, list[dict[str, str]]] = {}
    for st in _gtfs("stop_times.txt"):
        assert st["stop_id"] in stops and st["trip_id"] in trips
        by_trip.setdefault(st["trip_id"], []).append(st)
    assert set(by_trip) == trips
    for rows in by_trip.values():
        times = [r["departure_time"] for r in sorted(rows, key=lambda r: int(r["stop_sequence"]))]
        assert times == sorted(times) and len(times) >= 2
    fares = {f["fare_id"]: f for f in _gtfs("fare_attributes.txt")}
    rules = {r["route_id"]: r["fare_id"] for r in _gtfs("fare_rules.txt")}
    assert set(rules) == {r["route_id"] for r in _gtfs("routes.txt")}
    assert all(fares[f]["currency_type"] == "JPY" for f in rules.values())


def test_places_homes_and_stops_are_in_town() -> None:
    points = [(p.lon, p.lat) for p in spec.PLACES]
    points += [(h.lon, h.lat) for h in spec.HOMES]
    points += [(s.lon, s.lat) for s in spec.STOPS]
    assert all(TOWN.contains(Point(p)) for p in points)
    counts = Counter(p.category for p in spec.PLACES)
    assert counts == {
        "hospital": 2,
        "clinic": 1,
        "supermarket": 2,
        "city_office": 1,
        "pharmacy": 1,
        "community_center": 1,
        "senior_center": 1,
    }


def test_meshes_cover_town() -> None:
    codes = [c for row in mesh_codes() for c in row]
    assert len(codes) == len(set(codes)) == 20
    cells = unary_union([box(w, s, e, n) for s, w, n, e in (quarter_mesh_bounds(c) for c in codes)])
    assert cells.contains(TOWN)


def test_hill_home_is_on_a_slope() -> None:
    with rasterio.open(FIXTURES / DEM_FILE) as src:

        def height(lat: float, lon: float) -> float:
            row, col = src.index(lon, lat)
            return float(src.read(1)[row, col])

        homes = {h.id: h for h in spec.HOMES}
        base = next(s for s in spec.STOPS if s.name == "坂下")
        hill = homes["home-hill"]
        assert height(hill.lat, hill.lon) - height(base.lat, base.lon) > 60
        station = homes["home-station"]
        assert abs(height(station.lat, station.lon) - height(base.lat, base.lon)) < 10


def test_osm_has_walk_car_and_slope_ways() -> None:
    root = ET.parse(FIXTURES / "osm" / "sample.osm").getroot()
    node_ids = {n.get("id") for n in root.iter("node")}
    ways = []
    for way in root.iter("way"):
        tags = {t.get("k"): t.get("v") for t in way.iter("tag")}
        assert all(nd.get("ref") in node_ids for nd in way.iter("nd"))
        ways.append(tags)
    highways = {t["highway"] for t in ways}
    assert "footway" in highways  # 歩く人だけの道
    assert highways & {"tertiary", "residential", "unclassified"}  # 車の道
    assert any("incline" in t for t in ways)  # 坂
    assert all(t["source"] == "SAMPLE" for t in ways)


def test_gtfs_zip_is_deterministic(tmp_path: Path) -> None:
    a = zip_gtfs(FIXTURES / "gtfs", tmp_path / "a.zip")
    b = zip_gtfs(FIXTURES / "gtfs", tmp_path / "b.zip")
    assert a.read_bytes() == b.read_bytes()
    with zipfile.ZipFile(a) as zf:
        names = set(zf.namelist())
    assert {"agency.txt", "stops.txt", "fare_attributes.txt", "fare_rules.txt"} <= names
    assert all(n.endswith(".txt") for n in names)


def test_summarize_report(tmp_path: Path) -> None:
    report = tmp_path / "report.json"
    report.write_text(
        '{"notices": ['
        '{"code": "a", "severity": "ERROR", "totalNotices": 2},'
        '{"code": "b", "severity": "WARNING", "totalNotices": 3},'
        '{"code": "c", "severity": "INFO", "totalNotices": 1}]}',
        encoding="utf-8",
    )
    summary = summarize_report(report)
    assert (summary.errors, summary.warnings, summary.infos) == (2, 3, 1)
    assert summary.error_codes == {"a": 2}
