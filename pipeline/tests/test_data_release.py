"""データの版（scripts/data_release.py）：まとめる・展開・切り替え・戻す。"""

from __future__ import annotations

import importlib.util
import json
import sys
import tarfile
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from rehearsal.data_files import (
    CLEAN_GTFS,
    FEED_STATUS_KEY,
    MESHES_KEY,
    MUNICIPALITIES_KEY,
    PLACES_KEY,
)

ROOT = Path(__file__).resolve().parents[2]
REGION = "somewhere"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "data_release", ROOT / "scripts" / "data_release.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


dr = _load()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    storage = root / "var" / "storage" / REGION
    for key in (PLACES_KEY, MUNICIPALITIES_KEY, MESHES_KEY, f"{CLEAN_GTFS}/a.zip"):
        _write(storage / key, key)
    feeds = [
        {"id": "a", "name": "A", "status": "used", "valid_to": "2027-03-31"},
        {"id": "b", "name": "B", "status": "expired", "valid_to": "2027-01-15"},
    ]
    _write(storage / FEED_STATUS_KEY, json.dumps({"feeds": feeds}))
    _write(storage / "clean/osm/big.osm.pbf", "入れない")
    _write(storage / "build/mesh/all.geojson", "mesh")
    _write(root / "infra/otp/graphs" / REGION / "graph.obj", "graph-1")
    _write(root / "infra/otp/router-config.json", "{}")
    _write_demo(root)
    return root


def _write_demo(root: Path) -> None:
    """いまのデータで計算した、見本の住所の結果。"""
    doc: dict[str, object] = {
        "release_id": None,
        "inputs": dr.input_hashes(root, REGION),
        "results": [],
    }
    path = root / "var" / "storage" / REGION / dr.STORAGE_DEMOS / "home.json"
    _write(path, json.dumps(doc))


def _pack(repo: Path, day: int) -> Path:
    archive = dr.pack(repo, REGION, repo.parent / "out", datetime(2027, 1, day, 9, 5, tzinfo=UTC))
    assert isinstance(archive, Path)
    return archive


def test_archive_has_only_what_the_containers_read(repo: Path) -> None:
    archive = _pack(repo, 5)
    with tarfile.open(archive) as tar:
        names = tar.getnames()
        manifest = json.loads(tar.extractfile("manifest.json").read())  # type: ignore[union-attr]
    base = f"storage/{REGION}"
    assert set(names) == {
        "manifest.json",
        "otp/graph.obj",
        "otp/router-config.json",
        "public/mesh/all.geojson",
        "demo/home.json",
        f"{base}/{PLACES_KEY}",
        f"{base}/{MUNICIPALITIES_KEY}",
        f"{base}/{MESHES_KEY}",
        f"{base}/{FEED_STATUS_KEY}",
        f"{base}/{CLEAN_GTFS}/a.zip",
    }
    assert manifest["name"] == "2027-01-05-0905"
    assert manifest["excluded_feeds"] == [
        {"id": "b", "name": "B", "valid_to": "2027-01-15", "reason": "expired"}
    ]
    assert {f["path"] for f in manifest["files"]} == set(names) - {"manifest.json"}


def test_install_switch_and_rollback(repo: Path, tmp_path: Path) -> None:
    releases = tmp_path / "releases"
    graph = releases / "current" / "otp" / "graph.obj"
    dr.install(_pack(repo, 5), releases)
    assert graph.read_text(encoding="utf-8") == "graph-1"
    _write(repo / "infra/otp/graphs" / REGION / "graph.obj", "graph-2")
    _write_demo(repo)
    dr.install(_pack(repo, 6), releases)
    assert graph.read_text(encoding="utf-8") == "graph-2"
    assert dr.show(releases) == "  2027-01-05-0905\n* 2027-01-06-0905"

    assert dr.rollback(releases) == "2027-01-05-0905"
    assert graph.read_text(encoding="utf-8") == "graph-1"
    with pytest.raises(dr.ReleaseError, match="前の版がありません"):
        dr.rollback(releases)
    dr.switch(releases, "2027-01-06-0905")
    assert graph.read_text(encoding="utf-8") == "graph-2"


def test_broken_archive_is_not_installed(repo: Path, tmp_path: Path) -> None:
    releases = tmp_path / "releases"
    dr.install(_pack(repo, 5), releases)
    bad = _pack(repo, 6)
    bad.write_bytes(bad.read_bytes()[:-20])
    with pytest.raises(dr.ReleaseError, match="チェックサム"):
        dr.install(bad, releases)
    with pytest.raises(dr.ReleaseError, match="もうあります"):
        dr.install(_pack(repo, 5), releases)
    assert dr.current_release(releases) == "2027-01-05-0905"
    assert [p.name for p in releases.iterdir() if p.name.startswith(".tmp-")] == []


def test_changed_file_is_found_by_the_manifest(repo: Path, tmp_path: Path) -> None:
    releases = tmp_path / "releases"
    name = dr.install(_pack(repo, 5), releases)
    assert dr.verify(releases / name) == name
    _write(releases / name / "otp" / "graph.obj", "書き換わった")
    with pytest.raises(dr.ReleaseError, match=r"graph\.obj"):
        dr.verify(releases / name)


def test_missing_outputs_stop_packing(repo: Path) -> None:
    (repo / "infra/otp/graphs" / REGION / "graph.obj").unlink()
    with pytest.raises(dr.ReleaseError, match=r"graph\.obj"):
        _pack(repo, 5)


# --- compose.prod.yml の約束 ---


def _compose() -> dict[str, dict[str, object]]:
    data = yaml.safe_load((ROOT / "compose.prod.yml").read_text(encoding="utf-8"))
    services: dict[str, dict[str, object]] = data["services"]
    return services


def test_every_service_restarts_and_is_limited() -> None:
    services = _compose()
    assert set(services) == {"proxy", "api", "otp", "healer"}
    for name, s in services.items():
        assert s["restart"] == "unless-stopped", name
        assert s["healthcheck"] and s["mem_limit"], name
        logging = s["logging"]
        assert isinstance(logging, dict) and logging["options"]["max-size"], name


def test_only_the_proxy_opens_ports_and_no_secret_reaches_a_container() -> None:
    services = _compose()
    assert [n for n, s in services.items() if "ports" in s] == ["proxy"]
    assert not any("env_file" in s for s in services.values())
    text = (ROOT / "compose.prod.yml").read_text(encoding="utf-8")
    assert "GOOGLE_MAPS" not in text  # 地図は地理院地図だけ
    assert "REINFOLIB_API_KEY" not in text and "ODPT_API_KEY" not in text


def test_demo_results_know_the_release_and_must_match_the_data(repo: Path) -> None:
    with tarfile.open(_pack(repo, 5)) as tar:
        doc = json.loads(tar.extractfile("demo/home.json").read())  # type: ignore[union-attr]
    assert doc["release_id"] == "2027-01-05-0905"

    _write(repo / "infra/otp/graphs" / REGION / "graph.obj", "作り直したグラフ")
    with pytest.raises(dr.ReleaseError, match="違うデータで計算"):
        _pack(repo, 6)
    _write_demo(repo)
    _pack(repo, 6)

    (repo / "var/storage" / REGION / dr.STORAGE_DEMOS / "home.json").unlink()
    with pytest.raises(dr.ReleaseError, match="precompute-demos"):
        _pack(repo, 7)
