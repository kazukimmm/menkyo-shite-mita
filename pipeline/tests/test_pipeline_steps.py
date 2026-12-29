"""pipeline の各コマンドを、ネットワークを使わずに動かす。

地域名はコードに書かず、config/regions から「架空の地域」と「本物の地域」を選ぶ。
外とつながる部分（取得・検証・標高タイル・医療機関・OTP）はすべて偽物を入れる。
"""

from __future__ import annotations

import csv
import dataclasses
import io
import json
import shutil
import zipfile
from pathlib import Path

import numpy as np
import pytest

from rehearsal.adapters.storage import LocalStorage
from rehearsal.adapters.support_rules import DELIVERED_COLUMNS
from rehearsal.data_files import PLACES_KEY
from rehearsal.domain import Place, RegionConfig
from rehearsal.regions import list_region_ids, load_region
from rehearsal.settings import TRACKED_ENV_NAMES, Settings
from rehearsal_pipeline.sources import (
    BasicGtfsValidator,
    DictTileSource,
    ExternalPlace,
    OfflineFetcher,
)
from rehearsal_pipeline.stages import PipelineContext, Report, make_context, run_step
from rehearsal_pipeline.steps.gtfs import fetch_gtfs
from rehearsal_pipeline.steps.mesh import ALL_FILE
from rehearsal_pipeline.steps.otp_graph import GRAPH_KEY, ROUTER_CONFIG_KEY
from rehearsal_pipeline.steps.places import (
    _read_override,
    merge_override,
    open_to_visitors,
    read_closed,
)
from rehearsal_pipeline.steps.run import STEP_NAMES, Options, Sources, run_all, run_one
from rehearsal_pipeline.steps.support_rules import (
    SUPPORT_RULES_KEY,
    SupportRulesInvalidError,
    load_support_rules,
    validate_rows,
)
from rehearsal_pipeline.tiles import decode_dem_png, encode_dem_png, mosaic_geotiff, tiles_for_bbox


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
    """OTP を動かさずに graph.obj を置く偽物。"""

    def __init__(self) -> None:
        self.built: list[Path] = []

    def build(self, region: RegionConfig, graph_dir: Path) -> Path:
        assert any(graph_dir.glob("*-gtfs.zip"))
        assert any(graph_dir.glob("*.osm.pbf"))
        assert (graph_dir / "dem.tif").is_file()
        graph = graph_dir / "graph.obj"
        graph.write_bytes(b"FAKE GRAPH")
        self.built.append(graph_dir)
        return graph


