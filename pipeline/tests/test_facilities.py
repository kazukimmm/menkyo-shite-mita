"""公民館・老人福祉センター（国土数値情報）の取り出し。名前はすべて架空（SAMPLE）。"""

from __future__ import annotations

import dataclasses
import io
import json
import zipfile
from datetime import date
from pathlib import Path

import pytest

from rehearsal.adapters.storage import LocalStorage
from rehearsal.domain import CommunityFacilities, FacilityDataset, RegionConfig
from rehearsal.regions import list_region_ids, load_region
from rehearsal.settings import TRACKED_ENV_NAMES, Settings
from rehearsal_pipeline.config import FacilitiesConfig, load_pipeline_config
from rehearsal_pipeline.sources import ExternalPlace
from rehearsal_pipeline.stages import PipelineContext, Report, make_context
from rehearsal_pipeline.steps.facilities import (
    COMMUNITY,
    SENIOR,
    assembly_category,
    facilities,
    without_duplicates,
)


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
def cfg() -> FacilitiesConfig:
    return load_pipeline_config(Path(__file__).parents[2] / "config").places.facilities


@pytest.mark.parametrize(
    ("kind", "name", "expected"),
    [
        ("4", "架空公民館", COMMUNITY),
        ("5", "架空市民会館", COMMUNITY),
        ("5", "架空コミュニティセンター", COMMUNITY),
        ("5", "架空老人憩の家", SENIOR),
        ("5", "架空高齢者ふれあいセンター", SENIOR),
        ("5", "架空集会所", None),
        ("5", "架空町民会館スポーツセンター", None),
        ("1", "架空福祉センター", None),  # 役場の分類
    ],
)
def test_category_by_kind_and_name(
    kind: str, name: str, expected: str | None, cfg: FacilitiesConfig
) -> None:
    assert assembly_category(kind, name, cfg) == expected


def test_same_place_written_twice_is_kept_once(cfg: FacilitiesConfig) -> None:
    def place(id: str, name: str, lat: float, category: str = COMMUNITY) -> ExternalPlace:
        return ExternalPlace(id, category, name, lat, 133.0)

    kept = without_duplicates(
        [
            place("a", "架空町江ノ口公民館", 33.0),
            place("b", "架空町江ノロ公民館", 33.0003),  # 表記ゆれ
            place("c", "架空町江ノ口公民館", 33.1),  # 遠い
            place("d", "架空会館", 33.0),  # 名前が違う
            place("e", "架空町江ノ口公民館", 33.0, SENIOR),  # 種類が違う
        ],
        cfg,
    )
    assert [p.source_id for p in kept] == ["a", "c", "d", "e"]


def _zip(rows: list[tuple[dict[str, str], float, float]]) -> bytes:
    features = [
        {"properties": p, "geometry": {"type": "Point", "coordinates": [lon, lat]}}
        for p, lat, lon in rows
    ]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("x/a_SAMPLE.geojson", json.dumps({"features": features}))
    return out.getvalue()


class ZipFetcher:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files
        self.requested: list[str] = []

    def get(
        self,
        url: str,
        *,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> bytes:
        self.requested.append(url)
        if url not in self.files:
            raise RuntimeError("取れない")
        return self.files[url]


def _context(settings: Settings, sample_id: str, tmp_path: Path) -> PipelineContext:
    ctx = make_context(settings, sample_id, storage=LocalStorage(tmp_path / "storage"))

    def data(url: str) -> FacilityDataset:
        return FacilityDataset(
            url=url, edition="架空", as_of=date(2026, 1, 1), license="-", attribution="架空"
        )

    source = CommunityFacilities(assembly=data("u/assembly"), welfare=data("u/welfare"))
    return dataclasses.replace(
        ctx, region=ctx.region.model_copy(update={"community_facilities": source})
    )


def test_reads_both_datasets_once(settings: Settings, sample_id: str, tmp_path: Path) -> None:
    ctx = _context(settings, sample_id, tmp_path)
    box = ctx.region.bbox
    lat, lon = (box.south + box.north) / 2, (box.west + box.east) / 2
    fetcher = ZipFetcher(
        {
            "u/assembly": _zip(
                [
                    ({"P05_001": "1", "P05_002": "4", "P05_003": "架空公民館"}, lat, lon),
                    ({"P05_001": "1", "P05_002": "4", "P05_003": "範囲外公民館"}, lat + 5, lon),
                ]
            ),
            "u/welfare": _zip(
                [
                    ({"P14_003": "1", "P14_006": "0203", "P14_008": "海山"}, lat, lon),
                    ({"P14_003": "1", "P14_006": "0101", "P14_008": "別の施設"}, lat, lon),
                ]
            ),
        }
    )
    first = facilities(ctx, Report("x", ctx.region.id), fetcher=fetcher)
    assert [(p.category, p.name) for p in first] == [
        (COMMUNITY, "架空公民館"),
        (SENIOR, "海山老人福祉センター"),
    ]
    assert all(p.source_id.startswith("ksj-") for p in first)
    # 2回目は取り置きから。ID も変わらない
    assert facilities(ctx, Report("x", ctx.region.id), fetcher=fetcher) == first
    assert fetcher.requested == ["u/assembly", "u/welfare"]


def test_missing_data_is_reported_not_fatal(
    settings: Settings, sample_id: str, tmp_path: Path
) -> None:
    ctx = _context(settings, sample_id, tmp_path)
    report = Report("x", ctx.region.id)
    assert facilities(ctx, report, fetcher=ZipFetcher({})) == []
    assert [s.item for s in report.skipped]
    assert all(s.how_to_fill for s in report.skipped)
