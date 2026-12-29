"""コマンドラインの入口：``uv run rehearsal-pipeline <コマンド>``（typer）。

データの取り込み・前処理・一括計算（どれも --region sample / kochi）：
- fetch-gtfs / validate-gtfs / fetch-osm / build-dem / fetch-municipalities
- fetch-mesh-population / extract-places / load-support-rules
- build-otp-graph / compute-mesh / build-demo
- all                 上を順に実行（失敗したら止まり、どこで止まったかを出す）
  結果は置き場（STORAGE=local なら var/storage/<地域>/raw・clean・build）。
  各コマンドのレポートは var/storage/<地域>/build/reports/<コマンド名>.json

開発用：
- status            設定の状態と、読み込んだデータの件数
- regions           使える地域の一覧
- build-fixtures    架空町（SAMPLE）のサンプルデータを作り直す
- gtfs-zip          GTFS のフォルダを zip にする
- validate-gtfs-file  GTFS の zip を gtfs-validator で検証する（エラーがあれば失敗）
- otp               OTP のグラフ作り・起動・停止
- routing-scenarios 動いている OTP から偽物の経路シナリオを作る
- expected          「車なしの1週間」の期待値（data/fixtures/expected）を作り直す
- demo-results      デモ用の結果（data/fixtures/demo）を作り直す
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Optional

import typer

from rehearsal.adapters.factory import build_adapters
from rehearsal.domain import SCOPES, RegionConfig, Scope
from rehearsal.regions import list_region_ids, load_region
from rehearsal.settings import Settings, get_settings
from rehearsal.status import api_key_status, log_startup_status

logger = logging.getLogger("rehearsal_pipeline")


def _cmd_status(settings: Settings, args: argparse.Namespace) -> int:
    """設定の状態（各部分が偽物か本物か）とデータの件数を JSON で出す。"""
    adapters = build_adapters(settings)
    report = {
        "region": {"id": adapters.region.id, "name": adapters.region.name},
        "components": {k: asdict(v) for k, v in adapters.components(settings).items()},
        "api_keys": api_key_status(settings),
        "datasets": [d.model_dump() for d in adapters.datasets()],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _cmd_regions(settings: Settings, args: argparse.Namespace) -> int:
    for region_id in list_region_ids(settings.regions_dir):
        print(region_id)
    return 0


def _cmd_build_fixtures(settings: Settings, args: argparse.Namespace) -> int:
    from rehearsal_pipeline.fixtures.build import build_fixtures

    out = Path(args.out) if args.out else settings.repo_root / "data" / "fixtures"
    for path in build_fixtures(out):
        print(f"作成：{path.relative_to(out).as_posix()}")
    return 0


def _cmd_gtfs_zip(settings: Settings, args: argparse.Namespace) -> int:
    from rehearsal_pipeline.gtfs import zip_gtfs

    print(f"作成：{zip_gtfs(Path(args.src), Path(args.out))}")
    return 0


def _cmd_validate_gtfs(settings: Settings, args: argparse.Namespace) -> int:
    from rehearsal_pipeline.gtfs import validate_gtfs

    summary = validate_gtfs(
        Path(args.feed),
        Path(args.out),
        settings.repo_root / ".cache" / "gtfs-validator",
        date=args.date,
    )
    print(f"エラー {summary.errors} 件、警告 {summary.warnings} 件、情報 {summary.infos} 件")
    for code, count in summary.error_codes.items():
        print(f"  ERROR   {code}: {count}")
    for code, count in summary.warning_codes.items():
        print(f"  WARNING {code}: {count}")
    print(f"報告：{summary.report_dir / 'report.html'}")
    return 1 if summary.errors else 0


def _otp_region(settings: Settings, args: argparse.Namespace) -> RegionConfig:
    region = (
        load_region(settings.regions_dir, args.region) if args.region else settings.load_region()
    )
    return region.scoped(getattr(args, "scope", "demo"))


def _cmd_otp(settings: Settings, args: argparse.Namespace) -> int:
    from rehearsal_pipeline import otp

    paths = otp.OtpPaths(settings.repo_root)
    if args.action == "down":
        if not otp.stop_server(paths, args.runner):
            print("止める OTP はありません")
        return 0
    region = _otp_region(settings, args)
    if args.action == "build":
        graph = otp.build_graph(paths, region, args.runner)
        print(f"グラフを作りました：{graph}（OTP {otp.OTP_VERSION}）")
    else:
        url = otp.start_server(paths, region, args.runner, args.port)
        print(f"OTP {otp.OTP_VERSION} が動いています：{url}（地域 {region.id}）")
    return 0


def _cmd_routing_scenarios(settings: Settings, args: argparse.Namespace) -> int:
    import httpx

    from rehearsal.adapters.routing import OtpRoutingEngine
    from rehearsal_pipeline.routing_scenarios import (
        REFERENCE_DAYS,
        build_scenarios,
        save_otp_responses,
        write_scenarios,
    )

    region = _otp_region(settings, args)
    if not region.is_sample:
        print("シナリオは架空の地域（is_sample）だけで作ります")
        return 1
    out = Path(args.out) if args.out else settings.repo_root / "data" / "fixtures" / "routing"
    with httpx.Client() as client:
        engine = OtpRoutingEngine(args.otp_url, client=client)
        engine.check()
        scenarios = [
            s
            for day_type, day in REFERENCE_DAYS
            for s in build_scenarios(engine, timezone=region.timezone, day=day, day_type=day_type)
        ]
    for path in write_scenarios(scenarios, out):
        print(f"作成：{path.relative_to(out.parent).as_posix()}")
    responses = out.parent / "otp_responses"
    for path in save_otp_responses(args.otp_url, responses, timezone=region.timezone):
        print(f"作成：{path.relative_to(out.parent).as_posix()}")
    return 0


def _cmd_expected(settings: Settings, args: argparse.Namespace) -> int:
    from rehearsal_pipeline.expected import EXPECTED_DIR, write_expected

    out = Path(args.out) if args.out else settings.repo_root / EXPECTED_DIR
    for path in write_expected(out):
        print(f"作成：{path.name}")
    return 0


def _cmd_demo_results(settings: Settings, args: argparse.Namespace) -> int:
    from rehearsal_pipeline.demo import DEMO_DIR, write_demo_results

    out = Path(args.out) if args.out else settings.repo_root / DEMO_DIR
    for path in write_demo_results(out):
        print(f"作成：{path.name}")
    return 0


# --- typer ---

app = typer.Typer(
    help="免許返納リハーサル：データ取り込み・前処理・一括計算",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)
_state: dict[str, Settings] = {}


def _settings() -> Settings:
    if "settings" not in _state:
        _state["settings"] = get_settings()
    return _state["settings"]


def _ns(**kwargs: object) -> argparse.Namespace:
    return argparse.Namespace(**kwargs)


RegionOpt = Annotated[
    Optional[str],  # noqa: UP045  typer は X | None を読めない版があるため
    typer.Option("--region", help="地域（sample / kochi）。空なら REGION / DATA_MODE の既定"),
]
ValidatorOpt = Annotated[
    str, typer.Option("--validator", help="GTFS の検証：auto / gtfs-validator / basic")
]
RunnerOpt = Annotated[str, typer.Option("--runner", help="OTP の動かし方：auto / docker / java")]
ScopeOpt = Annotated[
    str,
    typer.Option(
        "--scope",
        help="扱う範囲：demo（既定。デモ地域と余白）/ all（地域全体）",
    ),
]


def _scope(scope: str) -> Scope:
    if scope not in SCOPES:
        typer.echo(f"--scope は {' / '.join(SCOPES)} のどれかです（指定：{scope}）", err=True)
        raise typer.Exit(2)
    return scope


def _region_id(region: str | None) -> str:
    return region or _settings().load_region().id


def _pipeline_step(
    name: str,
    region: str | None,
    *,
    validator: str = "auto",
    runner: str = "auto",
    scope: str = "demo",
    **options: object,
) -> None:
    from rehearsal_pipeline.stages import make_context
    from rehearsal_pipeline.steps.run import Options, default_sources, run_one

    ctx = make_context(_settings(), _region_id(region), scope=_scope(scope))
    sources = default_sources(ctx, validator=validator, runner=runner)  # type: ignore[arg-type]
    try:
        report = run_one(ctx, name, sources, Options(**options))  # type: ignore[arg-type]
    except Exception as e:
        typer.echo(f"{name}：失敗しました（{type(e).__name__}）\n{e}", err=True)
        typer.echo(f"レポート：build/reports/{name}.json（地域 {ctx.region.id}）", err=True)
        raise typer.Exit(1) from e
    _print_report(report)


def _print_report(report: object) -> None:
    from rehearsal_pipeline.stages import Report

    assert isinstance(report, Report)
    typer.echo(f"{report.command}（{report.region}）：完了")
    for w in report.writes:
        typer.echo(f"  書いた：{w}")
    for k, v in report.counts.items():
        typer.echo(f"  {k}: {v}")
    for w in report.warnings:
        typer.echo(f"  注意：{w}")
    for s in report.skipped:
        typer.echo(f"  スキップ：{s.item}（{s.reason}）")
    typer.echo(f"  レポート：build/reports/{report.command}.json")


@app.command("list-feeds")
def list_feeds_cmd(
    region: RegionOpt = None,
    stops: Annotated[
        bool, typer.Option(help="バス停も取り、デモ地域の四角に入る数を数える")
    ] = True,
) -> None:
    """GTFS データリポジトリから、地域の都道府県のフィード一覧を取る（地域設定は書き換えない）。"""
    import time

    from rehearsal_pipeline.config import load_pipeline_config
    from rehearsal_pipeline.feed_catalog import list_feeds, render_table
    from rehearsal_pipeline.steps.run import default_fetcher

    settings = _settings()
    full = load_region(settings.regions_dir, _region_id(region))
    cfg = load_pipeline_config(settings.config_dir).feed_catalog
    rows = list_feeds(
        full,
        default_fetcher(),
        base_url=cfg.base_url,
        with_stops=stops,
        sleep=time.sleep,
        interval_s=cfg.request_interval_s,
    )
    names = [m.name for m in full.demo_municipalities] if stops else []
    typer.echo(render_table(rows, names))
    demo = [r for r in rows if r.runs_in_demo]
    unregistered = [r for r in demo if r.config_id is None]
    typer.echo(f"\n{len(rows)} フィード。デモ地域の四角にバス停があるもの：{len(demo)} 件")
    if unregistered:
        typer.echo(
            "デモ地域を走るのに地域設定に無いもの：" + "、".join(r.feed.key for r in unregistered)
        )


@app.command("fetch-gtfs")
def fetch_gtfs_cmd(
    region: RegionOpt = None,
    scope: ScopeOpt = "demo",
    refresh: Annotated[bool, typer.Option(help="取得済みでも取り直す")] = False,
) -> None:
    """地域設定の gtfs_feeds を取得する（URL が空・鍵が要るのに無いフィードはスキップ）。"""
    _pipeline_step("fetch-gtfs", region, scope=scope, refresh=refresh)


@app.command("fill-rail-stations")
def fill_rail_stations_cmd(
    region: RegionOpt = None,
    refresh: Annotated[bool, typer.Option(help="取得済みでも取り直す")] = False,
) -> None:
    """手で作った鉄道の時刻表の、空欄の駅の位置を国土数値情報（鉄道）で埋める。"""
    from rehearsal_pipeline.stages import make_context, run_step
    from rehearsal_pipeline.steps.rail import StationNotFoundError, fill_rail_stations
    from rehearsal_pipeline.steps.run import default_fetcher

    ctx = make_context(_settings(), _region_id(region), scope="demo")
    try:
        report = run_step(
            ctx,
            "fill-rail-stations",
            lambda c, r: fill_rail_stations(c, r, fetcher=default_fetcher(), refresh=refresh),
        )
    except StationNotFoundError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1) from e
    _print_report(report)


@app.command("validate-gtfs")
def validate_gtfs_cmd(
    region: RegionOpt = None,
    scope: ScopeOpt = "demo",
    validator: ValidatorOpt = "auto",
    strict: Annotated[
        bool, typer.Option(help="扱いを決めていない検証エラーがあれば失敗にする")
    ] = False,
) -> None:
    """取り込んだ GTFS を検証し、使うものを clean に置く。"""
    from rehearsal_pipeline.stages import load_report, make_context

    _pipeline_step("validate-gtfs", region, scope=scope, validator=validator)
    if strict:
        ctx = make_context(_settings(), _region_id(region), scope=_scope(scope))
        counts = (load_report(ctx, "validate-gtfs") or {}).get("counts", {})
        if counts.get("feeds_with_undecided_errors", 0):
            typer.echo(
                "扱いを決めていない検証エラーのフィードがあります"
                "（地域設定の on_validation_errors を決め、理由を docs/open-questions.md に書く）",
                err=True,
            )
            raise typer.Exit(1)
        typer.echo(
            f"検証：エラーのあるフィード {counts.get('feeds_with_errors', 0)} 件（扱いは決定済み）"
        )


@app.command("fetch-osm")
def fetch_osm_cmd(
    region: RegionOpt = None,
    scope: ScopeOpt = "demo",
    refresh: Annotated[bool, typer.Option(help="取得済みでも取り直す")] = False,
) -> None:
    """OSM の抽出を取り、地域の範囲に切り出す。"""
    _pipeline_step("fetch-osm", region, scope=scope, refresh=refresh)


@app.command("build-dem")
def build_dem_cmd(
    region: RegionOpt = None,
    scope: ScopeOpt = "demo",
    max_tiles: Annotated[Optional[int], typer.Option(help="取るタイルの上限")] = None,  # noqa: UP045
) -> None:
    """地理院の標高タイルを取り、GeoTIFF につなぐ。"""
    _pipeline_step("build-dem", region, scope=scope, max_tiles=max_tiles)


@app.command("fetch-municipalities")
def fetch_municipalities_cmd(
    region: RegionOpt = None,
    scope: ScopeOpt = "demo",
    refresh: Annotated[bool, typer.Option(help="取得済みでも取り直す")] = False,
) -> None:
    """行政区域（市町村の境界）を取り、市町村ごとの GeoJSON にする。"""
    _pipeline_step("fetch-municipalities", region, scope=scope, refresh=refresh)


@app.command("fetch-mesh-population")
def fetch_mesh_population_cmd(region: RegionOpt = None, scope: ScopeOpt = "demo") -> None:
    """250m メッシュと、将来推計の75歳以上人口を用意する。"""
    _pipeline_step("fetch-mesh-population", region, scope=scope)


@app.command("extract-places")
def extract_places_cmd(region: RegionOpt = None, scope: ScopeOpt = "demo") -> None:
    """行き先マスター（スーパー・薬局・医療機関・役場）を作る。"""
    _pipeline_step("extract-places", region, scope=scope)


@app.command("load-support-rules")
def load_support_rules_cmd(region: RegionOpt = None, scope: ScopeOpt = "demo") -> None:
    """返納支援の一覧を検証し、支援ルールの置き場に入れる。"""
    _pipeline_step("load-support-rules", region, scope=scope)


@app.command("build-otp-graph")
def build_otp_graph_cmd(
    region: RegionOpt = None, scope: ScopeOpt = "demo", runner: RunnerOpt = "auto"
) -> None:
    """GTFS・OSM・標高を集めて OTP のグラフを作る。"""
    _pipeline_step("build-otp-graph", region, scope=scope, runner=runner)


@app.command("compute-mesh")
def compute_mesh_cmd(
    region: RegionOpt = None,
    scope: ScopeOpt = "demo",
    workers: Annotated[Optional[int], typer.Option(help="並列数")] = None,  # noqa: UP045
    restart: Annotated[bool, typer.Option(help="途中の結果を使わず最初から")] = False,
) -> None:
    """メッシュごとに「車なしの1週間」を計算し、市町村ごとの GeoJSON を書く。"""
    _pipeline_step("compute-mesh", region, scope=scope, workers=workers, restart=restart)


@app.command("build-demo")
def build_demo_cmd(region: RegionOpt = None, scope: ScopeOpt = "demo") -> None:
    """デモ用の住所の結果を事前計算して保存する。"""
    _pipeline_step("build-demo", region, scope=scope)


@app.command("precompute-demos")
def precompute_demos_cmd(region: RegionOpt = None, scope: ScopeOpt = "demo") -> None:
    """見本の住所の結果を、画面で選べる条件の数だけ計算する（make release-data が入れる）。"""
    from rehearsal_pipeline.stages import Report, make_context, save_report
    from rehearsal_pipeline.steps.precompute import PrecomputeError, precompute_demos

    ctx = make_context(_settings(), _region_id(region), scope=_scope(scope))
    report = Report("precompute-demos", ctx.region.id)
    try:
        precompute_demos(ctx, report)
    except PrecomputeError as e:
        typer.echo(f"失敗：{e}", err=True)
        raise typer.Exit(1) from None
    save_report(ctx, report)
    _print_report(report)


@app.command("all")
def all_cmd(
    region: RegionOpt = None,
    scope: ScopeOpt = "demo",
    validator: ValidatorOpt = "auto",
    runner: RunnerOpt = "auto",
    workers: Annotated[Optional[int], typer.Option(help="compute-mesh の並列数")] = None,  # noqa: UP045
) -> None:
    """1〜9 を順に実行する。失敗したら止まり、どこで止まったかを出す。"""
    from rehearsal_pipeline.stages import make_context
    from rehearsal_pipeline.steps.run import STEPS, Options, default_sources, run_all, skipped_table

    ctx = make_context(_settings(), _region_id(region), scope=_scope(scope))
    sources = default_sources(ctx, validator=validator, runner=runner)  # type: ignore[arg-type]
    result = run_all(
        ctx,
        sources,
        Options(workers=workers),
        on_step=lambda n, name: typer.echo(f"[{n}/{len(STEPS)}] {name}"),
    )
    typer.echo("")
    if result.skipped:
        typer.echo(f"未設定のためスキップした項目（{len(result.skipped)} 件）：")
        typer.echo(skipped_table(result))
    else:
        typer.echo("スキップした項目はありません")
    typer.echo(f"\nまとめ：build/reports/all.json（地域 {ctx.region.id}）")
    if result.failed_step:
        typer.echo(f"\n{result.failed_step} で止まりました：{result.error}", err=True)
        raise typer.Exit(1)
    typer.echo("すべて完了しました")


@app.command("data-report")
def data_report_cmd(
    region: RegionOpt = None,
    scope: ScopeOpt = "demo",
    out_dir: Annotated[
        Path | None,
        typer.Option(help="書き出すフォルダ。空なら docs/（人が実行したときだけ docs を更新する）"),
    ] = None,
    check: Annotated[
        bool, typer.Option(help="必須の節がそろっているかを確かめ、欠けていれば失敗にする（CI 用）")
    ] = False,
) -> None:
    """データの健康診断：pipeline の成果物を読んで docs/data-report-<地域>.md に書く。"""
    from rehearsal_pipeline.health import (
        build_report,
        missing_sections,
        report_file_name,
        report_path,
    )
    from rehearsal_pipeline.stages import make_context

    ctx = make_context(_settings(), _region_id(region), scope=_scope(scope))
    text = build_report(ctx).render()
    if out_dir is None:
        path = ctx.repo_root / report_path(ctx.region.id)
    else:
        folder = out_dir if out_dir.is_absolute() else ctx.repo_root / out_dir
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / report_file_name(ctx.region.id)
    path.write_text(text, encoding="utf-8", newline="\n")
    shown = path.relative_to(ctx.repo_root) if path.is_relative_to(ctx.repo_root) else path
    typer.echo(f"データの健康診断（{ctx.region.id}）：{shown.as_posix()}")
    if check:
        missing = missing_sections(text)
        if missing:
            typer.echo(f"必須の節がありません：{'、'.join(missing)}", err=True)
            raise typer.Exit(1)
        typer.echo("必須の節：そろっています")
        return
    typer.echo("\n次に人がやること：")
    for todo in _todos(text):
        typer.echo(f"- {todo}")


def _todos(text: str) -> list[str]:
    _, _, tail = text.partition("## 次に人がやること")
    return [line[2:] for line in tail.splitlines() if line.startswith("- ")]


@app.command("sanity")
def sanity_cmd(
    region: RegionOpt = None,
    scope: ScopeOpt = "demo",
    strict: Annotated[bool, typer.Option(help="警告があれば失敗にする")] = False,
) -> None:
    """結果の妥当性チェック：代表地点で計算し、おかしな結果を警告する。"""
    from rehearsal_pipeline.sanity import SANITY_KEY, format_report, run_sanity
    from rehearsal_pipeline.stages import make_context

    ctx = make_context(_settings(), _region_id(region), scope=_scope(scope))
    report = run_sanity(ctx)
    typer.echo(format_report(report))
    typer.echo(f"レポート：{SANITY_KEY}（地域 {ctx.region.id}）")
    if strict and (report.findings or report.errors):
        raise typer.Exit(1)


@app.command("support-scope")
def support_scope_cmd(region: RegionOpt = None) -> None:
    """返納支援の使える地域と対象の事業者の候補を一覧にする（書き換えない）。"""
    from rehearsal_pipeline.stages import make_context
    from rehearsal_pipeline.support_scope import render_scope

    typer.echo(render_scope(make_context(_settings(), _region_id(region), scope="demo")))


@app.command("review-support")
def review_support_cmd(region: RegionOpt = None) -> None:
    """要確認の返納支援のうち、デモ地域の結果に影響するものだけを一覧にする。"""
    from rehearsal_pipeline.stages import make_context
    from rehearsal_pipeline.support_scope import render_review

    typer.echo(render_review(make_context(_settings(), _region_id(region), scope="demo")))


@app.command("perf")
def perf_cmd(
    region: RegionOpt = None,
    scope: ScopeOpt = "demo",
    base_url: Annotated[str, typer.Option(help="API の場所")] = "http://127.0.0.1:8000",
    concurrency: Annotated[int, typer.Option(help="同時に投げる数")] = 5,
    limit: Annotated[float, typer.Option(help="全部が返るまでの目安（秒）")] = 120.0,
    note: Annotated[str, typer.Option(help="docs/perf.md に添える一言")] = "",
    strict: Annotated[bool, typer.Option(help="目安を超えたら失敗にする")] = False,
) -> None:
    """API の簡単な負荷試験：同時に投げて応答時間を docs/perf.md に記録する。"""
    from datetime import datetime

    import httpx

    from rehearsal_pipeline.perf import PERF_DOC, render, run_perf, update_doc
    from rehearsal_pipeline.stages import make_context

    ctx = make_context(_settings(), _region_id(region), scope=_scope(scope))
    with httpx.Client(base_url=base_url, timeout=600) as client:
        try:
            health = client.get("/health").json()
            routing = str(health["components"]["routing"]["active"])
        except (httpx.HTTPError, KeyError, ValueError) as e:
            typer.echo(f"API に繋がりません（{type(e).__name__}）：{base_url}", err=True)
            raise typer.Exit(1) from e

        def post(path: str, body: dict[str, object]) -> int:
            return client.post(path, json=body).status_code

        result = run_perf(
            ctx, post, base_url=base_url, concurrency=concurrency, limit_seconds=limit,
            routing=routing, nonce=1 + int(datetime.now().timestamp()) % 97,
        )  # fmt: skip
    when = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    text = render(result, when=when, note=note)
    path = ctx.repo_root / PERF_DOC
    doc = path.read_text(encoding="utf-8") if path.is_file() else "# 性能の記録\n"
    path.write_text(update_doc(doc, ctx.region.id, text), encoding="utf-8", newline="\n")
    typer.echo(text)
    if strict and not result.ok:
        raise typer.Exit(1)


@app.command("wait-for")
def wait_for_cmd(
    url: Annotated[str, typer.Argument(help="答えるまで待つ URL")],
    timeout: Annotated[float, typer.Option(help="待つ上限（秒）")] = 300.0,
) -> None:
    """URL が 200 を返すまで待つ（結合テストで OTP・API・画面の起動を待つ）。"""
    import time

    import httpx

    deadline = time.monotonic() + timeout
    while True:
        try:
            if httpx.get(url, timeout=5).status_code == 200:
                typer.echo(f"応答あり：{url}")
                return
        except httpx.HTTPError:
            pass
        if time.monotonic() > deadline:
            typer.echo(f"{timeout:g} 秒待っても応答がありません：{url}", err=True)
            raise typer.Exit(1)
        time.sleep(2)


# --- 開発用（前からあるコマンド） ---


@app.command("status")
def status_cmd() -> None:
    """設定の状態とデータの件数を表示する。"""
    log_startup_status(_settings(), logger)
    raise typer.Exit(_cmd_status(_settings(), _ns()))


@app.command("regions")
def regions_cmd() -> None:
    """使える地域の一覧を表示する。"""
    raise typer.Exit(_cmd_regions(_settings(), _ns()))


@app.command("build-fixtures")
def build_fixtures_cmd(
    out: Annotated[str | None, typer.Option(help="書き出す場所")] = None,
) -> None:
    """架空町のサンプルデータを作り直す。"""
    raise typer.Exit(_cmd_build_fixtures(_settings(), _ns(out=out)))


@app.command("gtfs-zip")
def gtfs_zip_cmd(src: str, out: str) -> None:
    """GTFS のフォルダを zip にする。"""
    raise typer.Exit(_cmd_gtfs_zip(_settings(), _ns(src=src, out=out)))


@app.command("validate-gtfs-file")
def validate_gtfs_file_cmd(
    feed: str,
    out: Annotated[str, typer.Option(help="報告の置き場")] = "data/work/gtfs-validation",
    date: Annotated[Optional[str], typer.Option(help="判定に使う日")] = None,  # noqa: UP045
) -> None:
    """GTFS の zip かフォルダを gtfs-validator で検証する。"""
    raise typer.Exit(_cmd_validate_gtfs(_settings(), _ns(feed=feed, out=out, date=date)))


@app.command("otp")
def otp_cmd(
    action: str,
    region: RegionOpt = None,
    scope: ScopeOpt = "demo",
    runner: RunnerOpt = "auto",
    port: Annotated[int, typer.Option()] = 8080,
) -> None:
    """OpenTripPlanner のグラフ作り・起動・停止（action：build / up / down）。"""
    if action not in ("build", "up", "down"):
        raise typer.BadParameter("action は build / up / down")
    raise typer.Exit(
        _cmd_otp(
            _settings(),
            _ns(action=action, region=region, runner=runner, port=port, scope=_scope(scope)),
        )
    )


@app.command("routing-scenarios")
def routing_scenarios_cmd(
    otp_url: Annotated[str, typer.Option()] = "http://localhost:8080",
    region: RegionOpt = None,
    out: Annotated[Optional[str], typer.Option()] = None,  # noqa: UP045
) -> None:
    """動いている OTP から偽物の経路シナリオと応答の見本を作る。"""
    raise typer.Exit(
        _cmd_routing_scenarios(_settings(), _ns(otp_url=otp_url, region=region, out=out))
    )


@app.command("expected")
def expected_cmd(out: Annotated[Optional[str], typer.Option()] = None) -> None:  # noqa: UP045
    """架空町の見本の3軒で期待値を書き出す。"""
    raise typer.Exit(_cmd_expected(_settings(), _ns(out=out)))


@app.command("demo-results")
def demo_results_cmd(out: Annotated[Optional[str], typer.Option()] = None) -> None:  # noqa: UP045
    """架空町の見本の3軒の API の応答を、デモ用に書き出す。"""
    raise typer.Exit(_cmd_demo_results(_settings(), _ns(out=out)))


def main(argv: Sequence[str] | None = None, settings: Settings | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    if settings is not None:
        _state["settings"] = settings
    else:
        _state.pop("settings", None)
    try:
        # typer.Exit は、standalone_mode=False だと例外ではなく戻り値（終了コード）で返る
        code = app(args=list(argv) if argv is not None else None, standalone_mode=False)
    except typer.Exit as e:
        return int(e.exit_code or 0)
    except SystemExit as e:
        return int(e.code or 0)
    return code if isinstance(code, int) else 0


if __name__ == "__main__":
    raise SystemExit(main())
