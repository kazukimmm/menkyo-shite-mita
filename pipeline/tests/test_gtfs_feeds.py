"""デモ地域（--scope）・フィード一覧（list-feeds）・運賃の補助テーブル・健康診断の GTFS の節。

地域名はコードに書かず、config/regions から読む。ネットワークは使わない（OfflineFetcher）。
"""

from __future__ import annotations

import csv
import dataclasses
import io
import json
import zipfile
from datetime import date
from pathlib import Path

import pytest

from rehearsal.adapters.storage import LocalStorage
from rehearsal.data_files import CLEAN_GTFS, FEED_STATUS_KEY, read_feed_status
from rehearsal.domain import BBox, DemoMunicipality, GtfsFeed, RegionConfig
from rehearsal.regions import list_region_ids, load_region
from rehearsal.settings import TRACKED_ENV_NAMES, Settings
from rehearsal_pipeline.fares import (
    MANUAL_PREFIX,
    FareTableError,
    apply_fare_table,
    has_fares,
    parse_fare_table,
)
from rehearsal_pipeline.feed_catalog import (
    feeds_url,
    list_feeds,
    parse_feeds,
    prefecture_code,
    render_table,
)
from rehearsal_pipeline.health import (
    FeedInfo,
    HealthReport,
    after_midnight_section,
    fareless_section,
    inspect_feed,
    validity_section,
)
from rehearsal_pipeline.sources import BasicGtfsValidator, OfflineFetcher
from rehearsal_pipeline.stages import PipelineContext, Report, make_context
from rehearsal_pipeline.steps.gtfs import RAW_GTFS, validate_gtfs


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    for name in TRACKED_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    return Settings(_env_file=None)


def _regions(settings: Settings) -> list[RegionConfig]:
    return [load_region(settings.regions_dir, rid) for rid in list_region_ids(settings.regions_dir)]


@pytest.fixture
def demo_region(settings: Settings) -> RegionConfig:
    """デモ地域を持つ本物の地域（設定から選ぶ）。"""
    return next(r for r in _regions(settings) if r.demo_municipalities)


# --- 架空の GTFS（SAMPLE）。2つの町の中に停留所を置く ---

BOX_A = BBox(west=10.0, south=10.0, east=10.1, north=10.1)
BOX_B = BBox(west=11.0, south=10.0, east=11.1, north=10.1)


def gtfs_zip(*, fares: bool = False, late: bool = True, late_pickup: str = "0") -> bytes:
    """架空 SAMPLE の小さな GTFS。路線 R1（町A の S1→S2）と R2（町B の S3→S4、24 時を過ぎる便）。"""
    files = {
        "agency.txt": "agency_id,agency_name,agency_url,agency_timezone\nA1,架空バス（SAMPLE）,https://example.test,Asia/Tokyo\n",
        "stops.txt": "stop_id,stop_name,stop_lat,stop_lon\n"
        "S1,町A駅（SAMPLE）,10.05,10.05\nS2,町A病院（SAMPLE）,10.06,10.06\n"
        "S3,町B駅（SAMPLE）,10.05,11.05\nS4,町B役場（SAMPLE）,10.06,11.06\n",
        "routes.txt": "route_id,agency_id,route_short_name,route_type\nR1,A1,1,3\nR2,A1,2,3\n",
        "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,"
        "start_date,end_date\nW,1,1,1,1,1,1,1,20261201,20270301\n",
        "trips.txt": "route_id,service_id,trip_id\nR1,W,T1\nR2,W,T2\n",
        "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence,pickup_type\n"
        "T1,08:00:00,08:00:00,S1,1,0\nT1,08:10:00,08:10:00,S2,2,0\n"
        + (
            f"T2,23:50:00,23:50:00,S3,1,0\nT2,24:10:00,24:10:00,S4,2,{late_pickup}\n"
            if late
            else "T2,09:00:00,09:00:00,S3,1,0\nT2,09:10:00,09:10:00,S4,2,0\n"
        ),
    }
    if fares:
        files["fare_attributes.txt"] = (
            "fare_id,price,currency_type,payment_method,transfers\nF,200,JPY,0,0\n"
        )
        files["fare_rules.txt"] = "fare_id,route_id\nF,R1\nF,R2\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


