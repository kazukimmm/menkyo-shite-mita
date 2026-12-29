from __future__ import annotations

from pathlib import Path

import pytest

from rehearsal.regions import (
    list_region_ids,
    load_region,
    load_region_for_settings,
    resolve_region_id,
)
from rehearsal.settings import find_repo_root

REGIONS_DIR = find_repo_root() / "config" / "regions"


@pytest.mark.parametrize("region_id", list_region_ids(REGIONS_DIR))
def test_every_region_config_is_valid(region_id: str) -> None:
    region = load_region(REGIONS_DIR, region_id)
    assert region.taxi_fare.initial_fare_yen > 0
    assert region.prefecture_wide_code.endswith("000")
    assert region.gtfs_feeds


def test_at_least_one_region_exists() -> None:
    assert list_region_ids(REGIONS_DIR)


def test_unknown_region_lists_available(tmp_path: Path) -> None:
    (tmp_path / "sample.yaml").write_text("id: sample\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="sample"):
        load_region(tmp_path, "nowhere")


def test_default_region_depends_on_data_mode() -> None:
    config_dir = REGIONS_DIR.parent
    assert load_region_for_settings(None, "fixture", config_dir).is_sample
    assert not load_region_for_settings(None, "real", config_dir).is_sample
    assert resolve_region_id("other", "fixture", config_dir) == "other"


def test_kochi_config_values() -> None:
    """設定ファイル自体の検査（地域の値はここでだけ書いてよい）。"""
    kochi = load_region(REGIONS_DIR, "kochi")
    fare = kochi.taxi_fare
    assert (fare.initial_distance_m, fare.initial_fare_yen) == (1000, 650)
    assert (fare.step_distance_m, fare.step_fare_yen) == (298, 100)
    assert fare.source == "四国運輸局 公示（2026年11月30日〜）"
    assert fare.source_url.startswith("https://wwwtb.mlit.go.jp/shikoku/")
    assert fare.detour_ratio == 1.5
    assert kochi.timezone == "Asia/Tokyo"
    # デモ地域は高知市と四万十町（総務省の全国地方公共団体コードの5桁）
    assert [(m.code, m.name) for m in kochi.demo_municipalities] == [
        ("39201", "高知市"),
        ("39412", "四万十町"),
    ]
    # GTFS データリポジトリのフィードは URL とライセンス付き。公開されていない鉄道は URL が空
    for feed in kochi.gtfs_feeds:
        if feed.source == "gtfs-data-jp":
            assert feed.url.startswith("https://api.gtfs-data.jp/v2/") and feed.license
        else:
            assert feed.source in ("none", "manual") and feed.url == ""
    assert {f.id for f in kochi.gtfs_feeds if f.source == "none"} == {"jr-shikoku", "tosa-kuroshio"}
    # 鉄道は手で作った時刻表。駅の位置を埋めるデータと運賃表の設定も付ける
    manual = [f for f in kochi.gtfs_feeds if f.source == "manual"]
    assert [f.path for f in manual] == ["data/manual/rail_kochi/gtfs_rail_kochi"]
    assert kochi.rail_stations is not None and kochi.rail_stations.feed == manual[0].id
    assert kochi.rail_fares is not None
    ids = [f.id for f in kochi.gtfs_feeds]
    assert len(ids) == len(set(ids))
