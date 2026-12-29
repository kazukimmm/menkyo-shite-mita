"""住所検索（国土地理院 API はモック）とデータ置き場。ネットワークは使わない。"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from rehearsal.adapters.geocoder import GSI_ADDRESS_SEARCH_URL, GeocoderError, GsiGeocoder
from rehearsal.adapters.gtfs_calendar import load_feed_states
from rehearsal.adapters.storage import LocalStorage
from rehearsal.data_files import FEED_STATUS_KEY, feed_status_json, region_key
from rehearsal.domain import BBox, RegionConfig
from rehearsal.domain.dataset import FeedState, FeedStatus, FeedStatusFile
from rehearsal.regions import load_region
from rehearsal.settings import Settings

GSI_RESPONSE = [
    {
        "geometry": {"coordinates": [133.531, 33.559], "type": "Point"},
        "type": "Feature",
        "properties": {"addressCode": "", "title": "高知県高知市本町"},
    },
    {
        "geometry": {"coordinates": [139.767, 35.681], "type": "Point"},
        "type": "Feature",
        "properties": {"addressCode": "", "title": "東京都千代田区丸の内"},
    },
    {"geometry": None, "type": "Feature", "properties": {}},  # 形の違う候補は飛ばす
]
KOCHI = BBox(west=132.47, south=32.70, east=134.32, north=33.89)


def _client(handler: httpx.MockTransport) -> httpx.Client:
    return httpx.Client(transport=handler)


def test_gsi_geocoder_parses_and_filters_by_bbox() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=GSI_RESPONSE)

    geocoder = GsiGeocoder(_client(httpx.MockTransport(handler)), bbox=KOCHI)
    result = geocoder.search(" 本町 ")
    assert [(c.label, c.lat, c.lon) for c in result] == [("高知県高知市本町", 33.559, 133.531)]
    assert not result[0].is_sample
    assert str(seen[0].url).startswith(GSI_ADDRESS_SEARCH_URL)
    assert seen[0].url.params["q"] == "本町"

    unfiltered = GsiGeocoder(_client(httpx.MockTransport(handler)))
    assert len(unfiltered.search("本町")) == 2


def test_gsi_geocoder_empty_query_does_not_call_api() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("呼ばれてはいけない")

    assert GsiGeocoder(_client(httpx.MockTransport(handler))).search("  ") == []


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, text="busy"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"unexpected": True}),
    ],
)
def test_gsi_geocoder_errors_do_not_contain_address(response: httpx.Response) -> None:
    geocoder = GsiGeocoder(_client(httpx.MockTransport(lambda _: response)))
    with pytest.raises(GeocoderError) as info:
        geocoder.search("秘密の住所1-2-3")
    assert "秘密の住所" not in str(info.value)


def test_gsi_geocoder_network_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(GeocoderError, match="接続できません"):
        GsiGeocoder(_client(httpx.MockTransport(handler))).search("本町")


def test_local_storage_roundtrip(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    storage.write_bytes("a/b/c.json", json.dumps({"x": 1}).encode())
    assert storage.exists("a/b/c.json")
    assert json.loads(storage.read_bytes("a/b/c.json")) == {"x": 1}
    assert storage.list_keys("a") == ["a/b/c.json"]
    assert storage.list_keys("missing") == []
    with pytest.raises(FileNotFoundError, match="置き場にファイルがありません"):
        storage.read_bytes("nothing.txt")


@pytest.mark.parametrize("key", ["../outside.txt", "/etc/passwd", "a/../../b"])
def test_local_storage_rejects_escape(tmp_path: Path, key: str) -> None:
    with pytest.raises(ValueError, match="置き場の外"):
        LocalStorage(tmp_path).read_bytes(key)


@pytest.fixture
def demo_region() -> RegionConfig:
    settings = Settings(_env_file=None)
    return load_region(settings.config_dir / "regions", "sample")


def test_feed_states_come_from_the_list_the_pipeline_wrote(
    demo_region: RegionConfig, tmp_path: Path
) -> None:
    """期限切れで外した時刻表も、一覧（データの版に入るファイル）から分かる。"""
    storage = LocalStorage(tmp_path)
    region = demo_region.model_copy(update={"is_sample": False})
    assert load_feed_states(storage, region) == []  # 一覧も時刻表も無い
    status = FeedStatusFile(
        base_week_start=date(2027, 1, 18),
        base_week_end=date(2027, 1, 24),
        feeds=[
            FeedState(id="a", name="架空A（SAMPLE）", status=FeedStatus.USED),
            FeedState(id="b", name="架空B（SAMPLE）", status=FeedStatus.EXPIRED),
        ],
    )
    storage.write_bytes(
        region_key(region.id, FEED_STATUS_KEY), feed_status_json(status).encode("utf-8")
    )
    assert load_feed_states(storage, region) == status.feeds


def test_sample_feeds_are_all_used(demo_region: RegionConfig) -> None:
    feeds = load_feed_states(LocalStorage(Settings(_env_file=None).repo_root), demo_region)
    assert feeds
    assert {f.status for f in feeds} == {FeedStatus.USED}
