"""検算のプログラムが、間違いを見つけるか。時刻表はすべて架空 SAMPLE。"""

from __future__ import annotations

import collections
import importlib.util
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

from rehearsal.core.mesh import home_mesh_center

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "verify_results.py"
SPEC = importlib.util.spec_from_file_location("verify_results", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
V = importlib.util.module_from_spec(SPEC)
sys.modules["verify_results"] = V
SPEC.loader.exec_module(V)

TUESDAY, WEDNESDAY, SUNDAY = "2027-01-19", "2027-01-20", "2027-01-24"
HOME, SHOP = (33.0, 133.0), (33.05, 133.0)  # 約 5.5km はなれている
FILES = {
    "agency.txt": "agency_id,agency_name\nA,架空バス SAMPLE\n",
    "stops.txt": "stop_id,stop_name,stop_lat,stop_lon,zone_id\n"
    "S1,家の前,33.001,133.0,Z1\nS2,途中,33.025,133.0,Z2\nS3,店の前,33.049,133.0,Z3\n",
    "routes.txt": "route_id,agency_id,route_short_name,route_long_name\nR1,A,1,架空線\n",
    "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,"
    "start_date,end_date\nWK,1,1,1,1,1,0,0,20270101,20270331\n",
    "calendar_dates.txt": "service_id,date,exception_type\nWK,20270120,2\n",
    "trips.txt": "route_id,service_id,trip_id\nR1,WK,T1\nR1,WK,T2\n",
    "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
    "T1,9:00:00,9:00:00,S1,1\nT1,9:10:00,9:10:00,S2,2\nT1,9:20:00,9:20:00,S3,3\n"
    "T2,11:00:00,11:00:00,S1,1\nT2,11:10:00,11:10:00,S2,2\nT2,11:20:00,11:20:00,S3,3\n",
    "fare_attributes.txt": "fare_id,price,currency_type\nF1,150,JPY\nF2,300,JPY\n",
    "fare_rules.txt": "fare_id,route_id,origin_id,destination_id\nF1,R1,Z1,Z2\nF2,R1,Z1,Z3\n",
}


@pytest.fixture
def timetable(tmp_path: Path) -> Any:
    with zipfile.ZipFile(tmp_path / "bus_SAMPLE.zip", "w") as z:
        for name, text in FILES.items():
            z.writestr(name, text)
    return V.Timetable(tmp_path, {"bus_SAMPLE"})


@pytest.fixture
def verifier(timetable: Any) -> Any:
    v = V.Verifier.__new__(V.Verifier)
    v.tt = timetable
    v.rail = {}
    v.conf = {
        "taxi_fare": {
            "initial_distance_m": 1000,
            "initial_fare_yen": 600,
            "step_distance_m": 300,
            "step_fare_yen": 100,
        }
    }
    v.rules_conf = {
        "walk_speed_mps": 1.0,
        "uphill_seconds_per_meter": 10,
        "taxi_speed_kmh": 25,
    }
    v.count, v.bad, v.where = collections.Counter(), [], "架空の家"
    return v


def leg(**change: Any) -> dict[str, Any]:
    return {
        "mode": "BUS",
        "from_name": "家の前",
        "to_name": "店の前",
        "start_time": f"{TUESDAY}T09:00:00+09:00",
        "end_time": f"{TUESDAY}T09:20:00+09:00",
        "distance_m": 5300.0,
        "route_name": "1 架空線",
        "fare_yen": 300,
        "elevation": None,
        **change,
    }


def test_a_real_bus_with_the_right_fare_passes(verifier: Any) -> None:
    assert "T1" in verifier.leg(leg(), TUESDAY)
    assert verifier.bad == []


@pytest.mark.parametrize(
    ("change", "kind"),
    [
        ({"start_time": f"{TUESDAY}T09:01:00+09:00"}, "A"),  # 1分ちがう
        ({"end_time": f"{TUESDAY}T09:10:00+09:00"}, "A"),  # 着く時刻が別の停留所のもの
        ({"to_name": "途中"}, "A"),
        ({"fare_yen": 310}, "B"),
        ({"fare_yen": None}, "B"),
        ({"mode": "TAXI", "distance_m": 1301.0, "fare_yen": 700}, "B"),  # 正しくは 800 円
        # 上り 10m なら 100 + 100 秒。坂を2回数えた・1回も数えていない
        ({"mode": "WALK", "distance_m": 100.0, "elevation": [[0, 0], [100, 10]]}, "D"),
    ],
)
def test_a_wrong_leg_is_found(verifier: Any, change: dict[str, Any], kind: str) -> None:
    verifier.leg(leg(**change), TUESDAY)
    assert [b[:3] for b in verifier.bad] == [f"[{kind}]"]


def test_taxi_fare_at_the_boundaries(verifier: Any) -> None:
    for distance, yen in ((1000, 600), (1001, 700), (1300, 700), (1301, 800)):
        verifier.leg(leg(mode="TAXI", distance_m=float(distance), fare_yen=yen), TUESDAY)
    assert verifier.bad == []


def test_service_days_and_exceptions(timetable: Any) -> None:
    trip = timetable.trips[0]
    assert timetable.runs(trip, TUESDAY)
    assert not timetable.runs(trip, WEDNESDAY)  # この日だけ運休
    assert not timetable.runs(trip, SUNDAY)


def test_search_finds_the_first_bus_within_the_walking_limit(timetable: Any) -> None:
    search = V.Search(timetable, TUESDAY, 1.0, V.Roads(None, None, 10, 20))
    found = search.find(HOME, SHOP, V.secs("8:00"), 500, V.secs("18:00"))
    assert found is not None
    assert found[2] == ["1 架空線 家の前 9:00→店の前 9:20"]
    assert V.hhmm(found[0]) == "9:21"  # 着いてから約 111m 歩く
    later = search.find(HOME, SHOP, V.secs("9:00"), 500, V.secs("18:00"))
    assert later is not None and V.hhmm(later[0]) == "11:21"  # 9:00 の便には歩いて間に合わない
    assert search.find(HOME, SHOP, V.secs("8:00"), 150, V.secs("18:00")) is None  # 歩ける距離
    assert search.find(HOME, SHOP, V.secs("8:00"), 500, V.secs("9:15")) is None  # 間に合わない
    assert search.find(SHOP, HOME, V.secs("8:00"), 500, V.secs("18:00")) is None  # 逆向きは無い


def test_search_uses_the_real_road_once_it_is_known(timetable: Any) -> None:
    roads = V.Roads(None, None, 10, 20)
    search = V.Search(timetable, TUESDAY, 1.0, roads)
    roads.known[roads.key(HOME, (33.001, 133.0))] = (450.0, 450.0, True)  # 直線は 111m
    assert search.find(HOME, SHOP, V.secs("8:00"), 500, V.secs("18:00")) is None
    assert search.find(HOME, SHOP, V.secs("8:00"), 600, V.secs("18:00")) is not None
    search.avoid_steep = True  # 急坂のある道は使わない
    assert search.find(HOME, SHOP, V.secs("8:00"), 600, V.secs("18:00")) is None


def test_steep_needs_both_grade_and_length() -> None:
    roads = V.Roads(None, None, 10, 20)
    assert roads.steep([(0, 0), (10, 1), (20, 2)])
    assert not roads.steep([(0, 0), (10, 1), (20, 1.5)])
    assert not roads.steep([(0, 0), (20, 1.9)])


def test_home_is_moved_to_the_center_of_the_grid_like_the_app() -> None:
    """アプリは家の場所を升目の中心に丸めて計算する。検算も同じ場所から始める。"""
    for lat, lon in ((33.5668, 133.5437), (33.2111, 133.1371), HOME):
        assert V.grid_center(lat, lon) == pytest.approx(home_mesh_center(lat, lon), abs=1e-7)
        assert V.meters((lat, lon), V.grid_center(lat, lon)) < 20


def test_more_homes_are_near_stops_and_always_the_same(timetable: Any) -> None:
    area = {
        "code": "00000",
        "name": "架空町",
        "bbox": {"south": 32.9, "north": 33.04, "west": 132.9, "east": 133.1},
    }
    homes = V.more_homes(timetable.stops, [area], 5)
    assert homes == V.more_homes(timetable.stops, [area], 5)
    assert len(homes) == 2, "四角の外の停留所（店の前）は使わない"
    stops = [(lat, lon) for _, lat, lon, _ in timetable.stops.values()]
    for home in homes:
        near = min(V.meters((home["lat"], home["lon"]), s) for s in stops)
        assert 95 <= near <= 405


def test_a_point_belongs_to_the_town_around_it() -> None:
    hole = [[133.4, 33.4], [133.6, 33.4], [133.6, 33.6], [133.4, 33.6], [133.4, 33.4]]
    square = [[133.0, 33.0], [134.0, 33.0], [134.0, 34.0], [133.0, 34.0], [133.0, 33.0]]
    town = {"type": "Polygon", "coordinates": [square, hole]}
    assert V.inside((33.2, 133.2), town)
    assert not V.inside((33.5, 133.5), town), "穴の中（別の市町村）"
    assert not V.inside((33.2, 134.5), town)
    assert V.inside((33.2, 133.2), {"type": "MultiPolygon", "coordinates": [[square, hole]]})