def rows_of(data: bytes, name: str) -> list[dict[str, str]]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return list(csv.DictReader(io.StringIO(z.read(name).decode("utf-8"))))


TABLE = """# 架空 SAMPLE の補助テーブル
kind,route_id,from_stop_id,to_stop_id,fare_yen,source_url,as_of,note
flat,R1,,,200,https://example.test/fare,2026-12-22,町A 均一（SAMPLE）
section,R2,S3,S4,350,https://example.test/fare,2026-12-22,
"""


# --- 範囲（scope） ---


def test_demo_scope_uses_separate_boxes_with_margin_and_demo_feeds(
    demo_region: RegionConfig,
) -> None:
    demo = demo_region.scoped("demo")
    boxes = demo.area_boxes()
    assert len(boxes) == len(demo_region.demo_municipalities)
    for m, box in zip(demo_region.demo_municipalities, boxes, strict=True):
        # 余白の分だけ広い（地域の範囲は超えない）
        assert box.west < m.bbox.west and box.north > m.bbox.north
        assert demo_region.bbox.contains(box.south, box.west)
    # 全体を囲む四角（bbox）の中でも、どのデモ地域の四角にも入らない所は扱わない
    corners = [
        (demo.bbox.north - 1e-3, demo.bbox.west + 1e-3),
        (demo.bbox.north - 1e-3, demo.bbox.east - 1e-3),
        (demo.bbox.south + 1e-3, demo.bbox.west + 1e-3),
        (demo.bbox.south + 1e-3, demo.bbox.east - 1e-3),
    ]
    assert not all(demo.covers(lat, lon) for lat, lon in corners)
    assert {f.id for f in demo.gtfs_feeds} == {
        f.id for f in demo_region.gtfs_feeds if f.scope == "demo"
    }
    assert demo_region.scoped("all") == demo_region
    assert len(demo_region.scoped("all").gtfs_feeds) > len(demo.gtfs_feeds)


def test_region_without_demo_municipalities_uses_whole_range(settings: Settings) -> None:
    region = next(r for r in _regions(settings) if r.is_sample)
    assert region.areas("demo") == [region.bbox]


def test_context_scope_defaults_to_demo(settings: Settings, demo_region: RegionConfig) -> None:
    ctx = make_context(settings, demo_region.id, storage=LocalStorage(Path("unused")))
    assert ctx.scope == "demo"
    assert ctx.whole_region == demo_region
    assert len(ctx.region.gtfs_feeds) < len(demo_region.gtfs_feeds)


def test_demo_config_codes_and_feeds(demo_region: RegionConfig) -> None:
    """設定ファイルの検査：デモ地域の市町村コードとフィードの書き方。"""
    for m in demo_region.demo_municipalities:
        assert len(m.code) == 5 and m.code.startswith(demo_region.prefecture_wide_code[:2])
    for f in demo_region.gtfs_feeds:
        if f.source == "gtfs-data-jp":
            assert f.url.startswith("https://") and f.license and f.attribution and f.provider
            assert f.valid_from and f.valid_to and f.valid_from <= f.valid_to
        if f.source in ("none", "odpt"):
            assert f.url == "" or f.source == "odpt"


# --- フィード一覧（list-feeds） ---

BASE = "https://api.example.test/v2"


def catalog_json() -> bytes:
    body = [
        {
            "organization_id": "town-a",
            "feed_id": "bus",
            "organization_name": "町A（SAMPLE）",
            "feed_name": "町営バス",
            "feed_license": "CC BY 4.0",
            "feed_license_url": "https://creativecommons.org/licenses/by/4.0/",
            "latest_feed_start_date": "2026-12-01",
            "latest_feed_end_date": "2027-03-31",
            "feed_is_discontinued": False,
        },
        {
            "organization_id": "town-c",
            "feed_id": "bus",
            "organization_name": "町C（SAMPLE）",
            "feed_name": "町営バス",
            "feed_license": "",
            "latest_feed_start_date": "2026-12-01",
            "latest_feed_end_date": "2027-01-31",
            "feed_is_discontinued": True,
        },
    ]
    return json.dumps({"code": 200, "message": "ok", "body": body}).encode()


