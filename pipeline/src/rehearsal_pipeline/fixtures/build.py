"""架空町（SAMPLE）のサンプルデータを data/fixtures に書き出す。

    uv run rehearsal-pipeline build-fixtures            # data/fixtures を作り直す
    uv run rehearsal-pipeline build-fixtures --out DIR  # 別の場所に書く（テストで比べる）

同じ設計図（spec.py）から毎回同じ中身ができる。手で直さず、spec.py を直して作り直す。
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import quoteattr

from shapely.geometry import Polygon, box, mapping

from rehearsal.adapters.geocoder import ADDRESS_COLUMNS
from rehearsal.adapters.support_rules import SUPPORT_RULE_COLUMNS
from rehearsal.core.mesh import quarter_mesh_bounds, quarter_mesh_center, quarter_mesh_code
from rehearsal.data_files import MESH_COLUMNS, PLACE_COLUMNS
from rehearsal_pipeline.fixtures import spec
from rehearsal_pipeline.fixtures.dem import write_dem

SAMPLE_HEADER = "# 架空 SAMPLE：架空町のサンプルデータ。実在の場所・人・事業者ではない。"
SAMPLE_SOURCE = "SAMPLE"
AS_OF = "2026-12-01"


def _csv_text(columns: list[str], rows: list[dict[str, object]], *, header: bool = True) -> str:
    buffer = io.StringIO()
    if header:
        buffer.write(SAMPLE_HEADER + "\n")
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row.get(c, "") for c in columns})
    return buffer.getvalue()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


# --- 行政区域・行き先・住所・支援・メッシュ ---


def municipalities_geojson() -> str:
    data = {
        "type": "FeatureCollection",
        "name": "架空町の行政区域（SAMPLE）",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "code": spec.MUNICIPALITY_CODE,
                    "name": spec.MUNICIPALITY_NAME,
                    "is_sample": True,
                    "note": "架空 SAMPLE",
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[list(p) for p in spec.TOWN_BOUNDARY]],
                },
            }
        ],
    }
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def places_csv() -> str:
    rows: list[dict[str, object]] = [
        {
            "id": p.id,
            "category": p.category,
            "name": p.name,
            "lat": p.lat,
            "lon": p.lon,
            "municipality_code": spec.MUNICIPALITY_CODE,
            "default_stay_minutes": p.stay_minutes,
            "open_windows": p.open_windows,
            "source": SAMPLE_SOURCE,
            "is_sample": "true",
        }
        for p in spec.PLACES
    ]
    return _csv_text(PLACE_COLUMNS, rows)


def addresses_csv() -> str:
    rows: list[dict[str, object]] = [
        {
            "id": h.id,
            "label": h.label,
            "aliases": "|".join(h.aliases),
            "lat": h.lat,
            "lon": h.lon,
            "scenario": h.scenario,
            "expected": h.expected,
            "note": h.note,
            "is_sample": "true",
        }
        for h in spec.HOMES
    ]
    return _csv_text(ADDRESS_COLUMNS, rows)


def support_rules_csv() -> str:
    rows: list[dict[str, object]] = [
        {
            "municipality_code": s.municipality_code,
            "support_id": s.support_id,
            "provider": s.provider,
            "modes": s.modes,
            "agency_ids": s.agency_ids,
            # 架空の支援は、どれも架空町の中で使える
            "applies_in_municipalities": spec.MUNICIPALITY_CODE,
            "type": s.type,
            "area_label": s.area_label,
            "service_names": s.service_names,
            "value_unit": s.value_unit,
            "value_min": s.value_min,
            "value_max": s.value_max,
            "needs_review": "false",
            "review_note": "",
            "min_age": s.min_age,
            "residence_required": s.residence_required,
            "needs_driving_history_certificate": s.needs_driving_history_certificate,
            "other_conditions": s.other_conditions,
            "how_to_apply": s.how_to_apply,
            "source_url": SAMPLE_SOURCE,
            "as_of": AS_OF,
            "is_sample": "true",
        }
        for s in spec.SUPPORT_RULES
    ]
    return _csv_text(SUPPORT_RULE_COLUMNS, rows)


def mesh_codes() -> list[list[str]]:
    """行（南→北）× 列（西→東）のメッシュコード。"""
    step_lat, step_lon = 1 / 480, 1 / 320
    return [
        [
            quarter_mesh_code(
                spec.MESH_SOUTH + (r + 0.5) * step_lat, spec.MESH_WEST + (c + 0.5) * step_lon
            )
            for c in range(spec.MESH_COLS)
        ]
        for r in range(spec.MESH_ROWS)
    ]


def meshes_csv() -> str:
    rows: list[dict[str, object]] = []
    for r, codes in enumerate(mesh_codes()):
        for c, code in enumerate(codes):
            lat, lon = quarter_mesh_center(code)
            rows.append(
                {
                    "mesh_code": code,
                    "lat": round(lat, 7),
                    "lon": round(lon, 7),
                    "municipality_code": spec.MUNICIPALITY_CODE,
                    "pop_75plus": spec.MESH_POP_75PLUS[r][c],
                    "is_sample": "true",
                }
            )
    return _csv_text(MESH_COLUMNS, rows)


def mesh_map_geojson() -> str:
    """自治体向け地図の見本：メッシュの四角と、色（GREEN/YELLOW/RED）と75歳以上の人数。"""
    features = []
    for r, codes in enumerate(mesh_codes()):
        for c, code in enumerate(codes):
            south, west, north, east = quarter_mesh_bounds(code)
            ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
            features.append(
                {
                    "type": "Feature",
                    "properties": {
                        "mesh_code": code,
                        "municipality_code": spec.MUNICIPALITY_CODE,
                        "municipality_name": spec.MUNICIPALITY_NAME,
                        "status": spec.MESH_STATUS[r][c],
                        "pop_75plus": spec.MESH_POP_75PLUS[r][c],
                        "is_sample": True,
                    },
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[round(x, 7), round(y, 7)] for x, y in ring]],
                    },
                }
            )
    data = {
        "type": "FeatureCollection",
        "name": "架空町のメッシュ地図（SAMPLE）",
        "note": "架空 SAMPLE：色は見本として決めたもので、計算した結果ではない",
        "features": features,
    }
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


# --- 本物と同じ形式の小さなデータ（real_format。中身は架空町） ---
# DATA_MODE=real の流れをネットなしで確かめるためのもの。本物の形なので is_sample=false だが、
# 名前とファイル名に「架空」「SAMPLE」と書く。アプリは読まない（テストだけが使う）

XKT013_YEARS = range(2025, 2071, 5)
# 秘匿（人数を隣に合算）の見本にするメッシュ：最初の行の (隠す列, 足される列)
HIDDEN_COL, MERGED_COL = 0, 1


def n03_geojson() -> str:
    """国土数値情報 行政区域（N03）の形。本物のように、1つの町が複数の面に分かれている。"""
    town = Polygon(spec.TOWN_BOUNDARY)
    west, south, east, north = town.bounds
    middle = (west + east) / 2
    halves = [
        town.intersection(box(*b))
        for b in ((west, south, middle, north), (middle, south, east, north))
    ]
    named = {"N03_004": spec.MUNICIPALITY_NAME, "N03_007": spec.MUNICIPALITY_CODE}
    # コードの無い面（所属未定地）も本物にあるので入れる。町の東の外
    unowned = box(east + 0.01, south, east + 0.011, south + 0.001)
    parts = [(h, named) for h in halves] + [(unowned, {"N03_004": "所属未定地", "N03_007": None})]
    data = {
        "type": "FeatureCollection",
        "name": "架空 SAMPLE：N03 の形をした架空町の行政区域",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "N03_001": "架空県（SAMPLE）",
                    "N03_002": None,
                    "N03_003": None,
                    "N03_005": None,
                    **names,
                },
                "geometry": {
                    "type": "MultiPolygon",
                    "coordinates": [mapping(part)["coordinates"]],
                },
            }
            for part, names in parts
        ],
    }
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


def real_places_csv() -> str:
    """extract-places が書く places.csv の形（本物なので is_sample=false）。"""
    return places_csv().replace(",SAMPLE,true\n", ",架空 SAMPLE,false\n")


def xkt013_geojson() -> str:
    """不動産情報ライブラリ API（将来推計人口 250m メッシュ XKT013）の応答の形。"""
    features = []
    for r, codes in enumerate(mesh_codes()):
        for c, code in enumerate(codes):
            people = float(spec.MESH_POP_75PLUS[r][c])
            mark, target = "", None
            if r == 0 and c == HIDDEN_COL:
                people, mark, target = 0.0, "*", int(codes[MERGED_COL])
            elif r == 0 and c == MERGED_COL:
                people, mark = people + spec.MESH_POP_75PLUS[r][HIDDEN_COL], "@"
            properties: dict[str, object] = {"MESH_ID": code, "SHICODE": spec.MUNICIPALITY_CODE}
            for year in XKT013_YEARS:
                properties[f"PTD_{year}"] = people
                properties[f"HITOKU{year}"] = mark
                properties[f"GASSAN{year}"] = target
            south, west, north, east = quarter_mesh_bounds(code)
            features.append(
                {
                    "type": "Feature",
                    "properties": properties,
                    "geometry": mapping(
                        box(round(west, 7), round(south, 7), round(east, 7), round(north, 7))
                    ),
                }
            )
    data = {
        "type": "FeatureCollection",
        "name": "架空 SAMPLE：XKT013 の形をした架空町の将来推計人口",
        "features": features,
    }
    return json.dumps(data, ensure_ascii=False) + "\n"


# --- GTFS ---


def _add_minutes(hhmm: str, minutes: int) -> str:
    t = datetime.strptime(hhmm, "%H:%M") + timedelta(minutes=minutes)
    return t.strftime("%H:%M:00")


def gtfs_files() -> dict[str, str]:
    stops = {s.id: s for s in spec.STOPS}
    files: dict[str, str] = {}

    def table(name: str, columns: list[str], rows: list[dict[str, object]]) -> None:
        files[name] = _csv_text(columns, rows, header=False)

    table(
        "agency.txt",
        ["agency_id", "agency_name", "agency_url", "agency_timezone", "agency_lang"],
        [
            {
                "agency_id": spec.AGENCY_ID,
                "agency_name": spec.AGENCY_NAME,
                "agency_url": "https://example.com/sample-bus",
                "agency_timezone": "Asia/Tokyo",
                "agency_lang": "ja",
            }
        ],
    )
    table(
        "feed_info.txt",
        [
            "feed_publisher_name",
            "feed_publisher_url",
            "feed_lang",
            "feed_start_date",
            "feed_end_date",
            "feed_version",
            "feed_contact_url",
        ],
        [
            {
                "feed_publisher_name": "免許返納リハーサル（架空 SAMPLE）",
                "feed_publisher_url": "https://example.com/",
                "feed_lang": "ja",
                "feed_start_date": spec.FEED_START,
                "feed_end_date": spec.FEED_END,
                "feed_version": "sample-2026.1",
                "feed_contact_url": "https://example.com/contact",
            }
        ],
    )
    table(
        "stops.txt",
        ["stop_id", "stop_name", "stop_lat", "stop_lon", "location_type"],
        [
            {
                "stop_id": s.id,
                "stop_name": s.name,
                "stop_lat": s.lat,
                "stop_lon": s.lon,
                "location_type": 0,
            }
            for s in spec.STOPS
        ],
    )
    table(
        "routes.txt",
        [
            "route_id",
            "agency_id",
            "route_short_name",
            "route_long_name",
            "route_type",
            "route_color",
            "route_text_color",
        ],
        [
            {
                "route_id": r.id,
                "agency_id": spec.AGENCY_ID,
                "route_short_name": r.short_name,
                "route_long_name": r.long_name,
                "route_type": 3,
                "route_color": r.color,
                "route_text_color": "FFFFFF",
            }
            for r in spec.ROUTES
        ],
    )
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    table(
        "calendar.txt",
        ["service_id", *days, "start_date", "end_date"],
        [
            {
                "service_id": service_id,
                **{d: int(d in active) for d in days},
                "start_date": spec.FEED_START,
                "end_date": spec.FEED_END,
            }
            for service_id, active in [
                (spec.SERVICE_WEEKDAY, days[:5]),
                (spec.SERVICE_WEEKEND, days[5:]),
            ]
        ],
    )

    trips: list[dict[str, object]] = []
    stop_times: list[dict[str, object]] = []
    for route in spec.ROUTES:
        for service_id, (dir0, dir1) in route.departures.items():
            for direction, departures in ((0, dir0), (1, dir1)):
                order = route.stops if direction == 0 else list(reversed(route.stops))
                gaps = route.minutes_between if direction == 0 else route.minutes_between[::-1]
                for number, start in enumerate(departures, start=1):
                    trip_id = f"{route.id}-{service_id}-{direction}-{number:02d}"
                    trips.append(
                        {
                            "route_id": route.id,
                            "service_id": service_id,
                            "trip_id": trip_id,
                            "trip_headsign": route.headsigns[direction],
                            "direction_id": direction,
                            "shape_id": f"{route.id}-{direction}",
                        }
                    )
                    elapsed = 0
                    for seq, stop_id in enumerate(order, start=1):
                        if seq > 1:
                            elapsed += gaps[seq - 2]
                        time = _add_minutes(start, elapsed)
                        assert stop_id in stops
                        stop_times.append(
                            {
                                "trip_id": trip_id,
                                "arrival_time": time,
                                "departure_time": time,
                                "stop_id": stop_id,
                                "stop_sequence": seq,
                                "timepoint": 1,
                            }
                        )
    table(
        "trips.txt",
        ["route_id", "service_id", "trip_id", "trip_headsign", "direction_id", "shape_id"],
        trips,
    )
    # 走る線：停留所を順に結ぶ（架空なので道の形はなぞらない）
    shapes: list[dict[str, object]] = []
    for route in spec.ROUTES:
        for direction in (0, 1):
            order = route.stops if direction == 0 else list(reversed(route.stops))
            shapes.extend(
                {
                    "shape_id": f"{route.id}-{direction}",
                    "shape_pt_lat": stops[stop_id].lat,
                    "shape_pt_lon": stops[stop_id].lon,
                    "shape_pt_sequence": seq,
                }
                for seq, stop_id in enumerate(order, start=1)
            )
    table("shapes.txt", ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"], shapes)
    table(
        "stop_times.txt",
        ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence", "timepoint"],
        stop_times,
    )
    table(
        "fare_attributes.txt",
        ["fare_id", "price", "currency_type", "payment_method", "transfers", "agency_id"],
        [
            {
                "fare_id": r.fare_id,
                "price": r.fare_yen,
                "currency_type": "JPY",
                "payment_method": 0,
                "transfers": 0,
                "agency_id": spec.AGENCY_ID,
            }
            for r in spec.ROUTES
        ],
    )
    table(
        "fare_rules.txt",
        ["fare_id", "route_id"],
        [{"fare_id": r.fare_id, "route_id": r.id} for r in spec.ROUTES],
    )
    return files


# --- OSM（歩く道と車の道） ---


# 行き先の種類 → OSM のタグ（pipeline の extract-places の取り出し方と合わせる）
OSM_POI_TAGS: dict[str, dict[str, str]] = {
    "hospital": {"amenity": "hospital"},
    "clinic": {"amenity": "clinic"},
    "supermarket": {"shop": "supermarket"},
    "pharmacy": {"amenity": "pharmacy"},
    "city_office": {"amenity": "townhall"},
    "community_center": {"amenity": "community_centre"},
    "senior_center": {"amenity": "social_facility", "social_facility:for": "senior"},
}


def osm_xml() -> str:
    stops = {s.id: (s.lat, s.lon) for s in spec.STOPS}
    homes = {h.id: (h.lat, h.lon) for h in spec.HOMES}
    # (名前, タグ, 通る点)。点は (lat, lon)
    ways: list[tuple[str, dict[str, str], list[tuple[float, float]]]] = [
        (
            "架空町道本線（SAMPLE）",
            {"highway": "tertiary"},
            [
                (33.70200, 133.25020),
                stops["S01"],
                stops["S02"],
                stops["S03"],
                stops["S04"],
                stops["S05"],
                (33.70240, 133.26300),
                stops["S06"],
                (33.70300, 133.26540),
            ],
        ),
        (
            "架空坂（SAMPLE）",
            # 坂下から坂の上まで約450mで約80m上る（平均およそ18%）
            {"highway": "residential", "incline": "18%"},
            [
                stops["S03"],
                (33.70300, 133.25900),
                (33.70400, 133.25860),
                (33.70500, 133.25900),
                (33.70580, 133.25870),
                homes["home-hill"],
            ],
        ),
        (
            "奥集落道（SAMPLE）",
            {"highway": "unclassified"},
            [stops["S01"], stops["S08"], stops["S07"], homes["home-hamlet"]],
        ),
        (
            "中町の山道（SAMPLE）",
            {"highway": "footway"},  # 歩く人だけ
            [stops["S02"], (33.70350, 133.25650), (33.70400, 133.25750), (33.70400, 133.25860)],
        ),
        (
            "駅前通り（SAMPLE）",
            {"highway": "residential"},
            [stops["S04"], homes["home-station"], (33.70250, 133.26040)],
        ),
    ]

    node_ids: dict[tuple[float, float], int] = {}
    node_lines: list[str] = []
    way_lines: list[str] = []
    for way_number, (name, tags, points) in enumerate(ways, start=1):
        refs = []
        for point in points:
            if point not in node_ids:
                node_ids[point] = len(node_ids) + 1
                node_lines.append(
                    f'  <node id="{node_ids[point]}" version="1" '
                    f'lat="{point[0]:.7f}" lon="{point[1]:.7f}"/>'
                )
            refs.append(node_ids[point])
        way_lines.append(f'  <way id="{1000 + way_number}" version="1">')
        way_lines.extend(f'    <nd ref="{ref}"/>' for ref in refs)
        all_tags = {**tags, "name": name, "source": SAMPLE_SOURCE, "note": "架空 SAMPLE"}
        way_lines.extend(
            f"    <tag k={quoteattr(k)} v={quoteattr(v)}/>" for k, v in sorted(all_tags.items())
        )
        way_lines.append("  </way>")

    # 行き先の点（pipeline の extract-places が OSM から取り出す見本）
    for number, place in enumerate(spec.PLACES, start=1):
        poi_tags = {
            **OSM_POI_TAGS[place.category],
            "name": place.name,
            "source": SAMPLE_SOURCE,
            "note": "架空 SAMPLE",
        }
        node_lines.append(
            f'  <node id="{5000 + number}" version="1" lat="{place.lat:.7f}" lon="{place.lon:.7f}">'
        )
        node_lines.extend(
            f"    <tag k={quoteattr(k)} v={quoteattr(v)}/>" for k, v in sorted(poi_tags.items())
        )
        node_lines.append("  </node>")

    south, west = spec.MESH_SOUTH, spec.MESH_WEST
    north = south + spec.MESH_ROWS / 480
    east = west + spec.MESH_COLS / 320
    return "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>',
            "<!-- 架空 SAMPLE：架空町の道。実在の道ではない -->",
            '<osm version="0.6" generator="rehearsal-pipeline build-fixtures">',
            f'  <bounds minlat="{south:.7f}" minlon="{west:.7f}" '
            f'maxlat="{north:.7f}" maxlon="{east:.7f}"/>',
            *node_lines,
            *way_lines,
            "</osm>",
            "",
        ]
    )


# --- まとめて書き出す ---

TEXT_FILES = {
    "municipalities_sample.geojson": municipalities_geojson,
    "places_sample.csv": places_csv,
    "addresses_sample.csv": addresses_csv,
    "support_rules_sample.csv": support_rules_csv,
    "meshes_sample.csv": meshes_csv,
    "mesh_map_sample.geojson": mesh_map_geojson,
    "osm/sample.osm": osm_xml,
    "real_format/n03_SAMPLE.geojson": n03_geojson,
    "real_format/places_SAMPLE.csv": real_places_csv,
    "real_format/xkt013_SAMPLE.geojson": xkt013_geojson,
}
DEM_FILE = "dem/dem_sample.tif"
# OTP 2 は OSM を PBF でしか読まないので、sample.osm（読みやすい XML）から作る
OSM_PBF_FILE = "osm/sample.osm.pbf"


def write_osm_pbf(osm_xml_path: Path, out: Path) -> None:
    """OSM の XML を PBF に変える（pyosmium）。

    libosmium は Windows で日本語を含むパスを開けないので、入力はバイト列で渡し、
    出力は一時フォルダ（ASCII のパス）に書いてからコピーする。
    """
    import tempfile

    import osmium

    out.parent.mkdir(parents=True, exist_ok=True)
    header = osmium.io.Header()
    header.set("generator", "rehearsal-pipeline build-fixtures (SAMPLE)")
    source = osmium.io.FileBuffer(osm_xml_path.read_bytes(), "osm")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_out = Path(tmp) / "out.osm.pbf"
        with osmium.SimpleWriter(str(tmp_out), header=header) as writer:
            for obj in osmium.FileProcessor(source):
                writer.add(obj)
        out.write_bytes(tmp_out.read_bytes())


def build_text_files() -> dict[str, str]:
    files = {name: make() for name, make in TEXT_FILES.items()}
    files.update({f"gtfs/{name}": text for name, text in gtfs_files().items()})
    return files


def build_fixtures(out_dir: Path) -> list[Path]:
    written = []
    for name, text in build_text_files().items():
        _write(out_dir / name, text)
        written.append(out_dir / name)
    write_dem(out_dir / DEM_FILE)
    written.append(out_dir / DEM_FILE)
    write_osm_pbf(out_dir / "osm" / "sample.osm", out_dir / OSM_PBF_FILE)
    written.append(out_dir / OSM_PBF_FILE)
    return written
