"""本物と同じ形式の小さなデータ（data/fixtures/real_format）で、DATA_MODE=real を最後まで動かす。

pipeline の取り込み（行政区域・メッシュ人口）→ API（/places・/rehearsal）→ メッシュ地図。
ネットワークは使わない。中身は架空町（SAMPLE）。
"""

from __future__ import annotations

import dataclasses
import io
import json
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from rehearsal.adapters.common import SUPPORT_RULES_MANUAL, SUPPORT_RULES_SAMPLE
from rehearsal.adapters.factory import Adapters, build_adapters
from rehearsal.adapters.storage import LocalStorage
from rehearsal.data_files import CLEAN_GTFS, PIPELINE_DIR, PLACES_KEY, region_key
from rehearsal.domain import MunicipalityBoundaries, RegionConfig
from rehearsal.main import create_app
from rehearsal.regions import list_region_ids, load_region
from rehearsal.settings import TRACKED_ENV_NAMES, Settings
from rehearsal_pipeline.expected import sample_request
from rehearsal_pipeline.fixtures import spec
from rehearsal_pipeline.sources import (
    RETRY_WAITS_S,
    OfflineFetcher,
    ReinfolibMedicalSource,
    ReinfolibPopulationSource,
    ReinfolibTiles,
)
from rehearsal_pipeline.stages import PipelineContext, RegionStorage, Report, make_context
from rehearsal_pipeline.steps.mesh import ALL_FILE, compute_mesh
from rehearsal_pipeline.steps.municipalities import fetch_municipalities
from rehearsal_pipeline.steps.population import fetch_mesh_population

N03_URL = "https://example.test/n03.zip"
API_URL = "https://example.test/api"
AS_OF = date(2026, 1, 1)


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    for name in TRACKED_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATA_MODE", "real")
    return Settings(_env_file=None)


def _region(settings: Settings) -> RegionConfig:
    """架空町の地域設定を、本物の地域の形（is_sample でない）にしたもの。"""
    ids = list_region_ids(settings.regions_dir)
    sample = next(r for r in (load_region(settings.regions_dir, i) for i in ids) if r.is_sample)
    return sample.model_copy(
        update={
            "id": "real-format",
            "is_sample": False,
            "mesh_municipalities": [spec.MUNICIPALITY_CODE],
            "municipality_boundaries": MunicipalityBoundaries(
                url=N03_URL, edition="架空の版", as_of=AS_OF, license="SAMPLE", attribution="架空"
            ),
        }
    )


def _real_format(settings: Settings, name: str) -> bytes:
    return (settings.repo_root / "data" / "fixtures" / "real_format" / name).read_bytes()


@pytest.fixture
def ctx(settings: Settings, tmp_path: Path) -> PipelineContext:
    ids = list_region_ids(settings.regions_dir)
    region = _region(settings)
    base = make_context(settings, ids[0], sleep=lambda _s: None, graphs_dir=tmp_path / "graphs")
    store = RegionStorage(LocalStorage(tmp_path / PIPELINE_DIR), region.id)
    return dataclasses.replace(
        base, settings=settings, region=region, full_region=region, store=store
    )


def _tiles(settings: Settings, body: bytes, sleeps: list[float] | None = None) -> ReinfolibTiles:
    return ReinfolibTiles(
        "dummy-key",
        API_URL,
        12,
        OfflineFetcher({API_URL: body}),
        interval_s=1.0,
        max_tiles=10,
        sleep=(sleeps if sleeps is not None else []).append,
    )