def stops_geojson(*points: tuple[float, float]) -> bytes:
    features = [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}}
        for lat, lon in points
    ]
    return json.dumps({"type": "FeatureCollection", "features": features}).encode()


def test_list_feeds_counts_stops_in_demo_areas(demo_region: RegionConfig) -> None:
    region = demo_region.model_copy(
        update={
            "demo_municipalities": [
                DemoMunicipality(code="99001", name="町A", bbox=BOX_A),
                DemoMunicipality(code="99002", name="町B", bbox=BOX_B),
            ],
            "gtfs_feeds": [
                GtfsFeed(
                    id="town-a-bus",
                    name="町A",
                    url=f"{BASE}/organizations/town-a/feeds/bus/files/feed.zip?rid=current",
                )
            ],
        }
    )
    catalog = parse_feeds(catalog_json())
    fetcher = OfflineFetcher(
        {
            feeds_url(BASE, prefecture_code(region)): catalog_json(),
            catalog[0].stops_url(BASE): stops_geojson((10.05, 10.05), (10.06, 11.05), (50, 50)),
            # 町C のバス停は取れない（一覧には「?」と出す）
        }
    )
    rows = list_feeds(region, fetcher, base_url=BASE)
    a, c = rows
    assert a.demo_stops == {"町A": 1, "町B": 1} and a.stops_total == 3 and a.runs_in_demo
    assert a.config_id == "town-a-bus"
    assert c.stops_total is None and not c.runs_in_demo and c.config_id is None
    table = render_table(rows, ["町A", "町B"])
    assert "| town-a/bus |" in table and "未登録" in table and "（運行終了）" in table
    assert "（不明）" in table  # ライセンスの分からないもの
    # 緯度経度は出さない（件数だけ）
    assert "10.05" not in table


def test_parse_feeds_rejects_error_response() -> None:
    with pytest.raises(RuntimeError):
        parse_feeds(json.dumps({"code": 500, "message": "error", "body": []}).encode())


# --- 運賃の補助テーブル ---


def test_parse_fare_table_checks_rows() -> None:
    rows = parse_fare_table(TABLE)
    assert [(r.kind, r.fare_yen) for r in rows] == [("flat", 200), ("section", 350)]
    assert rows[0].as_of == date(2026, 12, 22)
    assert (
        parse_fare_table(
            "# 説明だけ\nkind,route_id,from_stop_id,to_stop_id,fare_yen,source_url,as_of,note\n"
        )
        == []
    )
    header = "kind,route_id,from_stop_id,to_stop_id,fare_yen,source_url,as_of,note\n"
    for bad in (
        "zone,,,,200,https://example.test,2026-12-22,",  # kind が違う
        "section,,S1,,200,https://example.test,2026-12-22,",  # 降りる停留所が無い
        "flat,,S1,,200,https://example.test,2026-12-22,",  # 均一に停留所
        "flat,,,,二百,https://example.test,2026-12-22,",  # 円が整数でない
        "flat,,,,200,,2026-12-22,",  # 出典が無い
        "flat,,,,200,https://example.test,12/22,",  # 時点の形
    ):
        with pytest.raises(FareTableError):
            parse_fare_table(header + bad)
    with pytest.raises(FareTableError):
        parse_fare_table("kind,fare_yen\nflat,200\n")


