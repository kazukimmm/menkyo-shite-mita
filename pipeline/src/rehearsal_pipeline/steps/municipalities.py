"""fetch-municipalities：行政区域（市町村の境界）を取り、市町村ごとの GeoJSON にする。

- 国土数値情報の行政区域（N03）の zip（GeoJSON 入り）を、地域設定の
  municipality_boundaries.url から取る。手で置いたファイル
  （data/raw/<地域>/municipalities.geojson / .json / .zip）があれば、それを優先する
- 島などに分かれた面を市町村コードごとにまとめ、隣との境目がずれないように簡略化する
- 県全体を入れる（--scope demo でも同じ。県内のどこでも市町村が決まるように）
- 架空の地域は data/fixtures の見本を同じ形で書く
"""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any

import shapely
from shapely.geometry import mapping, shape

from rehearsal.adapters.common import MUNICIPALITIES_SAMPLE
from rehearsal.data_files import (
    MUNICIPALITIES_KEY,
    feature_to_municipality,
    municipalities_geojson,
    read_feature_collection,
)
from rehearsal.domain import Municipality
from rehearsal_pipeline.sources import Fetcher
from rehearsal_pipeline.stages import PipelineContext, Report

RAW_KEY = "raw/municipalities/n03.zip"
MANUAL_SUFFIXES = (".geojson", ".json", ".zip")
ITEM = "行政区域（市町村の境界）"
# 緯度1度のおおよその長さ（m）。簡略化の幅を度に直すときに使う
METERS_PER_DEGREE = 111_000.0
DIGITS = 6


def geojson_bytes(name: str, data: bytes) -> bytes:
    """zip なら中の .geojson を取り出す（1つだけのはず）。"""
    if not name.endswith(".zip"):
        return data
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        found = [n for n in z.namelist() if n.lower().endswith(".geojson")]
        if len(found) != 1:
            raise ValueError(f"{name} の中の .geojson が1つではありません（{len(found)} 件）")
        return z.read(found[0])


def _round(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, DIGITS)
    if isinstance(value, (list, tuple)):
        return [_round(v) for v in value]
    return value


def merge_n03(features: list[dict[str, Any]], tolerance_m: float) -> list[Municipality]:
    """N03 の面を市町村コード（N03_007）ごとにまとめて簡略化する。コードの無い面は除く。"""
    parts: dict[str, list[Any]] = {}
    names: dict[str, str] = {}
    for feature in features:
        props = feature.get("properties") or {}
        code = str(props.get("N03_007") or "").strip()
        if not code:  # 所属未定地
            continue
        # 政令指定都市は N03_005 が区の名前
        names[code] = f"{props.get('N03_004') or ''}{props.get('N03_005') or ''}"
        parts.setdefault(code, []).append(shape(feature["geometry"]))
    codes = sorted(parts)
    merged = [shapely.union_all(parts[c]) for c in codes]
    # 隣の市町村と共有する線を同じ形のまま簡略化する（別々にすると、すき間や重なりができる）
    simplified = shapely.coverage_simplify(merged, tolerance_m / METERS_PER_DEGREE)
    return [
        Municipality(
            code=code,
            name=names[code],
            boundary={
                "type": geometry.geom_type,
                "coordinates": _round(mapping(geometry)["coordinates"]),
            },
            is_sample=False,
        )
        for code, geometry in zip(codes, simplified, strict=True)
    ]


def _source(ctx: PipelineContext, report: Report, fetcher: Fetcher, refresh: bool) -> bytes | None:
    region_id = ctx.region.id
    for suffix in MANUAL_SUFFIXES:
        path = ctx.repo_path("data", "raw", region_id, f"municipalities{suffix}")
        if path.is_file():
            report.read(ctx.rel(path))
            return geojson_bytes(path.name, path.read_bytes())
    boundaries = ctx.region.municipality_boundaries
    if boundaries is None or not boundaries.url:
        return None
    if refresh or not ctx.store.exists(RAW_KEY):
        ctx.store.write_bytes(RAW_KEY, fetcher.get(boundaries.url))
        report.wrote(RAW_KEY)
    report.read(RAW_KEY)
    return geojson_bytes(RAW_KEY, ctx.store.read_bytes(RAW_KEY))


def fetch_municipalities(
    ctx: PipelineContext, report: Report, *, fetcher: Fetcher, refresh: bool = False
) -> None:
    region = ctx.region
    if region.is_sample:
        path = ctx.repo_path(*MUNICIPALITIES_SAMPLE.split("/"))
        report.read(ctx.rel(path))
        features = read_feature_collection(path.name, path.read_bytes())
        municipalities = [feature_to_municipality(f) for f in features]
        note = "架空 SAMPLE：架空町の境界"
    else:
        data = _source(ctx, report, fetcher, refresh)
        if data is None:
            report.skip(
                ITEM,
                "取得元が未設定のためスキップ（市町村が決まらず、返納支援とメッシュが使えない）",
                f"config/regions/{region.id}.yaml の municipality_boundaries に入れるか、"
                f"data/raw/{region.id}/municipalities.geojson（か .zip）を置く",
            )
            return
        features = json.loads(data.decode("utf-8")).get("features", [])
        municipalities = merge_n03(features, ctx.config.municipalities.simplify_tolerance_m)
        boundaries = region.municipality_boundaries
        note = f"{boundaries.attribution} {boundaries.edition}" if boundaries else ""
        report.count("source_polygons", len(features))
    if not municipalities:
        raise ValueError("行政区域に市町村が1つもありません（N03_007 の列を確かめてください）")
    text = municipalities_geojson(municipalities, note)
    ctx.store.write_text(MUNICIPALITIES_KEY, text)
    report.wrote(MUNICIPALITIES_KEY)
    report.count("municipalities", len(municipalities))
    report.count("bytes", len(text.encode("utf-8")))
