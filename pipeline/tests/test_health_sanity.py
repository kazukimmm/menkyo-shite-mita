"""データの健康診断（data-report）と結果の妥当性チェック（sanity）。ネットワークは使わない。

地域名はコードに書かず、config/regions から「架空の地域」と「本物の地域」を選ぶ。
"""

from __future__ import annotations

import dataclasses
import io
import json
import re
import zipfile
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from rehearsal.adapters.factory import Adapters
from rehearsal.adapters.storage import LocalStorage
from rehearsal.core.polyline import encode_polyline
from rehearsal.data_files import PLACES_KEY
from rehearsal.domain import DatasetStatus, MeshCell, RegionConfig, SanityPoint
from rehearsal.domain.rehearsal import RehearsalResult
from rehearsal.domain.routing import (
    DepartureSearch,
    Itinerary,
    Leg,
    LegMode,
    Location,
    TimeMode,
    WalkOptions,
)
from rehearsal.ports import RoutingUnavailableError
from rehearsal.regions import list_region_ids, load_region
from rehearsal.settings import TRACKED_ENV_NAMES, Settings
from rehearsal_pipeline.config import load_pipeline_config
from rehearsal_pipeline.health import (
    MISSING,
    FeedInfo,
    HealthReport,
    build_report,
    common_week,
    extreme_color,
    inspect_feed,
    mesh_section,
)
from rehearsal_pipeline.sanity import (
    SANITY_KEY,
    check_leg,
    check_result,
    format_report,
    run_sanity,
)
from rehearsal_pipeline.sources import BasicGtfsValidator, DictTileSource, OfflineFetcher
from rehearsal_pipeline.stages import PipelineContext, Report, make_context
from rehearsal_pipeline.steps.mesh import FAILED_FILE, compute_mesh, fingerprint
from rehearsal_pipeline.steps.run import Options, Sources, run_all
from rehearsal_pipeline.steps.support_rules import SUPPORT_RULES_KEY

# --- 準備（test_pipeline_steps.py と同じ偽物） ---


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    for name in TRACKED_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    return Settings(_env_file=None)


def _regions(settings: Settings) -> list[RegionConfig]:
    return [load_region(settings.regions_dir, rid) for rid in list_region_ids(settings.regions_dir)]


@pytest.fixture
def sample_id(settings: Settings) -> str:
    return next(r.id for r in _regions(settings) if r.is_sample)


@pytest.fixture
def real_id(settings: Settings) -> str:
    return next(r.id for r in _regions(settings) if not r.is_sample)


class FakeGraphBuilder:
    name = "fake"

    def build(self, region: RegionConfig, graph_dir: Path) -> Path:
        graph = graph_dir / "graph.obj"
        graph.write_bytes(b"FAKE GRAPH")
        return graph


def _sources() -> Sources:
    return Sources(
        fetcher=OfflineFetcher(),
        validator=BasicGtfsValidator(),
        tiles=DictTileSource(),
        medical=None,
        population=None,
        builder=FakeGraphBuilder(),
    )


def _ctx(settings: Settings, region_id: str, tmp_path: Path) -> PipelineContext:
    ctx = make_context(
        settings,
        region_id,
        storage=LocalStorage(tmp_path / "storage"),
        sleep=lambda _s: None,
        graphs_dir=tmp_path / "graphs",
    )
    if ctx.region.is_sample:
        return ctx
    # 本物の地域は「道路・住所・代表地点が未設定」として確かめる（設定の中身に左右されない）
    unset = {"osm_extract_url": "", "demo_homes": [], "sanity_points": []}
    return dataclasses.replace(
        ctx,
        region=ctx.region.model_copy(update=unset),
        full_region=ctx.whole_region.model_copy(update=unset),
    )


@pytest.fixture
def sample_ctx(settings: Settings, sample_id: str, tmp_path: Path) -> PipelineContext:
    ctx = _ctx(settings, sample_id, tmp_path)
    assert run_all(ctx, _sources(), Options()).failed_step is None
    return ctx


COORD = re.compile(r"\b\d{2,3}\.\d{4,}\b")


# --- データの健康診断 ---


