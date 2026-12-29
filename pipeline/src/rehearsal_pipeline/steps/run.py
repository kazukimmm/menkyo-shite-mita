"""コマンドの一覧と、全部を順に動かす all。"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from rehearsal_pipeline.sources import (
    BasicGtfsValidator,
    CachedHttpTileSource,
    Fetcher,
    GraphBuilder,
    GtfsValidator,
    HttpFetcher,
    MedicalFacilitySource,
    MeshPopulationSource,
    MobilityDataValidator,
    OtpGraphBuilder,
    ReinfolibMedicalSource,
    ReinfolibPopulationSource,
    ReinfolibTiles,
    TileSource,
)
from rehearsal_pipeline.stages import (
    PipelineContext,
    Report,
    Skip,
    load_report,
    run_step,
    save_report,
)
from rehearsal_pipeline.steps.dem import build_dem
from rehearsal_pipeline.steps.demo import build_demo
from rehearsal_pipeline.steps.gtfs import fetch_gtfs, validate_gtfs
from rehearsal_pipeline.steps.mesh import compute_mesh
from rehearsal_pipeline.steps.municipalities import fetch_municipalities
from rehearsal_pipeline.steps.osm import fetch_osm
from rehearsal_pipeline.steps.otp_graph import build_otp_graph
from rehearsal_pipeline.steps.places import extract_places
from rehearsal_pipeline.steps.population import fetch_mesh_population
from rehearsal_pipeline.steps.support_rules import load_support_rules

ValidatorChoice = Literal["auto", "gtfs-validator", "basic"]


@dataclass
class Sources:
    """外とつながる部分。テストでは偽物を入れる。"""

    fetcher: Fetcher
    validator: GtfsValidator
    tiles: TileSource
    medical: MedicalFacilitySource | None
    population: MeshPopulationSource | None
    builder: GraphBuilder


@dataclass
class Options:
    refresh: bool = False
    max_tiles: int | None = None
    workers: int | None = None
    restart: bool = False
    extra: dict[str, object] = field(default_factory=dict)


def choose_validator(ctx: PipelineContext, choice: ValidatorChoice) -> GtfsValidator:
    """auto：Java（17 以上）があれば MobilityData の gtfs-validator、無ければ簡単な検証。"""
    if choice == "basic":
        return BasicGtfsValidator()
    mobility = MobilityDataValidator(
        ctx.repo_path(".cache", "gtfs-validator"), date=ctx.config.gtfs_validation.date
    )
    if choice == "gtfs-validator":
        return mobility
    from rehearsal_pipeline.otp import find_java

    try:
        find_java(17)
    except RuntimeError:
        return BasicGtfsValidator()
    return mobility


def default_fetcher() -> Fetcher:
    """本物の取得（HTTP）。どれを使うかはここと default_sources だけで決める。"""
    return HttpFetcher()


def default_sources(
    ctx: PipelineContext, *, validator: ValidatorChoice = "auto", runner: str = "auto"
) -> Sources:
    fetcher = default_fetcher()
    key = (
        ctx.settings.reinfolib_api_key.get_secret_value() if ctx.settings.reinfolib_api_key else ""
    )
    places = ctx.config.places
    medical = (
        ReinfolibMedicalSource(
            ReinfolibTiles(
                key,
                places.reinfolib_url,
                places.reinfolib_zoom,
                fetcher,
                interval_s=places.reinfolib_request_interval_s,
                max_tiles=places.reinfolib_max_tiles,
                sleep=ctx.sleep,
                cache=ctx.store,
            )
        )
        if key
        else None
    )
    mesh = ctx.config.mesh_population
    population = (
        ReinfolibPopulationSource(
            ReinfolibTiles(
                key,
                mesh.url,
                mesh.zoom,
                fetcher,
                interval_s=mesh.request_interval_s,
                max_tiles=mesh.max_tiles,
                sleep=ctx.sleep,
                cache=ctx.store,
            ),
            mesh.year,
        )
        if key
        else None
    )
    return Sources(
        fetcher=fetcher,
        validator=choose_validator(ctx, validator),
        tiles=CachedHttpTileSource(
            ctx.config.dem.tile_url,
            ctx.store,
            fetcher,
            interval_s=ctx.config.dem.request_interval_s,
            sleep=ctx.sleep,
        ),
        medical=medical,
        population=population,
        builder=OtpGraphBuilder(ctx.repo_root, runner),
    )


StepRunner = Callable[[PipelineContext, Report, Sources, Options], None]

STEPS: list[tuple[str, StepRunner]] = [
    ("fetch-gtfs", lambda c, r, s, o: fetch_gtfs(c, r, fetcher=s.fetcher, refresh=o.refresh)),
    ("validate-gtfs", lambda c, r, s, o: validate_gtfs(c, r, validator=s.validator)),
    ("fetch-osm", lambda c, r, s, o: fetch_osm(c, r, fetcher=s.fetcher, refresh=o.refresh)),
    ("build-dem", lambda c, r, s, o: build_dem(c, r, tiles=s.tiles, max_tiles=o.max_tiles)),
    (
        "fetch-municipalities",
        lambda c, r, s, o: fetch_municipalities(c, r, fetcher=s.fetcher, refresh=o.refresh),
    ),
    (
        "fetch-mesh-population",
        lambda c, r, s, o: fetch_mesh_population(c, r, source=s.population),
    ),
    (
        "extract-places",
        lambda c, r, s, o: extract_places(c, r, medical=s.medical, fetcher=s.fetcher),
    ),
    ("load-support-rules", lambda c, r, s, o: load_support_rules(c, r)),
    ("build-otp-graph", lambda c, r, s, o: build_otp_graph(c, r, builder=s.builder)),
    ("compute-mesh", lambda c, r, s, o: compute_mesh(c, r, workers=o.workers, restart=o.restart)),
    ("build-demo", lambda c, r, s, o: build_demo(c, r)),
]
STEP_NAMES = [name for name, _ in STEPS]


def run_one(ctx: PipelineContext, name: str, sources: Sources, options: Options) -> Report:
    step = dict(STEPS)[name]
    return run_step(ctx, name, lambda c, r: step(c, r, sources, options))


@dataclass
class AllResult:
    reports: list[Report]
    failed_step: str | None
    error: str | None

    @property
    def skipped(self) -> list[tuple[str, Skip]]:
        return [(r.command, s) for r in self.reports for s in r.skipped]


def run_all(
    ctx: PipelineContext,
    sources: Sources,
    options: Options,
    on_step: Callable[[int, str], None] | None = None,
) -> AllResult:
    """STEPS を順に動かす。失敗したらそこで止める。

    最後に all のレポート（スキップの一覧つき）を書く。
    """
    reports: list[Report] = []
    failed: str | None = None
    error: str | None = None
    for number, (name, _) in enumerate(STEPS, start=1):
        if on_step:
            on_step(number, name)
        try:
            reports.append(run_one(ctx, name, sources, options))
        except Exception as e:  # どこで止まったかを出すため、すべての失敗をここで受ける
            failed, error = name, f"{type(e).__name__}: {e}"
            saved = load_report(ctx, name)
            if saved is not None:
                reports.append(_from_saved(saved))
            break
    summary = Report(command="all", region=ctx.region.id)
    summary.status = "failed" if failed else "ok"
    summary.error = f"{failed} で止まりました：{error}" if failed else None
    for r in reports:
        summary.read(f"build/reports/{r.command}.json")
        summary.warnings += [f"{r.command}: {w}" for w in r.warnings]
        summary.skipped += [
            Skip(f"{s.item}", f"{r.command}：{s.reason}", s.how_to_fill) for s in r.skipped
        ]
    summary.count("steps_done", sum(1 for r in reports if r.status == "ok"))
    summary.count("steps_total", len(STEPS))
    summary.count("skipped", len(summary.skipped))
    save_report(ctx, summary)
    return AllResult(reports=reports, failed_step=failed, error=error)


def _from_saved(data: dict[str, object]) -> Report:
    report = Report(command=str(data["command"]), region=str(data["region"]))
    report.status = "failed"
    report.error = str(data.get("error"))
    raw = data.get("skipped") or []
    report.skipped = [Skip(**s) for s in raw] if isinstance(raw, list) else []
    return report


def skipped_table(result: AllResult) -> str:
    lines = []
    for number, (command, skip) in enumerate(result.skipped, start=1):
        lines.append(
            f"{number:>2}. [{command}] {skip.item}\n"
            f"    理由：{skip.reason}\n"
            f"    埋め方：{skip.how_to_fill}"
        )
    return "\n".join(lines)


def dump(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1)