def test_apply_fare_table_writes_flat_and_section_fares() -> None:
    applied = apply_fare_table(gtfs_zip(), parse_fare_table(TABLE))
    assert has_fares(applied.data)
    attrs = {r["fare_id"]: r["price"] for r in rows_of(applied.data, "fare_attributes.txt")}
    assert attrs == {f"{MANUAL_PREFIX}200": "200", f"{MANUAL_PREFIX}350": "350"}
    rules = rows_of(applied.data, "fare_rules.txt")
    assert {(r["route_id"], r["origin_id"], r["destination_id"]) for r in rules} == {
        ("R1", "", ""),
        ("R2", f"{MANUAL_PREFIX}S3", f"{MANUAL_PREFIX}S4"),
        ("R2", f"{MANUAL_PREFIX}S4", f"{MANUAL_PREFIX}S3"),  # 逆向きも同じ運賃
    }
    zones = {r["stop_id"]: r["zone_id"] for r in rows_of(applied.data, "stops.txt")}
    assert zones["S3"] == f"{MANUAL_PREFIX}S3" and zones["S1"] == ""
    assert applied.rules == 3 and applied.unknown_routes == [] and applied.unknown_stops == []
    # 路線を書かない均一運賃は全路線。GTFS に無い路線・停留所は飛ばして数える
    header = "kind,route_id,from_stop_id,to_stop_id,fare_yen,source_url,as_of,note\n"
    every = apply_fare_table(
        gtfs_zip(),
        parse_fare_table(
            header
            + "flat,,,,180,https://example.test,2026-12-22,\n"
            + "flat,R9,,,180,https://example.test,2026-12-22,\n"
            + "section,R2,S3,S9,300,https://example.test,2026-12-22,\n"
        ),
    )
    assert {r["route_id"] for r in rows_of(every.data, "fare_rules.txt")} == {"R1", "R2"}
    assert every.unknown_routes == ["R9"] and every.unknown_stops == ["S9"]


def _real_ctx(settings: Settings, region: RegionConfig, tmp_path: Path) -> PipelineContext:
    ctx = make_context(
        settings, region.id, storage=LocalStorage(tmp_path / "storage"), sleep=lambda _s: None
    )
    feeds = [
        GtfsFeed(
            id="nofare", name="運賃なし（SAMPLE）", url="https://example.test/a.zip", license="CC0"
        ),
        GtfsFeed(
            id="hasfare", name="運賃あり（SAMPLE）", url="https://example.test/b.zip", license="CC0"
        ),
        GtfsFeed(
            id="empty", name="表が空（SAMPLE）", url="https://example.test/c.zip", license="CC0"
        ),
    ]
    region = ctx.region.model_copy(
        update={
            "gtfs_feeds": feeds,
            "demo_municipalities": [
                DemoMunicipality(code="99001", name="町A", bbox=BOX_A),
                DemoMunicipality(code="99002", name="町B", bbox=BOX_B),
            ],
        }
    )
    repo = tmp_path / "repo"
    (repo / "data" / "manual" / "fares").mkdir(parents=True)
    (repo / "data" / "manual" / "fares" / "nofare.csv").write_text(TABLE, encoding="utf-8")
    (repo / "data" / "manual" / "fares" / "hasfare.csv").write_text(TABLE, encoding="utf-8")
    (repo / "data" / "manual" / "fares" / "empty.csv").write_text(
        "kind,route_id,from_stop_id,to_stop_id,fare_yen,source_url,as_of,note\n", encoding="utf-8"
    )
    ctx = dataclasses.replace(ctx, region=region, full_region=region, repo_root=repo)
    ctx.store.write_bytes(f"{RAW_GTFS}/nofare.zip", gtfs_zip())
    ctx.store.write_bytes(f"{RAW_GTFS}/hasfare.zip", gtfs_zip(fares=True))
    ctx.store.write_bytes(f"{RAW_GTFS}/empty.zip", gtfs_zip(late=False))
    return ctx


def test_validate_gtfs_adds_fare_table_only_to_feeds_without_fares(
    settings: Settings, demo_region: RegionConfig, tmp_path: Path
) -> None:
    ctx = _real_ctx(settings, demo_region, tmp_path)
    report = Report(command="validate-gtfs", region=ctx.region.id)
    validate_gtfs(ctx, report, validator=BasicGtfsValidator())
    nofare = ctx.store.read_bytes(f"{CLEAN_GTFS}/nofare.zip")
    assert rows_of(nofare, "fare_attributes.txt")[0]["fare_id"].startswith(MANUAL_PREFIX)
    # 元の運賃があるフィードは元のまま。表が空なら足さない（運賃不明のまま）
    hasfare = ctx.store.read_bytes(f"{CLEAN_GTFS}/hasfare.zip")
    assert rows_of(hasfare, "fare_attributes.txt") == rows_of(
        gtfs_zip(fares=True), "fare_attributes.txt"
    )
    assert not has_fares(ctx.store.read_bytes(f"{CLEAN_GTFS}/empty.zip"))
    assert report.counts["fare_table_rules:nofare"] == 3
    assert "fare_table_rules:hasfare" not in report.counts