def test_report_on_sample_after_pipeline(sample_ctx: PipelineContext) -> None:
    report = build_report(sample_ctx)
    text = report.render()
    assert "あり（fare_attributes / fare_rules）" in text
    assert "## 基準週\n\nあり：" in text
    assert "GTFS の agency_id と紐づかない支援ルール：なし" in text
    assert "| 20 | 20 | 100% | 0 |" in text
    # 偽物の経路計算なので OTP は「未確認」とし、人がやることに入れる
    assert "未確認（経路計算が fake" in text
    assert any("OTP を起動" in t for t in report.todos)
    assert "## 次に人がやること" in text
    assert "架空 SAMPLE" in text
    # 緯度経度は書かない（CLAUDE.md ルール7）
    assert not COORD.search(text), COORD.search(text)
    # 何度作っても同じ中身
    assert build_report(sample_ctx).render() == text


def test_report_on_real_region_with_nothing(
    settings: Settings, real_id: str, tmp_path: Path
) -> None:
    ctx = _ctx(settings, real_id, tmp_path)
    report = build_report(ctx)
    text = report.render()
    assert MISSING in text
    for feed in ctx.region.gtfs_feeds:
        row = f"| {feed.name} | {feed.source} | {feed.license or '（未記入）'} | {MISSING} |"
        assert row in text
    assert report.todos[0].startswith("pipeline を動かす")
    assert any("sanity_points" in t for t in report.todos)
    assert any("fetch-mesh-population" in t for t in report.todos)
    assert "## 次に人がやること" in text
    # 未実装のコードは、人がやることとは別の欄に出す
    parts = text[text.index("## 本物のデータで使う部品") : text.index("## 未実装のコード")]
    assert "| 行き先 | CsvPlaceRepository | 実装済み | なし |" in parts
    unimplemented = text[text.index("## 未実装のコード") : text.index("## 次に人がやること")]
    assert unimplemented.split("\n", 1)[1].strip() == "なし"


def test_report_lists_support_rules_without_gtfs_agency(sample_ctx: PipelineContext) -> None:
    text = sample_ctx.store.read_bytes(SUPPORT_RULES_KEY).decode()
    sample_ctx.store.write_text(
        SUPPORT_RULES_KEY, text.replace(",sample-bus,", ",no-such-agency,", 1)
    )
    report = build_report(sample_ctx)
    rendered = report.render()
    assert "紐づかない agency_id" in rendered
    assert "no-such-agency" in rendered
    assert any("agency_ids" in t for t in report.todos)


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


BASE = {
    "agency.txt": "agency_id,agency_name\na1,A\n",
    "routes.txt": "route_id\nr1\nr2\n",
    "trips.txt": "trip_id\nt1\nt2\nt3\n",
    "calendar.txt": "service_id,start_date,end_date\nS,20270104,20270331\n",
}


def test_inspect_feed_finds_fares_and_period() -> None:
    no_fares = FeedInfo("f", "F", "使用中")
    inspect_feed(no_fares, _zip(BASE))
    assert (no_fares.routes, no_fares.trips, no_fares.agencies) == (2, 3, {"a1"})
    assert no_fares.fares == "なし（補助テーブルが必要）"
    assert str(no_fares.start) == "2027-01-04" and str(no_fares.end) == "2027-03-31"

    v2 = FeedInfo("f", "F", "使用中")
    inspect_feed(
        v2,
        _zip(
            {
                **BASE,
                "fare_products.txt": "fare_product_id,amount\np,200\n",
                "fare_leg_rules.txt": "fare_product_id\np\n",
            }
        ),
    )
    assert v2.fares == "あり（Fares v2）" and v2.has_fares


def test_common_week() -> None:
    a = FeedInfo("a", "A", "使用中")
    b = FeedInfo("b", "B", "使用中")
    inspect_feed(a, _zip(BASE))
    inspect_feed(
        b, _zip({**BASE, "calendar.txt": "service_id,start_date,end_date\nS,20270101,20270110\n"})
    )
    week = common_week([a, b])
    assert week is not None and str(week[0]) == "2027-01-04" and str(week[1]) == "2027-01-10"
    # 重なりが1週に満たない
    c = FeedInfo("c", "C", "使用中")
    inspect_feed(
        c, _zip({**BASE, "calendar.txt": "service_id,start_date,end_date\nS,20270105,20270112\n"})
    )
    assert common_week([a, c]) is None


