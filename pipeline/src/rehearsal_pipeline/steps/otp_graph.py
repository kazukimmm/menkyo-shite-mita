"""build-otp-graph：前の段の成果物（GTFS・OSM・標高）から OTP のグラフを作る。

成果物は infra/otp/graphs/<地域> に集める。
できたグラフ（graph.obj）と router-config.json は置き場の build/otp/ にも書く
（AWS では OTP のコンテナが起動時にここから取ってくる。infra/lib/api-stack.ts）。

グラフ作りは make otp-build と同じ手順（rehearsal_pipeline.otp.run_graph_build）を呼ぶ。
"""

from __future__ import annotations

import json
import shutil

from rehearsal.data_files import CLEAN_GTFS
from rehearsal_pipeline import otp
from rehearsal_pipeline.sources import GraphBuilder
from rehearsal_pipeline.stages import PipelineContext, Report
from rehearsal_pipeline.steps.dem import DEM_KEY, DEM_PREFIX
from rehearsal_pipeline.steps.osm import clean_osm_key

GRAPH_INFO_KEY = "build/otp/graph.json"
GRAPH_KEY = "build/otp/graph.obj"
ROUTER_CONFIG_KEY = "build/otp/router-config.json"


def build_otp_graph(ctx: PipelineContext, report: Report, *, builder: GraphBuilder) -> None:
    region = ctx.region
    feeds = sorted(k for k in ctx.store.list_keys(CLEAN_GTFS) if k.endswith(".zip"))
    osm_key = clean_osm_key(region.id)
    missing = []
    if not feeds:
        missing.append("GTFS（検証を通ったもの）")
    if not ctx.store.exists(osm_key):
        missing.append("OSM")
    if not ctx.store.exists(DEM_KEY):
        missing.append("標高")
    if missing:
        report.warn(
            f"{'・'.join(missing)} が無いため、グラフは作りませんでした（前の段で未設定の項目）"
        )
        return
    paths = otp.OtpPaths(ctx.repo_root)
    dest = ctx.graphs_dir / region.id if ctx.graphs_dir else paths.graph_dir(region.id)
    dest.mkdir(parents=True, exist_ok=True)
    # 前回のデータを消してから置く（何度動かしても同じ中身にする）
    for old in dest.iterdir():
        if old.is_file() and (old.suffix in (".zip", ".pbf", ".tif") or old.name == "graph.obj"):
            old.unlink()
    for name in otp.CONFIG_FILES:
        shutil.copyfile(paths.infra / name, dest / name)
    for key in feeds:
        name = key.rsplit("/", 1)[-1].removesuffix(".zip")
        (dest / f"{name}-gtfs.zip").write_bytes(ctx.store.read_bytes(key))
        report.read(key)
    (dest / f"{region.id}.osm.pbf").write_bytes(ctx.store.read_bytes(osm_key))
    report.read(osm_key)
    for key in sorted(k for k in ctx.store.list_keys(DEM_PREFIX) if k.endswith(".tif")):
        (dest / key.rsplit("/", 1)[-1]).write_bytes(ctx.store.read_bytes(key))
        report.read(key)
    otp.write_dem_sources(dest)
    graph = builder.build(region, dest)
    report.wrote(ctx.rel(graph))
    # OTP が起動に使う2つを置き場にも置く
    ctx.store.write_bytes(GRAPH_KEY, graph.read_bytes())
    ctx.store.write_bytes(ROUTER_CONFIG_KEY, (dest / "router-config.json").read_bytes())
    report.wrote(GRAPH_KEY)
    report.wrote(ROUTER_CONFIG_KEY)
    info = {
        "region": region.id,
        "otp_version": otp.OTP_VERSION,
        "graph": ctx.rel(graph),
        "gtfs": [k.rsplit("/", 1)[-1] for k in feeds],
    }
    ctx.store.write_text(GRAPH_INFO_KEY, json.dumps(info, ensure_ascii=False, indent=1) + "\n")
    report.wrote(GRAPH_INFO_KEY)
    report.count("gtfs_feeds", len(feeds))
