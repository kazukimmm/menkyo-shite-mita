"""fill-rail-stations：手で作った鉄道の時刻表の、空欄の駅の位置を埋める。

国土数値情報の鉄道（N02）の駅のうち、運営会社と駅名が一致するものの線の中心点を使う。
一致しない駅が1つでもあれば、何も書かずに一覧を出して止まる（推測で埋めない）。
もとから入っている位置は変えない。
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from collections.abc import Mapping, Sequence
from typing import Any

import shapely
from shapely.geometry import shape

from rehearsal.core.geo import haversine_m
from rehearsal_pipeline.sources import Fetcher
from rehearsal_pipeline.stages import PipelineContext, Report

RAW_KEY = "raw/rail/n02.zip"
STATION_SUFFIX = "_station.geojson"
DIGITS = 6
# 同じ会社・同じ名前の駅の線がこれより離れていれば、別の駅かもしれないので止まる
MAX_SPREAD_M = 1000.0
# stops.txt の x_operator で、2つの会社の駅をつなぐ印
OPERATOR_JOIN = "/"


class StationNotFoundError(ValueError):
    """位置の決まらない駅がある（どの駅かを一覧で出す）。"""


def station_features(data: bytes) -> list[dict[str, Any]]:
    """N02 の zip の中の、駅の GeoJSON（UTF-8 のもの）。"""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        found = [n for n in z.namelist() if n.lower().endswith(STATION_SUFFIX)]
        if len(found) != 1:
            raise ValueError(f"N02 の駅の .geojson が1つではありません（{len(found)} 件）")
        features: list[dict[str, Any]] = json.loads(z.read(found[0]).decode("utf-8"))["features"]
        return features


def station_center(
    features: Sequence[Mapping[str, Any]], operators: Sequence[str], name: str
) -> tuple[float, float] | None:
    """運営会社と駅名が一致する駅の線の中心点（緯度, 経度）。無いか、離れた2か所なら None。"""
    lines = [
        shape(f["geometry"])
        for f in features
        if f["properties"].get("N02_004") in operators and f["properties"].get("N02_005") == name
    ]
    if not lines:
        return None
    centers = [line.centroid for line in lines]
    if any(haversine_m(centers[0].y, centers[0].x, c.y, c.x) > MAX_SPREAD_M for c in centers):
        return None
    center = shapely.union_all(lines).centroid
    return round(center.y, DIGITS), round(center.x, DIGITS)


def fill_stops(
    text: str, features: Sequence[Mapping[str, Any]], operators: Mapping[str, str]
) -> tuple[str, int]:
    """stops.txt の空欄の位置を埋めた中身と、埋めた数。"""
    reader = csv.DictReader(io.StringIO(text.removeprefix("\ufeff")))
    rows, columns = list(reader), list(reader.fieldnames or [])
    filled, missing = 0, []
    for row in rows:
        if row["stop_lat"] and row["stop_lon"]:
            continue
        names = [operators.get(o, "") for o in row["x_operator"].split(OPERATOR_JOIN)]
        center = station_center(features, names, row["stop_name"])
        if center is None:
            missing.append(f"{row['stop_name']}（{row['x_operator']}）")
            continue
        row["stop_lat"], row["stop_lon"] = (f"{v:.{DIGITS}f}" for v in center)
        filled += 1
    if missing:
        raise StationNotFoundError(
            f"位置の決まらない駅が {len(missing)} か所あります（何も書いていません）："
            + "、".join(missing)
        )
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue(), filled


def fill_rail_stations(
    ctx: PipelineContext, report: Report, *, fetcher: Fetcher, refresh: bool = False
) -> None:
    source = ctx.region.rail_stations
    item = "鉄道の駅の位置"
    if source is None:
        report.skip(item, "この地域には設定が無い", "地域設定の rail_stations に入れる")
        return
    feed = next(f for f in ctx.region.gtfs_feeds if f.id == source.feed)
    path = ctx.repo_path(*feed.path.split("/"), "stops.txt")
    if not path.is_file():
        report.skip(item, "手で作った時刻表が無いためスキップ", f"{feed.path} に GTFS の表を置く")
        return
    if refresh or not ctx.store.exists(RAW_KEY):
        ctx.store.write_bytes(RAW_KEY, fetcher.get(source.url))
        report.wrote(RAW_KEY)
    report.read(RAW_KEY)
    features = station_features(ctx.store.read_bytes(RAW_KEY))
    text, filled = fill_stops(path.read_text(encoding="utf-8-sig"), features, source.operators)
    if filled:
        path.write_text(text, encoding="utf-8", newline="\n")
        report.wrote(ctx.rel(path))
    report.count("stations_filled", filled)