def _sources(fetcher: OfflineFetcher | None = None) -> Sources:
    return Sources(
        fetcher=fetcher or OfflineFetcher(),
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


def _files(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and "reports" not in p.parts
    }


# --- 1〜9 を架空の地域で ---


@pytest.mark.parametrize("name", STEP_NAMES)
def test_each_command_runs_on_sample_without_network(
    settings: Settings, sample_id: str, tmp_path: Path, name: str
) -> None:
    ctx = _ctx(settings, sample_id, tmp_path)
    fetcher = OfflineFetcher()
    sources = _sources(fetcher)
    # 前の段の成果物を作ってから、このコマンドを動かす
    for before in STEP_NAMES[: STEP_NAMES.index(name)]:
        run_one(ctx, before, sources, Options())
    report = run_one(ctx, name, sources, Options())
    assert report.status == "ok"
    assert report.writes, f"{name} は何も書いていません"
    assert fetcher.requested == []
    saved = json.loads(ctx.store.read_bytes(f"build/reports/{name}.json"))
    assert saved["command"] == name
    assert set(saved) >= {"reads", "writes", "counts", "warnings", "skipped", "status"}


def test_all_on_sample_writes_mesh_geojson_and_is_repeatable(
    settings: Settings, sample_id: str, tmp_path: Path
) -> None:
    ctx = _ctx(settings, sample_id, tmp_path)
    result = run_all(ctx, _sources(), Options())
    assert result.failed_step is None
    first = _files(tmp_path / "storage")

    mesh = json.loads(ctx.store.read_bytes(ALL_FILE))
    assert mesh["type"] == "FeatureCollection" and mesh["features"]
    allowed = {
        "mesh_code",
        "municipality_code",
        "municipality_name",
        "status",
        "pop_75plus",
        "is_sample",
        "taxi_fare_estimated",
        "unreachable_errands",
        "errands",
    }
    for f in mesh["features"]:
        assert set(f["properties"]) <= allowed  # 計算結果だけ（行き先・経路・住所は入れない）
        assert f["properties"]["status"] in {"GREEN", "YELLOW", "RED"}
        assert f["properties"]["is_sample"] is True
        assert f["geometry"]["type"] == "Polygon"
    places = ctx.store.read_bytes(PLACES_KEY).decode()
    assert "架空" in places

    # 2回目：同じ結果（メッシュは保存した結果を使い回す）
    again = run_all(ctx, _sources(), Options())
    assert again.failed_step is None
    assert _files(tmp_path / "storage") == first
    report = json.loads(ctx.store.read_bytes("build/reports/compute-mesh.json"))
    assert report["counts"]["computed"] == 0
    assert report["counts"]["reused"] == report["counts"]["meshes"]


def test_build_otp_graph_puts_graph_into_storage(
    settings: Settings, sample_id: str, tmp_path: Path
) -> None:
    """AWS の OTP コンテナは置き場の build/otp/ からグラフを取る。"""
    ctx = _ctx(settings, sample_id, tmp_path)
    sources = _sources()
    for name in STEP_NAMES[: STEP_NAMES.index("build-otp-graph") + 1]:
        run_one(ctx, name, sources, Options())
    assert ctx.store.read_bytes(GRAPH_KEY) == b"FAKE GRAPH"
    router = json.loads(ctx.store.read_bytes(ROUTER_CONFIG_KEY))
    assert isinstance(router, dict)


def test_all_stops_at_failing_step(settings: Settings, sample_id: str, tmp_path: Path) -> None:
    ctx = _ctx(settings, sample_id, tmp_path)

    class BrokenValidator(BasicGtfsValidator):
        def validate(self, feed_zip: bytes, work_dir: Path):  # type: ignore[no-untyped-def]
            raise RuntimeError("検証器が壊れている")

    sources = _sources()
    sources.validator = BrokenValidator()
    result = run_all(ctx, sources, Options())
    assert result.failed_step == "validate-gtfs"
    summary = json.loads(ctx.store.read_bytes("build/reports/all.json"))
    assert summary["status"] == "failed"
    assert "validate-gtfs" in summary["error"]
    assert not ctx.store.exists(ALL_FILE)


# --- 本物の地域を、鍵も URL も空のまま ---


def test_all_on_real_region_with_nothing_set_skips_and_does_not_fail(
    settings: Settings, real_id: str, tmp_path: Path
) -> None:
    ctx = _ctx(settings, real_id, tmp_path)
    # 地域設定の URL を空にした状態（鍵も URL も無い）で動かす
    # 手作業の時刻表は GitHub に入っていないので、置いてある PC でも無いことにする
    blank = [
        f.model_copy(update={"url": "", **({"path": "none_SAMPLE"} if f.path else {})})
        for f in ctx.region.gtfs_feeds
    ]
    region = ctx.region.model_copy(
        update={
            "gtfs_feeds": blank,
            "municipality_boundaries": None,
            "community_facilities": None,
        }
    )
    ctx = dataclasses.replace(ctx, region=region)
    fetcher = OfflineFetcher()
    result = run_all(ctx, _sources(fetcher), Options(max_tiles=4))
    assert result.failed_step is None, result.error
    assert fetcher.requested == []
    items = [s.item for _, s in result.skipped]
    for feed in ctx.region.gtfs_feeds:
        assert any(feed.id in item for item in items)
    assert all(s.how_to_fill for _, s in result.skipped)
    summary = json.loads(ctx.store.read_bytes("build/reports/all.json"))
    assert summary["counts"]["skipped"] == len(result.skipped)
    # 鍵の値はレポートに出さない（空なので名前だけ）
    assert "Ocp-Apim" not in json.dumps(summary, ensure_ascii=False)


def test_fetch_gtfs_skips_feed_needing_odpt_key_and_fetches_others(
    settings: Settings, real_id: str, tmp_path: Path
) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("agency.txt", "agency_id\n1\n")
    feeds = [
        {
            "id": "open",
            "name": "鍵の要らないフィード",
            "url": "https://example.test/open.zip",
            "license": "CC BY 4.0",
        },
        {
            "id": "odpt",
            "name": "鍵の要るフィード",
            "url": "https://example.test/odpt.zip",
            "source": "odpt",
            "license": "CC BY 4.0",
        },
        # ライセンスの分からないものは取りに行かない
        {"id": "nolicense", "name": "ライセンス不明", "url": "https://example.test/x.zip"},
        # どこにも公開されていないもの・ODPT の URL がまだ無いもの
        {"id": "rail", "name": "公開されていない鉄道", "source": "none"},
        {"id": "odpt-later", "name": "ODPT にだけある", "source": "odpt"},
    ]
    ctx = _ctx(settings, real_id, tmp_path)
    region = ctx.region.model_copy(
        update={
            "gtfs_feeds": [type(ctx.region.gtfs_feeds[0]).model_validate(f) for f in feeds],
            # 手で作った運賃表は GitHub に入っていない。手元にあってもなくても同じ結果にする
            "rail_fares": None,
        }
    )
    ctx = dataclasses.replace(ctx, region=region)
    fetcher = OfflineFetcher({"https://example.test/open.zip": buf.getvalue()})
    report = Report(command="fetch-gtfs", region=region.id)
    fetch_gtfs(ctx, report, fetcher=fetcher)
    assert ctx.store.exists("raw/gtfs/open.zip")
    assert not ctx.store.exists("raw/gtfs/odpt.zip")
    assert [s.reason for s in report.skipped] == [
        "ODPT_API_KEY が未設定のためスキップ",
        "ライセンスが分からないため使わない",
        "公開された GTFS が見つからないためスキップ",
        "URL が未設定のためスキップ",
    ]
    assert "ODPT の鍵" in report.skipped[-1].how_to_fill
    # 2回目は取得済みを使う（取りに行かない）
    fetch_gtfs(ctx, Report(command="fetch-gtfs", region=region.id), fetcher=fetcher)
    assert fetcher.requested == ["https://example.test/open.zip"]


# --- load-support-rules ---

HEADER = (
    "municipality_code,support_id,provider,modes,agency_ids,applies_in_municipalities,type,area_label,service_names,"
    "value_unit,value_min,value_max,needs_review,review_note,min_age,residence_required,"
    "needs_driving_history_certificate,other_conditions,how_to_apply,source_url,as_of,is_sample"
)
GOOD = "{code},{sid},テスト市,bus,,,half_fare,,,percent,50,50,false,,65,true,true,,,https://example.test/r,2026-12-01,false"


def _load(ctx: PipelineContext, tmp_path: Path, text: str) -> Report:
    path = tmp_path / "rules.csv"
    path.write_text(text, encoding="utf-8")
    return run_step(ctx, "load-support-rules", lambda c, r: load_support_rules(c, r, csv_path=path))


def test_load_support_rules_lists_every_mistake_with_line_numbers(
    settings: Settings, real_id: str, tmp_path: Path
) -> None:
    ctx = _ctx(settings, real_id, tmp_path)
    lines = [
        "# コメント行",
        HEADER,
        GOOD.format(code="39201", sid="ok-1"),  # 3 行目：正しい
        GOOD.format(code="3920", sid="bad-code"),  # 4：市町村コード
        GOOD.format(code="39201", sid="ok-1"),  # 5：重複
        GOOD.format(code="39201", sid="no-source").replace("https://example.test/r", ""),  # 6
        GOOD.format(code="39201", sid="bad-date").replace("2026-12-01", "令和8年"),  # 7
        GOOD.format(code="39201", sid="bad-bool").replace("false,,65", "たぶん,,65"),  # 8
        GOOD.format(code="39201", sid="bad-num").replace("percent,50", "percent,半分"),  # 9
        GOOD.format(code="39201", sid="bad-type").replace("half_fare", "free_ride"),  # 10
        GOOD.format(code="39201", sid="sample")
        .replace(",false\n", ",true")
        .rstrip("e")
        .rsplit(",", 1)[0]
        + ",true",  # 11：架空の印
        GOOD.format(code="39201", sid="bad-area").replace("bus,,,", "bus,,上町,"),  # 12
    ]
    with pytest.raises(SupportRulesInvalidError) as caught:
        _load(ctx, tmp_path, "\n".join(lines) + "\n")
    problems = caught.value.problems
    joined = "\n".join(problems)
    for line, word in [
        (4, "municipality_code"),
        (5, "重複"),
        (6, "source_url"),
        (7, "as_of"),
        (8, "needs_review"),
        (9, "value_min"),
        (10, "type"),
        (11, "is_sample"),
        (12, "applies_in_municipalities"),
    ]:
        assert any(p.startswith(f"{line} 行目") and word in p for p in problems), (line, joined)
    assert not any(p.startswith("3 行目") for p in problems)
    saved = json.loads(ctx.store.read_bytes("build/reports/load-support-rules.json"))
    assert saved["status"] == "failed"
    assert len([w for w in saved["warnings"] if "行目" in w]) == len(problems)
    assert not ctx.store.exists(SUPPORT_RULES_KEY)


def test_load_support_rules_reports_missing_columns(
    settings: Settings, real_id: str, tmp_path: Path
) -> None:
    ctx = _ctx(settings, real_id, tmp_path)
    header = HEADER.replace(",source_url,as_of", "")
    with pytest.raises(SupportRulesInvalidError) as caught:
        _load(ctx, tmp_path, header + "\n")
    assert "source_url" in caught.value.problems[0] and "as_of" in caught.value.problems[0]


def test_load_support_rules_writes_normalised_csv(
    settings: Settings, real_id: str, tmp_path: Path
) -> None:
    ctx = _ctx(settings, real_id, tmp_path)
    text = "\n".join(
        [HEADER, GOOD.format(code="39202", sid="b"), GOOD.format(code="39201", sid="a")]
    )
    report = _load(ctx, tmp_path, text + "\n")
    assert report.counts["rows_ok"] == 2 and report.counts["municipalities"] == 2
    out = ctx.store.read_bytes(SUPPORT_RULES_KEY).decode().splitlines()
    assert out[0] == HEADER
    assert out[1].startswith("39201,a")


DELIVERED_HEADER = ",".join(DELIVERED_COLUMNS)


def test_load_support_rules_reads_transcription_format(
    settings: Settings, real_id: str, tmp_path: Path
) -> None:
    """書き起こしの列の形（gtfs_agency_ids・documents・limits）を読み、いつもの形に直して書く。"""
    ctx = _ctx(settings, real_id, tmp_path)
    rows = [
        "c-bus,00001,町,町,community_bus|rail,町バス,,00001|00002,half_fare,50,50,percent,65,true,"
        "証明書,役場で申請,3年間,https://example.test/a,2026-07-01,false,",
        "fee,00001,町,町,none,手数料,,,fee_subsidy,1150,1150,yen,,true,証明書,役場,,"
        "https://example.test/b https://example.test/c,2026-07-01,true,原本で確認",
        "voucher,00001,町,町,taxi,券,,,annual_voucher,6000,12000,yen_per_year,65,true,,"
        "郵送,,https://example.test/d,2026-07-01,false,",
    ]
    report = _load(ctx, tmp_path, "\n".join([DELIVERED_HEADER, *rows]) + "\n")
    assert report.counts["rows_ok"] == 3 and report.counts["needs_review"] == 1
    out = list(csv.DictReader(io.StringIO(ctx.store.read_bytes(SUPPORT_RULES_KEY).decode())))
    by_id = {r["support_id"]: r for r in out}
    assert by_id["c-bus"]["modes"] == "bus|train"
    assert by_id["c-bus"]["other_conditions"] == "3年間。必要な書類：証明書"
    assert by_id["c-bus"]["applies_in_municipalities"] == "00001|00002"
    assert by_id["fee"]["modes"] == "other"
    assert by_id["voucher"]["value_unit"] == "yen"
    assert all(r["is_sample"] == "false" for r in out)


def test_manual_support_rules_file_is_valid() -> None:
    """data/manual/support_rules.csv（人が書き起こした本物の一覧）に入力ミスが無い。"""
    path = Path(__file__).resolve().parents[2] / "data" / "manual" / "support_rules.csv"
    rows, problems = validate_rows(path.read_text(encoding="utf-8-sig"), expect_sample=False)
    assert problems == []
    assert all(r["source_url"].startswith("https://") and r["as_of"] for r in rows)


# --- 部品 ---


def test_dem_png_round_trip_and_mosaic(tmp_path: Path) -> None:
    import rasterio

    heights = np.full((256, 256), 12.34)
    heights[0, 0] = np.nan  # 値なし
    decoded = decode_dem_png(encode_dem_png(heights))
    assert decoded[10, 10] == pytest.approx(12.34, abs=0.01)
    assert decoded[0, 0] < -9000
    z = 14
    from rehearsal.domain.region import BBox

    tiles = tiles_for_bbox(BBox(west=135.0, south=35.0, east=135.05, north=35.03), z)
    assert 1 < len(tiles) < 10
    data = mosaic_geotiff({t: decoded for t in tiles}, z)
    path = tmp_path / "dem.tif"
    path.write_bytes(data)
    with rasterio.open(path) as src:
        assert src.crs.to_epsg() == 4326
        band = src.read(1)
        assert np.nanmax(band[band > -9000]) == pytest.approx(12.34, abs=0.05)


def test_dem_is_written_per_area_and_all_are_given_to_otp(
    settings: Settings, sample_id: str, tmp_path: Path
) -> None:
    """離れた範囲は GeoTIFF を分け、build-config.json に全部並べる。足りないタイルだけ取る。"""
    from rehearsal.domain.region import BBox, DemoMunicipality
    from rehearsal_pipeline import otp
    from rehearsal_pipeline.sources import CachedHttpTileSource
    from rehearsal_pipeline.steps.dem import build_dem

    ctx = _ctx(settings, sample_id, tmp_path)
    boxes = [
        BBox(west=135.0, south=35.0, east=135.01, north=35.01),
        BBox(west=136.0, south=35.0, east=136.01, north=35.01),
    ]
    towns = [DemoMunicipality(code=f"0000{i}", name="架空", bbox=b) for i, b in enumerate(boxes)]
    region = ctx.region.model_copy(
        update={
            "is_sample": False,
            "bbox": BBox.union(boxes),
            "demo_municipalities": towns,
            "demo_margin_km": 0,
        }
    )
    ctx = dataclasses.replace(ctx, region=region.scoped("demo"))
    png = encode_dem_png(np.full((256, 256), 10.0))

    class Fetcher:
        def __init__(self, stop_after: int | None) -> None:
            self.calls = 0
            self.stop_after = stop_after

        def get(
            self,
            url: str,
            *,
            params: dict[str, str] | None = None,
            headers: dict[str, str] | None = None,
        ) -> bytes:
            if self.calls == self.stop_after:
                raise ConnectionError("途中で切れた")
            self.calls += 1
            return png

    def source(fetcher: Fetcher) -> CachedHttpTileSource:
        return CachedHttpTileSource(
            "{z}/{x}/{y}", ctx.store, fetcher, interval_s=1, sleep=lambda _s: None
        )

    total = len({t for b in ctx.region.area_boxes() for t in tiles_for_bbox(b, 14)})
    with pytest.raises(ConnectionError):
        build_dem(ctx, Report("build-dem", ctx.region.id), tiles=source(Fetcher(1)))
    resumed = Fetcher(None)
    build_dem(ctx, Report("build-dem", ctx.region.id), tiles=source(resumed))
    assert resumed.calls == total - 1

    keys = sorted(ctx.store.list_keys("clean/dem"))
    assert keys == ["clean/dem/dem-2.tif", "clean/dem/dem.tif"]

    graph_dir = tmp_path / "g"
    graph_dir.mkdir()
    shutil.copyfile(
        settings.repo_root / "infra" / "otp" / "build-config.json", graph_dir / "build-config.json"
    )
    for key in keys:
        (graph_dir / key.rsplit("/", 1)[-1]).write_bytes(ctx.store.read_bytes(key))
    otp.write_dem_sources(graph_dir)
    config = json.loads((graph_dir / "build-config.json").read_text("utf-8"))
    assert [d["source"] for d in config["dem"]] == ["dem-2.tif", "dem.tif"]


def test_manual_places_are_valid_and_do_not_list_closed_shops() -> None:
    """人が作った行き先の表と、外す店の表に入力ミスが無い。"""
    manual = Path(__file__).resolve().parents[2] / "data" / "manual"
    places = _read_override("places", (manual / "places_override.csv").read_text("utf-8-sig"))
    closed = read_closed("closed", (manual / "places_closed.csv").read_text("utf-8-sig"))
    ids = [p.id for p in places]
    assert places and closed
    assert len(set(ids)) == len(ids)
    assert not set(ids) & closed
    assert not any(p.is_sample for p in places)
    assert all(p.source for p in places)


def test_infirmaries_are_not_listed_as_places_to_visit() -> None:
    def named(name: str, category: str = "clinic") -> bool:
        return open_to_visitors(ExternalPlace("x", category, name, 0.0, 0.0))

    assert not named("特別養護老人ホーム架空荘医務室")
    assert not named("特別養護老人ホーム架空")
    assert named("架空診療所")
    assert named("老人ホーム前薬局", "pharmacy")


def test_read_closed_rejects_row_without_id() -> None:
    assert read_closed("x", "id,name\na,b\n,\n") == {"a"}
    with pytest.raises(ValueError, match="2 行目"):
        read_closed("x", "id,name\n,b\n")


def test_merge_override_replaces_nearby_same_category_and_adds_others() -> None:
    def place(pid: str, category: str, lat: float, lon: float) -> Place:
        return Place.model_validate(
            {
                "id": pid,
                "category": category,
                "name": pid,
                "lat": lat,
                "lon": lon,
                "municipality_code": "99999",
                "default_stay_minutes": 30,
                "open_windows": None,
                "source": "SAMPLE",
                "is_sample": True,
            }
        )

    base = [
        place("osm-1", "supermarket", 35.0, 135.0),
        place("osm-2", "pharmacy", 35.0, 135.0),
    ]
    override = [
        place("manual-a", "supermarket", 35.0002, 135.0),  # 約22m：置き換え
        place("manual-b", "pharmacy", 35.01, 135.0),  # 約1.1km：足す
    ]
    places, replaced, added = merge_override(base, override, radius_m=50)
    assert (replaced, added) == (1, 1)
    assert [p.id for p in places] == ["manual-a", "osm-2", "manual-b"]
    # 同じ敷地に同じ種類が2つあるときは、id の同じものを直す（近い別のものと取り違えない）
    twins = [place("x", "pharmacy", 35.0, 135.0), place("y", "pharmacy", 35.0, 135.0)]
    fixed = place("y", "pharmacy", 35.0, 135.0).model_copy(update={"name": "直した名前"})
    places, replaced, _ = merge_override(twins, [fixed], radius_m=50)
    assert replaced == 1
    assert [p.name for p in places] == ["x", "直した名前"]
