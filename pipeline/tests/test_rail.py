"""手で作った鉄道の時刻表：駅の位置を埋める・取り込む・運賃表を置き場に写す。

駅と会社の名前は架空（SAMPLE）。手元に本物があれば、平日のみの列車の運行日も確かめる。
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import date
from pathlib import Path

import pytest

from rehearsal.adapters.storage import LocalStorage
from rehearsal.data_files import RAIL_FARES_KEY
from rehearsal.domain import GtfsFeed, RailFareSource, RegionConfig
from rehearsal.domain.region import RailStationSource
from rehearsal.regions import load_region
from rehearsal.rehearsal_config import load_holidays
from rehearsal.settings import TRACKED_ENV_NAMES, Settings
from rehearsal_pipeline.sources import OfflineFetcher
from rehearsal_pipeline.stages import PipelineContext, Report, make_context
from rehearsal_pipeline.steps.gtfs import RAW_GTFS, fetch_gtfs, manual_zip
from rehearsal_pipeline.steps.rail import (
    StationNotFoundError,
    fill_rail_stations,
    fill_stops,
    station_center,
)

FOLDER = "data/manual/rail_SAMPLE/gtfs"
FARES = "data/manual/rail_SAMPLE/fares_SAMPLE.csv"
OPERATORS = {"架空社": "架空鉄道株式会社", "見本社": "見本鉄道株式会社"}
STOPS = """stop_id,stop_name,stop_lat,stop_lon,x_operator
s1,架空中央,,,架空社
s2,架空境,,,架空社/見本社
s3,架空東,35.5,135.5,架空社
"""
FARE_CSV = (
    "from_station,to_station,operator,fare_adult_yen,limited_express_fee_unreserved_yen,"
    "needs_review\n架空中央,架空境,架空社,210,,0\n"
)


def station(operator: str, name: str, *line: tuple[float, float]) -> dict[str, object]:
    return {
        "type": "Feature",
        "properties": {"N02_003": "架空線", "N02_004": operator, "N02_005": name},
        "geometry": {"type": "LineString", "coordinates": [[x, y] for y, x in line]},
    }


FEATURES = [
    station("架空鉄道株式会社", "架空中央", (35.0, 135.0), (35.0, 135.002)),
    # 名前は同じでも、別の会社の駅は使わない
    station("よその鉄道", "架空中央", (30.0, 130.0), (30.0, 130.1)),
    station("架空鉄道株式会社", "架空境", (35.1, 135.1), (35.1, 135.102)),
    station("見本鉄道株式会社", "架空境", (35.1, 135.1), (35.1, 135.102)),
]


def n02_zip(features: list[dict[str, object]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        body = json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False)
        z.writestr("N02/UTF-8/N02_Station.geojson", body)
        z.writestr("N02/UTF-8/N02_RailroadSection.geojson", "{}")
    return buf.getvalue()


class OneFile:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def get(self, url: str, **_: object) -> bytes:
        return self.data


@pytest.fixture
def ctx(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> PipelineContext:
    """手で作った時刻表が1つだけの地域（リポジトリの代わりに一時フォルダー）。"""
    for name in TRACKED_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)
    region = next(
        load_region(settings.regions_dir, p.stem)
        for p in sorted(settings.regions_dir.glob("*.yaml"))
        if not load_region(settings.regions_dir, p.stem).is_sample
    )
    feed = GtfsFeed(id="rail_SAMPLE", name="架空の鉄道", source="manual", path=FOLDER, license="x")
    small: RegionConfig = region.model_copy(
        update={
            "gtfs_feeds": [feed],
            "rail_stations": RailStationSource(
                url="https://example.com/n02.zip",
                edition="SAMPLE",
                as_of=date(2026, 1, 1),
                license="x",
                attribution="x",
                feed=feed.id,
                operators=OPERATORS,
            ),
            "rail_fares": RailFareSource(path=FARES, operators={"架空社": "a", "見本社": "b"}),
        }
    )
    made = make_context(settings, region.id, scope="all")
    folder = tmp_path / FOLDER
    folder.mkdir(parents=True)
    (folder / "stops.txt").write_text(STOPS, encoding="utf-8")
    (tmp_path / FARES).write_text("\ufeff" + FARE_CSV, encoding="utf-8")
    made.region, made.repo_root = small, tmp_path
    made.store = LocalStorage(tmp_path / "store")  # type: ignore[assignment]
    return made


def test_center_of_the_line_of_the_same_company() -> None:
    assert station_center(FEATURES, ["架空鉄道株式会社"], "架空中央") == (35.0, 135.001)
    assert station_center(FEATURES, ["見本鉄道株式会社"], "架空中央") is None


def test_same_name_far_apart_is_not_guessed() -> None:
    far = [*FEATURES, station("架空鉄道株式会社", "架空中央", (36.0, 135.0), (36.0, 135.1))]
    assert station_center(far, ["架空鉄道株式会社"], "架空中央") is None


def test_fill_only_the_blanks() -> None:
    text, filled = fill_stops(STOPS, FEATURES, OPERATORS)
    assert filled == 2
    assert text.splitlines()[1:] == [
        "s1,架空中央,35.000000,135.001000,架空社",
        "s2,架空境,35.100000,135.101000,架空社/見本社",
        "s3,架空東,35.5,135.5,架空社",
    ]


def test_unmatched_station_stops_and_writes_nothing(ctx: PipelineContext) -> None:
    path = ctx.repo_path(*FOLDER.split("/"), "stops.txt")
    fetcher = OneFile(n02_zip(FEATURES[:2]))
    with pytest.raises(StationNotFoundError, match=r"1 か所.*架空境"):
        fill_rail_stations(ctx, Report("x", "x"), fetcher=fetcher)
    assert path.read_text(encoding="utf-8") == STOPS


def test_fetch_uses_the_folder_after_the_positions_are_filled(ctx: PipelineContext) -> None:
    key = f"{RAW_GTFS}/rail_SAMPLE.zip"
    before = Report("fetch-gtfs", "x")
    fetch_gtfs(ctx, before, fetcher=OfflineFetcher())
    assert "位置が空欄の停留所が 2 か所" in before.skipped[0].reason
    assert not ctx.store.exists(key)
    fill_rail_stations(ctx, Report("x", "x"), fetcher=OneFile(n02_zip(FEATURES)))
    after = Report("fetch-gtfs", "x")
    fetch_gtfs(ctx, after, fetcher=OfflineFetcher())
    assert not after.skipped and ctx.store.exists(key)
    assert after.counts["rail_fares"] == 1
    assert ctx.store.read_bytes(RAIL_FARES_KEY).decode() == FARE_CSV


def test_missing_files_are_skipped_and_old_ones_removed(
    ctx: PipelineContext, tmp_path: Path
) -> None:
    ctx.store.write_bytes(f"{RAW_GTFS}/rail_SAMPLE.zip", b"old")
    ctx.store.write_bytes(RAIL_FARES_KEY, b"old")
    # 消すのは一時フォルダーに作った2つだけ（ctx の道筋からは消さない）
    (tmp_path / FOLDER / "stops.txt").unlink()
    (tmp_path / FARES).unlink()
    report = Report("fetch-gtfs", "x")
    fetch_gtfs(ctx, report, fetcher=OfflineFetcher())
    assert len(report.skipped) == 2
    assert not ctx.store.exists(f"{RAW_GTFS}/rail_SAMPLE.zip")
    assert not ctx.store.exists(RAIL_FARES_KEY)


def test_real_weekday_trains_do_not_run_on_weekends_and_holidays() -> None:
    settings = Settings(_env_file=None)
    feeds = [
        f
        for p in settings.regions_dir.glob("*.yaml")
        for f in load_region(settings.regions_dir, p.stem).gtfs_feeds
        if f.source == "manual"
    ]
    folder = settings.repo_root / feeds[0].path
    if not (folder / "stops.txt").is_file():
        pytest.skip("手で作った鉄道のデータが手元に無い")
    data, blank = manual_zip(folder)
    assert data is not None and blank == []
    with (folder / "calendar.txt").open(encoding="utf-8-sig") as f:
        services = {r["service_id"]: r for r in csv.DictReader(f)}
    with (folder / "calendar_dates.txt").open(encoding="utf-8-sig") as f:
        changes = [(r["service_id"], r["date"], r["exception_type"]) for r in csv.DictReader(f)]
    weekend = ("saturday", "sunday")
    assert all(services["weekday"][d] == "0" for d in weekend)
    assert all(services["daily"][d] == "1" for d in weekend)
    # 平日にあたる祝日は、すべて運休にしてある
    end = date.fromisoformat(services["weekday"]["end_date"])
    expected = {
        d.strftime("%Y%m%d")
        for d in load_holidays(settings.config_dir)
        if date(2027, 1, 1) <= d <= end and d.weekday() < 5
    }
    assert {(s, k) for s, _, k in changes} == {("weekday", "2")}
    assert {d for _, d, _ in changes} == expected
