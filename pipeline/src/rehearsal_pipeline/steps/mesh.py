"""compute-mesh：メッシュごとに中心を仮の自宅として「車なしの1週間」を計算する。

結果は市町村ごとの GeoJSON に書く。

- 用事は config/pipeline.yaml の「標準の用事セット」（mesh.errands）
- メッシュ1つの結果は build/mesh/cells/<メッシュ番号>.json。同じ条件の結果があれば計算し直さない
  （途中で止まっても、もう一度動かせば続きから。--restart で全部やり直す）
- GeoJSON には計算結果だけを入れる（行き先の名前・経路・住所などの元データは入れない）
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from rehearsal.adapters.common import DataNotReadyError
from rehearsal.adapters.factory import Adapters
from rehearsal.core.mesh import quarter_mesh_bounds
from rehearsal.data_files import PLACES_KEY
from rehearsal.domain import MeshCell
from rehearsal.domain.rehearsal import RehearsalRequest, RehearsalResult
from rehearsal.rehearsal_config import load_rehearsal_settings
from rehearsal.service import simulate
from rehearsal_pipeline.stages import PipelineContext, Report

logger = logging.getLogger("rehearsal_pipeline")

CELLS_DIR = "build/mesh/cells"
MESH_DIR = "build/mesh"
ALL_FILE = f"{MESH_DIR}/all.geojson"
# 計算に失敗したメッシュの一覧（メッシュ番号と例外の種類だけ。座標や住所は入れない）
FAILED_FILE = f"{MESH_DIR}/failed.json"


def mesh_request(ctx: PipelineContext, cell: MeshCell) -> RehearsalRequest:
    cfg = ctx.config.mesh
    return RehearsalRequest.model_validate(
        {
            "home": {"lat": cell.lat, "lon": cell.lon},
            "errands": [
                {"category": e.category, "times_per_week": e.times_per_week} for e in cfg.errands
            ],
            "walk": {"max_meters": cfg.walk_max_meters, "avoid_steep": cfg.avoid_steep},
            "age_group": cfg.age_group,
        }
    )


def mesh_status(result: RehearsalResult) -> str:
    """メッシュの色。docs/open-questions.md #37

    仮：バスと歩きでは行けない用事が1つでもあれば RED、片道だけなら YELLOW、ほかは GREEN。
    """
    visits = [v for day in result.week for v in day.visits]
    if any(e.unassigned for e in result.errands) or any(v.status == "RED" for v in visits):
        return "RED"
    if any(v.status == "YELLOW" for v in visits):
        return "YELLOW"
    return "GREEN"


def cell_summary(result: RehearsalResult) -> dict[str, Any]:
    visits = [v for day in result.week for v in day.visits]
    not_transit = {v.errand_id for v in visits if v.status != "GREEN"}
    return {
        "status": mesh_status(result),
        # 車の道がつながらず、タクシー代を直線距離から見積もった
        "taxi_fare_estimated": any(leg.fare_estimated for leg in result.legs),
        "unreachable_errands": len(not_transit),
        "errands": len(result.errands),
    }


def _places_digest(ctx: PipelineContext) -> str:
    """標準の用事で行く種類の行き先（店が増えたり減ったりしたら計算し直す）。"""
    used = {e.category for e in ctx.config.mesh.errands}
    if not ctx.store.exists(PLACES_KEY):
        return ""
    lines = [
        x
        for x in ctx.store.read_bytes(PLACES_KEY).decode("utf-8-sig").splitlines()
        if not x.startswith("#")
    ]
    rows = sorted(
        json.dumps(row, sort_keys=True, ensure_ascii=False)
        for row in csv.DictReader(lines)
        if row["category"] in used
    )
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


def fingerprint(ctx: PipelineContext) -> str:
    """結果を使い回してよいかの印（標準の用事セット・計算の設定・地域が同じなら同じ）。"""
    rehearsal_settings = load_rehearsal_settings(ctx.settings.config_dir)
    material = json.dumps(
        {
            "mesh": ctx.config.mesh.model_dump(mode="json"),
            "rehearsal": rehearsal_settings.model_dump(mode="json"),
            # デモの住所と代表地点はメッシュの計算に関係しないので外す
            "region": ctx.region.model_dump(mode="json", exclude={"demo_homes", "sanity_points"}),
            "routing": ctx.settings.routing_engine,
            "places": _places_digest(ctx),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(material.encode()).hexdigest()[:16]


def _compute_one(ctx: PipelineContext, adapters: Adapters, cell: MeshCell) -> dict[str, Any]:
    rehearsal_settings = load_rehearsal_settings(ctx.settings.config_dir)
    result = simulate(
        mesh_request(ctx, cell), adapters, ctx.settings, rehearsal_settings, max_workers=1
    )
    return cell_summary(result)


def _municipality_name(adapters: Adapters, code: str) -> str:
    """市町村名。行政区域が未取り込みならコードのまま。"""
    try:
        municipality = adapters.municipalities.get(code)
    except DataNotReadyError:
        return code
    return municipality.name if municipality else code


def feature(cell: MeshCell, summary: dict[str, Any], name: str, is_sample: bool) -> dict[str, Any]:
    south, west, north, east = quarter_mesh_bounds(cell.mesh_code)
    ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
    return {
        "type": "Feature",
        "properties": {
            "mesh_code": cell.mesh_code,
            "municipality_code": cell.municipality_code,
            "municipality_name": name,
            **{k: summary[k] for k in sorted(summary)},
            # 不明は null（0 人とは書かない）
            "pop_75plus": None if cell.pop_75plus is None else round(cell.pop_75plus),
            "is_sample": is_sample,
        },
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[round(x, 7), round(y, 7)] for x, y in ring]],
        },
    }


def _attributions(ctx: PipelineContext) -> list[str]:
    """地図に出す出典（架空の地域は無し）。"""
    if ctx.region.is_sample:
        return []
    boundaries = ctx.region.municipality_boundaries
    return [
        *([f"{boundaries.attribution} {boundaries.edition}"] if boundaries else []),
        ctx.config.mesh_population.attribution,
    ]


def compute_mesh(
    ctx: PipelineContext,
    report: Report,
    *,
    workers: int | None = None,
    restart: bool = False,
    limit: int | None = None,
    compute: Callable[[PipelineContext, Adapters, MeshCell], dict[str, Any]] | None = None,
) -> None:
    region = ctx.region
    adapters = ctx.adapters()
    try:
        cells = adapters.meshes.list_cells()
    except DataNotReadyError:
        report.skip(
            "メッシュ（250m）",
            "メッシュがまだ無いためスキップ",
            "fetch-municipalities と fetch-mesh-population を先に動かす",
        )
        return
    if limit is not None:
        cells = cells[:limit]
    report.read(f"メッシュ：{adapters.meshes.describe().name}（{len(cells)} 件）")
    report.read("config/pipeline.yaml（mesh：標準の用事セット）")
    mark = fingerprint(ctx)
    run = compute or _compute_one
    todo: list[MeshCell] = []
    done: dict[str, dict[str, Any]] = {}
    for cell in cells:
        key = f"{CELLS_DIR}/{cell.mesh_code}.json"
        if not restart and ctx.store.exists(key):
            saved = json.loads(ctx.store.read_bytes(key))
            if saved.get("fingerprint") == mark:
                done[cell.mesh_code] = saved["summary"]
                continue
        todo.append(cell)
    reused = len(done)

    def work(cell: MeshCell) -> tuple[MeshCell, dict[str, Any] | None, str | None]:
        # 1つのメッシュの失敗で全体を止めない（失敗したものは数えて、次に動かしたときにやり直す）
        try:
            return cell, run(ctx, adapters, cell), None
        except Exception as e:
            return cell, None, type(e).__name__

    failed: dict[str, str] = {}
    n_workers = workers or ctx.config.mesh.default_workers
    with ThreadPoolExecutor(max_workers=n_workers) as pool:
        for i, (cell, summary, error) in enumerate(pool.map(work, todo), start=1):
            if summary is None:
                failed[cell.mesh_code] = error or "Error"
                continue
            ctx.store.write_text(
                f"{CELLS_DIR}/{cell.mesh_code}.json",
                json.dumps(
                    {"fingerprint": mark, "mesh_code": cell.mesh_code, "summary": summary},
                    ensure_ascii=False,
                    sort_keys=True,
                )
                + "\n",
            )
            done[cell.mesh_code] = summary
            if i % 50 == 0:
                logger.info("compute-mesh: %d / %d", i, len(todo))

    ctx.store.write_text(
        FAILED_FILE,
        json.dumps(
            [{"mesh_code": code, "error": failed[code]} for code in sorted(failed)],
            ensure_ascii=False,
            indent=1,
        )
        + "\n",
    )
    report.wrote(FAILED_FILE)
    if failed:
        kinds = "、".join(sorted(set(failed.values())))
        report.warn(
            f"{len(failed)} メッシュの計算に失敗しました（{kinds}）。もう一度動かすとやり直します"
        )

    by_city: dict[str, list[dict[str, Any]]] = {}
    for cell in cells:
        if cell.mesh_code not in done:
            continue
        name = _municipality_name(adapters, cell.municipality_code)
        f = feature(cell, done[cell.mesh_code], name, region.is_sample)
        by_city.setdefault(cell.municipality_code, []).append(f)
    title = f"{region.name}のメッシュ地図（計算結果）"
    note = (
        "架空 SAMPLE：架空町のメッシュで計算した結果"
        if region.is_sample
        else "時刻表と公示運賃にもとづく目安"
    )
    attributions = _attributions(ctx)
    all_features = []
    for code in sorted(by_city):
        key = f"{MESH_DIR}/{code}.geojson"
        collection = {
            "type": "FeatureCollection",
            "name": title,
            "note": note,
            "attributions": attributions,
            "features": by_city[code],
        }
        ctx.store.write_text(key, json.dumps(collection, ensure_ascii=False, indent=1) + "\n")
        report.wrote(key)
        all_features += by_city[code]
    collection = {
        "type": "FeatureCollection",
        "name": title,
        "note": note,
        "attributions": attributions,
        "features": all_features,
    }
    ctx.store.write_text(ALL_FILE, json.dumps(collection, ensure_ascii=False, indent=1) + "\n")
    report.wrote(ALL_FILE)
    report.count("meshes", len(cells))
    report.count("computed", len(todo))
    report.count("reused", reused)
    report.count("failed", len(failed))
    report.count("municipalities", len(by_city))
    for status in ("GREEN", "YELLOW", "RED"):
        report.count(f"meshes_{status}", sum(1 for s in done.values() if s["status"] == status))
    if ctx.settings.routing_engine == "fake":
        report.warn(
            "経路は偽物（ROUTING_ENGINE=fake）で計算しました。"
            "本物は OTP_URL を入れて ROUTING_ENGINE=otp"
        )