def test_report_sections_for_late_trips_validity_and_fares(
    settings: Settings, demo_region: RegionConfig, tmp_path: Path
) -> None:
    ctx = _real_ctx(settings, demo_region, tmp_path)
    validate_gtfs(ctx, Report(command="validate-gtfs", region="x"), validator=BasicGtfsValidator())
    areas = {"町A": BOX_A, "町B": BOX_B}
    used = []
    for fid in ("nofare", "hasfare", "empty"):
        info = FeedInfo(fid, f"{fid}（SAMPLE）", "使用中")
        inspect_feed(info, ctx.store.read_bytes(f"{CLEAN_GTFS}/{fid}.zip"), areas)
        used.append(info)
    nofare, hasfare, empty = used
    assert nofare.fares_from_table and nofare.fares == "補助テーブル（data/manual/fares）"
    assert not hasfare.fares_from_table and hasfare.has_fares and not empty.has_fares
    assert (nofare.after_midnight, nofare.after_midnight_by_area) == (1, {"町A": 0, "町B": 1})
    assert nofare.after_midnight_boardable_by_area == {"町A": 0, "町B": 1}
    assert empty.after_midnight == 0

    report = HealthReport("x", "x", False, "fake")
    after_midnight_section(report, used, areas)
    validity_section(report, used, date(2027, 3, 15))
    fareless_section(report, ctx, used)
    text = report.render()
    assert "| nofare（SAMPLE） | 1 | 0（0） | 1（1） |" in text
    assert "デモ地域に 2 便あります" in text  # nofare と hasfare（empty は 24 時前）
    assert text.count("**切れる**") == 3  # 3つとも 2027-03-01 まで
    assert "| empty（SAMPLE） | data/manual/fares/empty.csv（空） | — |" in text
    assert (
        "| nofare（SAMPLE） | data/manual/fares/nofare.csv（2 行） | https://example.test/fare |"
        in text
    )
    assert any("#48" in t for t in report.todos)
    assert any("empty（SAMPLE）」に運賃が無い" in t for t in report.todos)
    assert sum("有効期間が" in t for t in report.todos) == 3

    # 降りるだけの夜行便は「乗れる便」に入らない
    dropoff = FeedInfo("d", "d", "使用中")
    inspect_feed(dropoff, gtfs_zip(late_pickup="1"), areas)
    assert dropoff.after_midnight_by_area["町B"] == 1
    assert dropoff.after_midnight_boardable_by_area["町B"] == 0


def test_expired_feeds_are_left_out_and_written_to_the_list(
    settings: Settings, demo_region: RegionConfig, tmp_path: Path
) -> None:
    ctx = _real_ctx(settings, demo_region, tmp_path)
    source = zipfile.ZipFile(io.BytesIO(gtfs_zip()))
    short = io.BytesIO()
    with zipfile.ZipFile(short, "w") as out:
        for name in source.namelist():
            if name != "feed_info.txt":
                out.writestr(name, source.read(name))
        out.writestr(
            "feed_info.txt",
            "feed_publisher_name,feed_publisher_url,feed_lang,feed_start_date,feed_end_date\n"
            "SAMPLE,https://example.com/,ja,20260401,20260930\n",
        )
    ctx.store.write_bytes(f"{RAW_GTFS}/empty.zip", short.getvalue())
    ctx.store.write_bytes(f"{CLEAN_GTFS}/empty.zip", b"old")  # 前は使っていた
    report = Report(command="validate-gtfs", region=ctx.region.id)
    validate_gtfs(ctx, report, validator=BasicGtfsValidator())
    assert not ctx.store.exists(f"{CLEAN_GTFS}/empty.zip")
    assert ctx.store.exists(f"{CLEAN_GTFS}/nofare.zip")
    status = read_feed_status(ctx.store.read_bytes(FEED_STATUS_KEY))
    assert {f.id: f.status.value for f in status.feeds} == {
        "empty": "expired",
        "hasfare": "used",
        "nofare": "used",
    }
    assert report.counts["feeds_expired"] == 1
    assert any("対象外（時刻表の期限切れ）" in w for w in report.warnings)