class StubOtp:
    """OTP の代わり：徒歩区間に標高、バス区間に運賃を付けて返す。"""

    name = "otp"

    def __init__(self, *, up: bool = True) -> None:
        self.up = up
        self.calls = 0

    implemented = True

    def describe(self) -> DatasetStatus:
        return DatasetStatus(name="stub", count=None)

    def check(self) -> None:
        if not self.up:
            raise RoutingUnavailableError("down")

    def plan_transit(
        self,
        origin: Location,
        destination: Location,
        time_mode: TimeMode,
        when: datetime,
        walk_options: WalkOptions,
    ) -> list[Itinerary]:
        self.calls += 1
        geom = encode_polyline([(origin.lat, origin.lon), (destination.lat, destination.lon)])
        walk = _leg("w", LegMode.WALK, when, 300, geom).model_copy(
            update={"elevation_profile": [(0.0, 10.0), (300.0, 12.0)]}
        )
        bus = _leg("b", LegMode.BUS, when + timedelta(minutes=5), 600, geom).model_copy(
            update={"fare_yen": 200}
        )
        return [Itinerary(start_time=when, end_time=bus.end_time, legs=[walk, bus])]

    def search_departures(
        self,
        origin: Location,
        destination: Location,
        earliest: datetime,
        search_window: timedelta,
        walk_options: WalkOptions,
    ) -> DepartureSearch:
        found = self.plan_transit(origin, destination, TimeMode.DEPART, earliest, walk_options)
        return DepartureSearch(itineraries=found, none_in_window=False)

    def plan_car(self, origin: Location, destination: Location) -> Any:
        raise NotImplementedError


def test_report_asks_otp_from_sanity_points(sample_ctx: PipelineContext) -> None:
    stub = StubOtp()
    text = build_report(sample_ctx, routing=stub).render()
    assert stub.calls >= len(sample_ctx.region.sanity_points)
    assert "| 1 / 1 | 1 / 1 |" in text
    down = build_report(sample_ctx, routing=StubOtp(up=False)).render()
    assert "未確認（OTP に繋がりません）" in down


def test_mesh_failures_are_counted(sample_ctx: PipelineContext) -> None:
    cells: list[str] = []

    def flaky(ctx: PipelineContext, adapters: Adapters, cell: MeshCell) -> dict[str, Any]:
        cells.append(cell.mesh_code)
        if len(cells) == 1:
            raise ValueError("壊れたメッシュ")
        return {"status": "GREEN"}

    report = Report("compute-mesh", sample_ctx.region.id)
    compute_mesh(sample_ctx, report, restart=True, workers=1, compute=flaky)
    assert report.counts["failed"] == 1
    failed = json.loads(sample_ctx.store.read_bytes(FAILED_FILE))
    assert failed == [{"mesh_code": cells[0], "error": "ValueError"}]
    text = build_report(sample_ctx).render()
    assert "| 1 |\n" in text  # 失敗 1
    assert any("failed.json" in t for t in build_report(sample_ctx).todos)


def test_mesh_is_recomputed_when_the_places_it_uses_change(sample_ctx: PipelineContext) -> None:
    before = fingerprint(sample_ctx)
    text = sample_ctx.store.read_bytes(PLACES_KEY).decode("utf-8-sig")
    lines = text.splitlines()
    used = {e.category for e in sample_ctx.config.mesh.errands}

    def without_one(wanted: bool) -> str:
        """計算に使う種類（wanted=True）か、使わない種類の行き先を1つ減らす。"""
        i = next(
            i
            for i, x in enumerate(lines)
            if not x.startswith(("#", "id,")) and (x.split(",")[1] in used) is wanted
        )
        return "\n".join([*lines[:i], *lines[i + 1 :]]) + "\n"

    sample_ctx.store.write_text(PLACES_KEY, without_one(False))
    assert fingerprint(sample_ctx) == before
    sample_ctx.store.write_text(PLACES_KEY, without_one(True))
    assert fingerprint(sample_ctx) != before


# --- 結果の妥当性チェック ---

T0 = datetime.fromisoformat("2027-01-18T09:00:00+09:00")
# 北へ約 1,000m
GEOM_1KM = encode_polyline([(33.70, 133.25), (33.709, 133.25)])


