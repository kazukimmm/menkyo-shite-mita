"""pipeline が書き、API が読むファイルの置き場所と形（1つの定義。書く側も読む側もこれを使う）。

置き場は ``var/storage/<地域>/``（STORAGE=local）。

- 行き先：clean/places/places.csv（PLACE_COLUMNS）
- 行政区域：clean/municipalities/municipalities.geojson
  （properties は MUNICIPALITY_PROPERTIES）
- 250m メッシュ：clean/mesh/meshes.csv（MESH_COLUMNS。人口が不明なら pop_75plus は空欄）
- 時刻表：clean/gtfs/<フィードの id>.zip
- 時刻表の一覧（使うもの・期限切れで外したもの）：clean/gtfs_feeds.json（FeedStatusFile）
- 鉄道の運賃表：clean/rail_fares.csv（adapters/rail_fares.py。鉄道の時刻表を手で作った地域だけ）
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterable
from typing import Any

from rehearsal.adapters.common import DataFileError, parse_bool
from rehearsal.core.open_hours import format_open_windows, parse_open_windows
from rehearsal.domain import MeshCell, Municipality, Place
from rehearsal.domain.dataset import FeedStatusFile

# pipeline の置き場（リポジトリのルートから）
PIPELINE_DIR = "var/storage"

PLACES_KEY = "clean/places/places.csv"
MUNICIPALITIES_KEY = "clean/municipalities/municipalities.geojson"
MESHES_KEY = "clean/mesh/meshes.csv"
CLEAN_GTFS = "clean/gtfs"
FEED_STATUS_KEY = "clean/gtfs_feeds.json"
RAIL_FARES_KEY = "clean/rail_fares.csv"


def region_key(region_id: str, key: str) -> str:
    """地域の置き場の key（clean/… など）を、リポジトリのルートからの道筋にする。"""
    return f"{PIPELINE_DIR}/{region_id}/{key}"


def _csv_text(columns: list[str], rows: Iterable[dict[str, str]], comment: str) -> str:
    buf = io.StringIO()
    if comment:
        buf.write(f"# {comment}\n")
    writer = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _bool_text(value: bool) -> str:
    return "true" if value else "false"


# --- 時刻表の一覧 ---


def feed_status_json(status: FeedStatusFile) -> str:
    return json.dumps(status.model_dump(mode="json"), ensure_ascii=False, indent=1) + "\n"


def read_feed_status(data: bytes) -> FeedStatusFile:
    return FeedStatusFile.model_validate_json(data)


# --- 行き先 ---

# data/manual/places_override.csv と架空のサンプルも同じ列（最後に note があってもよい）
PLACE_COLUMNS = [
    "id",
    "category",
    "name",
    "lat",
    "lon",
    "municipality_code",
    "default_stay_minutes",
    "open_windows",
    "source",
    "is_sample",
]


def row_to_place(row: dict[str, str]) -> Place:
    return Place.model_validate(
        {
            "id": (row.get("id") or "").strip(),
            "category": (row.get("category") or "").strip(),
            "name": (row.get("name") or "").strip(),
            "lat": row.get("lat"),
            "lon": row.get("lon"),
            "municipality_code": (row.get("municipality_code") or "").strip(),
            "default_stay_minutes": row.get("default_stay_minutes"),
            "open_windows": parse_open_windows(row.get("open_windows")),
            "source": (row.get("source") or "").strip(),
            "is_sample": parse_bool(row.get("is_sample"), default=False),
        }
    )


def place_to_row(place: Place) -> dict[str, str]:
    """row_to_place の逆。"""
    return {
        "id": place.id,
        "category": place.category.value,
        "name": place.name,
        "lat": f"{place.lat:.7f}",
        "lon": f"{place.lon:.7f}",
        "municipality_code": place.municipality_code,
        "default_stay_minutes": str(place.default_stay_minutes),
        "open_windows": format_open_windows(place.open_windows),
        "source": place.source,
        "is_sample": _bool_text(place.is_sample),
    }


def places_csv(places: Iterable[Place], comment: str = "") -> str:
    return _csv_text(PLACE_COLUMNS, (place_to_row(p) for p in places), comment)


# --- 250m メッシュ ---

MESH_COLUMNS = ["mesh_code", "lat", "lon", "municipality_code", "pop_75plus", "is_sample"]


def row_to_mesh(row: dict[str, str]) -> MeshCell:
    """pop_75plus が空欄なら「不明」（None）。0 とは区別する。"""
    population = (row.get("pop_75plus") or "").strip()
    return MeshCell.model_validate(
        {
            **{c: row.get(c) for c in ("mesh_code", "lat", "lon", "municipality_code")},
            "pop_75plus": population or None,
            "is_sample": parse_bool(row.get("is_sample"), default=False),
        }
    )


def mesh_to_row(cell: MeshCell) -> dict[str, str]:
    """row_to_mesh の逆。"""
    return {
        "mesh_code": cell.mesh_code,
        "lat": f"{cell.lat:.7f}",
        "lon": f"{cell.lon:.7f}",
        "municipality_code": cell.municipality_code,
        "pop_75plus": "" if cell.pop_75plus is None else f"{cell.pop_75plus:.4f}",
        "is_sample": _bool_text(cell.is_sample),
    }


def meshes_csv(cells: Iterable[MeshCell], comment: str = "") -> str:
    return _csv_text(MESH_COLUMNS, (mesh_to_row(c) for c in cells), comment)


# --- 行政区域 ---

MUNICIPALITY_PROPERTIES = ("code", "name", "is_sample")


def feature_to_municipality(feature: dict[str, Any]) -> Municipality:
    props = feature.get("properties") or {}
    return Municipality.model_validate(
        {
            "code": str(props.get("code", "")),
            "name": props.get("name", ""),
            "boundary": feature.get("geometry") or {},
            "is_sample": bool(props.get("is_sample", False)),
        }
    )


def municipalities_geojson(municipalities: Iterable[Municipality], note: str = "") -> str:
    """feature_to_municipality で読める FeatureCollection。"""
    collection = {
        "type": "FeatureCollection",
        "note": note,
        "features": [
            {
                "type": "Feature",
                "properties": {"code": m.code, "name": m.name, "is_sample": m.is_sample},
                "geometry": m.boundary,
            }
            for m in municipalities
        ],
    }
    return json.dumps(collection, ensure_ascii=False, separators=(",", ":")) + "\n"


def read_feature_collection(key: str, data: bytes) -> list[dict[str, Any]]:
    loaded = json.loads(data.decode("utf-8"))
    if not isinstance(loaded, dict) or loaded.get("type") != "FeatureCollection":
        raise DataFileError(f"{key} は GeoJSON の FeatureCollection にしてください")
    features: list[dict[str, Any]] = loaded.get("features", [])
    return features
