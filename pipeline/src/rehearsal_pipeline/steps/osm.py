"""fetch-osm：地域設定の osm_extract_url から OSM を取り、地域の範囲に切り出す（pyosmium）。

切り出し方：範囲の中の点と、その点を1つでも通る道（道の点は範囲の外も含めて全部）を残す。
関係（relation）は残さない（仮：曲がれない交差点などは失う。docs/open-questions.md #39）。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from rehearsal.domain import BBox
from rehearsal_pipeline.sources import Fetcher
from rehearsal_pipeline.stages import PipelineContext, Report


def raw_osm_key(region_id: str) -> str:
    return f"raw/osm/{region_id}.osm.pbf"


def clean_osm_key(region_id: str) -> str:
    return f"clean/osm/{region_id}.osm.pbf"


def clip_pbf(data: bytes, bbox: BBox | list[BBox]) -> tuple[bytes, dict[str, int]]:
    """PBF を範囲（四角1つか、いくつか）で切り出す。

    libosmium は日本語のパスを開けないので、入出力はバイト列と一時フォルダで行う。
    """
    import osmium

    boxes = bbox if isinstance(bbox, list) else [bbox]
    inside: set[int] = set()
    keep_ways: set[int] = set()
    needed: set[int] = set()
    for obj in osmium.FileProcessor(osmium.io.FileBuffer(data, "pbf")):
        if isinstance(obj, osmium.osm.Node):
            loc = obj.location
            if loc.valid() and any(b.contains(loc.lat, loc.lon) for b in boxes):
                inside.add(obj.id)
        elif isinstance(obj, osmium.osm.Way):
            refs = [n.ref for n in obj.nodes]
            if any(r in inside for r in refs):
                keep_ways.add(obj.id)
                needed.update(refs)
    needed |= inside
    header = osmium.io.Header()
    header.set("generator", "rehearsal-pipeline fetch-osm")
    counts = {"nodes": 0, "ways": 0}
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "clip.osm.pbf"
        with osmium.SimpleWriter(str(out), header=header) as writer:
            for obj in osmium.FileProcessor(osmium.io.FileBuffer(data, "pbf")):
                if isinstance(obj, osmium.osm.Node) and obj.id in needed:
                    writer.add(obj)
                    counts["nodes"] += 1
                elif isinstance(obj, osmium.osm.Way) and obj.id in keep_ways:
                    writer.add(obj)
                    counts["ways"] += 1
        return out.read_bytes(), counts


def fetch_osm(
    ctx: PipelineContext, report: Report, *, fetcher: Fetcher, refresh: bool = False
) -> None:
    region = ctx.region
    raw = raw_osm_key(region.id)
    if region.is_sample:
        data = ctx.repo_path("data", "fixtures", "osm", "sample.osm.pbf").read_bytes()
        report.read("data/fixtures/osm/sample.osm.pbf")
        ctx.store.write_bytes(raw, data)
        report.wrote(raw)
    elif not region.osm_extract_url:
        report.skip(
            "道路データ（OSM）",
            "osm_extract_url が未設定のためスキップ",
            f"config/regions/{region.id}.yaml の osm_extract_url に"
            " OSM の抽出（.osm.pbf）の URL を入れる",
        )
        return
    elif ctx.store.exists(raw) and not refresh:
        data = ctx.store.read_bytes(raw)
        report.read(f"{raw}（前回取得したもの。--refresh で取り直す）")
    else:
        data = fetcher.get(region.osm_extract_url)
        report.read(region.osm_extract_url)
        ctx.store.write_bytes(raw, data)
        report.wrote(raw)
    clipped, counts = clip_pbf(data, region.area_boxes())
    clean = clean_osm_key(region.id)
    ctx.store.write_bytes(clean, clipped)
    report.wrote(clean)
    for name, value in counts.items():
        report.count(name, value)
    report.read("OSM のライセンス：© OpenStreetMap contributors（ODbL）")