def _load(ctx: PipelineContext, *, with_key: bool) -> Report:
    """行政区域とメッシュ人口を取り込み、行き先を置く。戻り値はメッシュ人口のレポート。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("N03-SAMPLE.geojson", _real_format(ctx.settings, "n03_SAMPLE.geojson"))
        z.writestr("N03-SAMPLE.xml", "<x/>")
    fetch_municipalities(
        ctx,
        Report(command="fetch-municipalities", region=ctx.region.id),
        fetcher=OfflineFetcher({N03_URL: buf.getvalue()}),
    )
    body = _real_format(ctx.settings, "xkt013_SAMPLE.geojson")
    year = ctx.config.mesh_population.year
    source = ReinfolibPopulationSource(_tiles(ctx.settings, body), year) if with_key else None
    report = Report(command="fetch-mesh-population", region=ctx.region.id)
    fetch_mesh_population(ctx, report, source=source)
    ctx.store.write_bytes(PLACES_KEY, _real_format(ctx.settings, "places_SAMPLE.csv"))
    return report


def _adapters(ctx: PipelineContext, root: Path) -> Adapters:
    """API の読み込み口。経路だけは、架空町のシナリオ（OTP の代わり）を使う。"""
    storage = LocalStorage(root)
    fixtures = ctx.repo_root / "data" / "fixtures"
    # 返納支援：本物の置き場（data/manual）に、要確認の行を1つ入れた CSV を置く
    rules = (ctx.repo_root / SUPPORT_RULES_SAMPLE).read_text(encoding="utf-8")
    rules = rules.replace(",true\n", ",false\n").replace(",6000,false,,", ",6000,true,,", 1)
    storage.write_bytes(SUPPORT_RULES_MANUAL, rules.encode("utf-8"))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for path in sorted((fixtures / "gtfs").glob("*.txt")):
            z.write(path, path.name)
    feed = ctx.region.gtfs_feeds[0]
    storage.write_bytes(region_key(ctx.region.id, f"{CLEAN_GTFS}/{feed.id}.zip"), buf.getvalue())
    fake = build_adapters(ctx.settings.model_copy(update={"data_mode": "fixture", "region": None}))
    real = build_adapters(ctx.settings, ctx.region, storage=storage)
    return dataclasses.replace(real, routing=fake.routing)


def test_real_mode_api_works_on_real_format_data(ctx: PipelineContext, tmp_path: Path) -> None:
    report = _load(ctx, with_key=True)
    assert report.counts["population_unknown"] == 1  # 秘匿のメッシュ
    with TestClient(create_app(ctx.settings, _adapters(ctx, tmp_path))) as client:
        sample = spec.SAMPLE_REQUESTS[0]
        request = sample_request(sample).model_dump(mode="json")
        home = request["home"]
        places = client.get("/places", params={**home, "radius_m": 3000})
        result = client.post("/rehearsal", json=request)
        health = client.get("/health").json()

    assert places.status_code == 200, places.text
    found = places.json()["places"]
    assert len(found) == len(spec.PLACES)
    assert not any(p["is_sample"] for p in found)

    assert result.status_code == 200, result.text
    body = result.json()
    visits = [v for d in body["week"] for v in d["visits"]]
    assert any(v["status"] == "GREEN" for v in visits)
    # 町の返納支援（市町村コードは行政区域から決まる）が費用に効いている
    cost = body["week_cost"]
    assert cost["without_support"] > cost["with_support"] > 0
    notes = body["assumptions"]
    assert notes["needs_review_support_ids"]
    assert any("内容を確認中のため" in n for n in notes["notes"])
    boundary = next(d for d in notes["data_as_of"] if d["name"].startswith("行政区域"))
    assert boundary["as_of"] == AS_OF.isoformat() and boundary["version"] == "架空の版"
    # 基準週は、取り込んだ時刻表の運行日から選んでいる
    assert not any("運行日の情報なし" in n for n in notes["notes"])

    assert health["unimplemented"] == []
    parts = {p["name"]: p for p in health["real_parts"]}
    assert all(p["implemented"] for p in parts.values())
    for name in ("行政区域", "行き先", "返納支援ルール", "250m メッシュ"):
        assert parts[name]["has_data"] is True, parts[name]


def _mesh_population(ctx: PipelineContext) -> list[int | None]:
    def compute(_c: Any, _a: Any, _m: Any) -> dict[str, Any]:
        return {"status": "GREEN"}

    compute_mesh(ctx, Report(command="compute-mesh", region=ctx.region.id), compute=compute)
    features = json.loads(ctx.store.read_bytes(ALL_FILE))["features"]
    return [f["properties"]["pop_75plus"] for f in features]


def test_mesh_total_keeps_merged_people(ctx: PipelineContext) -> None:
    _load(ctx, with_key=True)
    people = _mesh_population(ctx)
    assert people.count(None) == 1
    # 秘匿の人数は合算先に入っているので、町の合計は変わらない
    assert sum(p for p in people if p is not None) == sum(map(sum, spec.MESH_POP_75PLUS))


def test_mesh_without_api_key_has_shape_but_unknown_population(ctx: PipelineContext) -> None:
    report = _load(ctx, with_key=False)
    assert any("REINFOLIB_API_KEY" in s.reason for s in report.skipped)
    people = _mesh_population(ctx)
    # 中心が町の境界に入るメッシュ全部（角の1つは、中心が境界の外）
    assert 0 < len(people) <= spec.MESH_ROWS * spec.MESH_COLS
    assert set(people) == {None}  # 0 ではなく「不明」


def test_manual_boundary_file_is_used_when_there_is_no_url(
    ctx: PipelineContext, tmp_path: Path
) -> None:
    root = tmp_path / "repo"
    manual = root / "data" / "raw" / ctx.region.id / "municipalities.geojson"
    manual.parent.mkdir(parents=True)
    manual.write_bytes(_real_format(ctx.settings, "n03_SAMPLE.geojson"))
    region = ctx.region.model_copy(update={"municipality_boundaries": None})
    ctx = dataclasses.replace(ctx, region=region, repo_root=root)
    report = Report(command="fetch-municipalities", region=region.id)
    fetch_municipalities(ctx, report, fetcher=OfflineFetcher())
    # 2つに分かれた面が1つの町になり、コードの無い面（所属未定地）は入らない
    assert report.counts["municipalities"] == 1
    town = ctx.adapters().municipalities.get(spec.MUNICIPALITY_CODE)
    assert town is not None and town.boundary["type"] == "Polygon"


def test_api_error_body_is_retried_and_never_read_as_empty(ctx: PipelineContext) -> None:
    sleeps: list[float] = []
    tiles = _tiles(ctx.settings, b'{"message": "busy"}', sleeps)
    with pytest.raises(RuntimeError, match="GeoJSON ではありません") as caught:
        list(tiles.features([ctx.region.bbox]))
    assert sleeps == list(RETRY_WAITS_S)
    assert "dummy-key" not in str(caught.value)


def test_fetched_tiles_are_reused(ctx: PipelineContext) -> None:
    fetcher = OfflineFetcher({API_URL: b'{"features": [{"properties": {}}]}'})
    for _ in range(2):
        tiles = ReinfolibTiles(
            "dummy-key",
            API_URL,
            12,
            fetcher,
            interval_s=0,
            max_tiles=10,
            sleep=ctx.sleep,
            cache=ctx.store,
        )
        assert list(tiles.features([ctx.region.bbox])) == [{"properties": {}}]
    assert len(fetcher.requested) == 1


def test_medical_facilities_are_read_from_real_property_names(ctx: PipelineContext) -> None:
    home = spec.HOMES[0]

    def feature(kind: str, name: str) -> dict[str, Any]:
        return {
            "type": "Feature",
            "properties": {"P04_001_name_ja": kind, "P04_002_ja": name},
            "geometry": {"type": "Point", "coordinates": [home.lon, home.lat]},
        }

    items = [("病院", "架空病院"), ("診療所", "架空診療所"), ("歯科診療所", "架空歯科")]
    body = json.dumps({"features": [feature(k, n) for k, n in items]}).encode()
    found = ReinfolibMedicalSource(_tiles(ctx.settings, body)).facilities(ctx.region)
    assert {(p.category, p.name) for p in found} == {
        ("hospital", "架空病院"),
        ("clinic", "架空診療所"),
    }