def _leg(
    leg_id: str,
    mode: LegMode,
    start: datetime,
    seconds: float,
    geometry: str,
    distance: float = 1000,
) -> Leg:
    return Leg(
        id=leg_id,
        mode=mode,
        from_name="A",
        to_name="B",
        start_time=start,
        end_time=start + timedelta(seconds=seconds),
        distance_m=distance,
        geometry=geometry,
    )


@pytest.fixture
def cfg(settings: Settings) -> Any:
    return load_pipeline_config(settings.config_dir).sanity


def test_check_leg_walk(cfg: Any) -> None:
    ok = _leg("w", LegMode.WALK, T0, 15 * 60, GEOM_1KM)
    assert check_leg(ok, cfg, 1.0) == []
    fast = _leg("w", LegMode.WALK, T0, 60, GEOM_1KM)
    assert [k for k, _ in check_leg(fast, cfg, 1.0)] == ["walk_too_short"]
    slow = _leg("w", LegMode.WALK, T0, 3 * 3600, GEOM_1KM)
    assert [k for k, _ in check_leg(slow, cfg, 1.0)] == ["walk_too_long"]


def test_check_leg_fare_and_taxi(cfg: Any) -> None:
    bus = _leg("b", LegMode.BUS, T0, 600, GEOM_1KM)
    assert check_leg(bus.model_copy(update={"fare_yen": 200}), cfg, 1.0) == []
    assert check_leg(bus, cfg, 1.0) == []  # 運賃不明は見ない
    assert [k for k, _ in check_leg(bus.model_copy(update={"fare_yen": 0}), cfg, 1.0)] == [
        "fare_zero"
    ]
    assert [k for k, _ in check_leg(bus.model_copy(update={"fare_yen": 99999}), cfg, 1.0)] == [
        "fare_too_high"
    ]
    taxi = _leg("t", LegMode.TAXI, T0, 300, GEOM_1KM, distance=500)
    assert [k for k, _ in check_leg(taxi, cfg, 1.0)] == ["taxi_shorter_than_straight"]
    assert check_leg(taxi.model_copy(update={"distance_m": 1300}), cfg, 1.0) == []


def _sample_result(ctx: PipelineContext) -> RehearsalResult:
    from rehearsal.adapters.factory import build_adapters
    from rehearsal_pipeline.sanity import _simulate

    return _simulate(ctx, build_adapters(ctx.settings, ctx.region), ctx.region.sanity_points[0])


def test_sanity_on_sample_finds_nothing_and_flags_reversed_trips(
    sample_ctx: PipelineContext, cfg: Any
) -> None:
    report = run_sanity(sample_ctx)
    assert report.points == len(sample_ctx.region.sanity_points) > 0
    assert report.findings == [] and report.errors == []
    assert "おかしな結果は見つかりませんでした" in format_report(report)
    assert sample_ctx.store.exists(SANITY_KEY)

    # 帰りの出発を行きの到着より前にずらすと警告する
    # （架空町では帰りがタクシーになるので、行きの便を写して帰りの便を作る）
    result = _sample_result(sample_ctx)
    week = []
    for day in result.week:
        visits = []
        for v in day.visits:
            if v.outbound:
                back = v.outbound.model_copy(
                    update={"start_time": v.outbound.end_time - timedelta(minutes=30)}
                )
                v = v.model_copy(update={"return_trip": back})
            visits.append(v)
        week.append(day.model_copy(update={"visits": visits}))
    broken = result.model_copy(update={"week": week})
    kinds = {f.kind for f in check_result("p", broken, cfg, 1.0)}
    assert "return_before_outbound" in kinds


def test_sanity_skips_without_points_and_survives_errors(
    settings: Settings, real_id: str, sample_ctx: PipelineContext, tmp_path: Path
) -> None:
    empty = run_sanity(_ctx(settings, real_id, tmp_path / "real"))
    assert empty.skipped and "sanity_points" in empty.skipped

    def boom(ctx: PipelineContext, adapters: Adapters, point: SanityPoint) -> RehearsalResult:
        raise RuntimeError(f"{point.lat},{point.lon} で失敗")

    report = run_sanity(sample_ctx, compute=boom)
    assert len(report.errors) == report.points
    # 例外の文（座標入り）は出さない
    assert not COORD.search(format_report(report))


# --- 負荷試験（API は偽物の関数で置き換える） ---


