"""build-dem：地理院の標高タイル（PNG）を範囲分取り、標高に変えて GeoTIFF につなぐ。

タイルは置き場の raw/dem/tiles にためる（2回目からは取らない）。取るたびに間を空ける。
架空の地域は data/fixtures/dem の見本の標高を使う（ネットワークを使わない）。
"""

from __future__ import annotations

from rehearsal_pipeline.sources import TileSource
from rehearsal_pipeline.stages import PipelineContext, Report
from rehearsal_pipeline.tiles import (
    NODATA,
    TILE_SIZE,
    decode_dem_png,
    mosaic_geotiff,
    tiles_for_bbox,
)

DEM_KEY = "clean/dem/dem.tif"
DEM_PREFIX = "clean/dem/"


def dem_key(index: int) -> str:
    """範囲の四角ごとの GeoTIFF。1つ目は dem.tif、2つ目からは dem-2.tif …。

    離れたデモ地域を1枚に貼ると、間の空白で何百 MB にもなるので分ける（OTP は複数を読める）。
    """
    return DEM_KEY if index == 0 else f"{DEM_PREFIX}dem-{index + 1}.tif"


def build_dem(
    ctx: PipelineContext, report: Report, *, tiles: TileSource, max_tiles: int | None = None
) -> None:
    import numpy as np

    region = ctx.region
    if region.is_sample:
        path = ctx.repo_path("data", "fixtures", "dem", "dem_sample.tif")
        ctx.store.write_bytes(DEM_KEY, path.read_bytes())
        report.read("data/fixtures/dem/dem_sample.tif")
        report.wrote(DEM_KEY)
        return
    cfg = ctx.config.dem
    limit = max_tiles or cfg.max_tiles
    wanted = sorted({t for box in region.area_boxes() for t in tiles_for_bbox(box, cfg.zoom)})
    report.count("tiles_needed", len(wanted))
    if len(wanted) > limit:
        minutes = round(len(wanted) * cfg.request_interval_s / 60)
        report.skip(
            "標高（地理院タイル）",
            f"範囲が広く {len(wanted)} 枚になる（上限 {limit} 枚）ためスキップ",
            f"範囲を確かめてから --max-tiles {len(wanted)} を付けて build-dem を実行する"
            f"（取得に約 {minutes} 分）",
        )
        return
    missing_tiles: set[tuple[int, int]] = set()
    written: list[str] = []
    for box in region.area_boxes():
        got = {}
        for x, y in tiles_for_bbox(box, cfg.zoom):
            data = tiles.tile(cfg.zoom, x, y)
            if data is None:
                missing_tiles.add((x, y))
                got[(x, y)] = np.full((TILE_SIZE, TILE_SIZE), NODATA, dtype=np.float32)
            else:
                got[(x, y)] = decode_dem_png(data)
        if missing_tiles.issuperset(got):
            continue
        key = dem_key(len(written))
        ctx.store.write_bytes(key, mosaic_geotiff(got, cfg.zoom))
        report.wrote(key)
        written.append(key)
    missing = len(missing_tiles)
    report.read(f"地理院タイル {cfg.tile_url.split('{', 1)[0]}（ズーム {cfg.zoom}）")
    # 前回より範囲の数が減ったときに、古いファイルを残さない
    if written:
        for old in ctx.store.list_keys(DEM_PREFIX):
            if old not in written:
                ctx.store.delete(old)
    report.count("tiles_missing", missing)
    if missing == len(wanted):
        report.warn("標高タイルが1枚もありませんでした（海だけの範囲か、取得の失敗）")
        return
    report.read("標高：国土地理院 基盤地図情報（標高タイル）")