def test_perf_sends_concurrent_requests_and_renders(sample_ctx: PipelineContext) -> None:
    from rehearsal_pipeline.perf import render, run_perf

    sent: list[dict[str, Any]] = []

    def post(path: str, body: dict[str, Any]) -> int:
        assert path == "/rehearsal"
        sent.append(body)
        return 200

    ticks = iter(range(100))
    result = run_perf(
        sample_ctx, post, base_url="http://api", concurrency=5, clock=lambda: float(next(ticks))
    )
    assert len(sent) == 5
    # 結果の保存に当たらないよう、歩ける距離が1件ごとに違う
    assert len({b["walk"]["max_meters"] for b in sent}) == 5
    text = render(result, when="2027-01-01 09:00")
    assert "| 同時に投げた数 | 5 |" in text and "| 200 |" in text
    assert not COORD.search(text)


def test_perf_counts_errors_and_skips_without_points(
    sample_ctx: PipelineContext,
) -> None:
    from rehearsal_pipeline.perf import render, run_perf

    def broken(path: str, body: dict[str, Any]) -> int:
        raise ConnectionError(str(body))

    result = run_perf(sample_ctx, broken, base_url="http://api", concurrency=2)
    assert not result.ok and {s.status for s in result.samples} == {"ConnectionError"}
    assert not COORD.search(render(result, when="-"))
    no_points = sample_ctx.region.model_copy(update={"sanity_points": [], "demo_homes": []})
    no_ctx = dataclasses.replace(sample_ctx, region=no_points)
    empty = run_perf(no_ctx, broken, base_url="http://api")
    assert empty.skipped and "未実施" in render(empty, when="-")


def test_perf_doc_keeps_other_sections(sample_ctx: PipelineContext) -> None:
    from rehearsal.domain.region import DemoHome
    from rehearsal_pipeline.perf import perf_points, update_doc

    doc = update_doc("# 性能の記録\n\n## メモリ\n手で書いた記録\n", "a", "## 応答時間（a）\n1回目")
    doc = update_doc(doc, "b", "## 応答時間（b）")
    doc = update_doc(doc, "a", "## 応答時間（a）\n2回目")
    assert "手で書いた記録" in doc and "## 応答時間（b）" in doc
    assert "2回目" in doc and "1回目" not in doc

    # デモ住所が先。代表地点と同じ場所は1回だけ
    first, *rest = sample_ctx.region.sanity_points
    home = DemoHome(id="demo", label="デモ", lat=first.lat, lon=first.lon)
    region = sample_ctx.region.model_copy(update={"demo_homes": [home]})
    points = perf_points(dataclasses.replace(sample_ctx, region=region))
    assert [p.id for p in points] == ["demo", *(p.id for p in rest)]


def test_report_does_not_repeat_pipeline_skips(
    settings: Settings, real_id: str, tmp_path: Path
) -> None:
    ctx = _ctx(settings, real_id, tmp_path)
    run_all(ctx, _sources(), Options())  # 本物の地域は未設定だらけ（途中で止まってもよい）
    report = build_report(ctx)
    assert not report.todos[0].startswith("pipeline を動かす")
    for feed in ctx.region.gtfs_feeds:
        assert sum(feed.name in t for t in report.todos) == 1, feed.name
    assert len(report.todos) == len(set(report.todos))
    assert sum("支援" in t and "入力する" in t for t in report.todos) <= 1
    assert sum("fetch-mesh-population" in t for t in report.todos) == 1


def test_mesh_section_reports_extreme_colors(sample_ctx: PipelineContext) -> None:
    assert extreme_color(Counter({"RED": 19, "GREEN": 1}), 0.95) == "赤"
    assert extreme_color(Counter({"RED": 18, "GREEN": 2}), 0.95) is None
    assert extreme_color(Counter(), 0.95) is None

    def all_red(ctx: PipelineContext, adapters: Adapters, cell: MeshCell) -> dict[str, Any]:
        return {"status": "RED"}

    report = Report("compute-mesh", sample_ctx.region.id)
    compute_mesh(sample_ctx, report, restart=True, workers=1, compute=all_red)
    health = HealthReport(sample_ctx.region.id, "架空", True, "fake")
    mesh_section(health, sample_ctx)
    assert "赤" in health.sections[-1].notes[0] and "100%" in health.sections[-1].notes[0]
    assert any("ほとんど赤" in t for t in health.todos)
