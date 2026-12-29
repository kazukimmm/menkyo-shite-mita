from __future__ import annotations

import json
from pathlib import Path

import pytest

from rehearsal.api.schemas import RehearsalResponse
from rehearsal.settings import TRACKED_ENV_NAMES, Settings, find_repo_root
from rehearsal_pipeline.cli import main
from rehearsal_pipeline.demo import DEMO_DIR, INDEX_FILE, demo_file_name
from rehearsal_pipeline.fixtures import spec


def test_demo_files_are_up_to_date(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """make demo-results で作り直した結果が、保存してあるものと同じ（作り直し忘れを見つける）。"""
    for name in TRACKED_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    assert main(["demo-results", "--out", str(tmp_path)], settings=Settings(_env_file=None)) == 0
    saved = find_repo_root() / DEMO_DIR
    made = sorted(p.name for p in tmp_path.iterdir())
    assert made == sorted(p.name for p in saved.glob("*.json"))
    assert all("SAMPLE" in name for name in made)
    for name in made:
        assert (tmp_path / name).read_bytes() == (saved / name).read_bytes(), name


def test_demo_files_hold_api_responses_marked_as_sample() -> None:
    saved = find_repo_root() / DEMO_DIR
    index = json.loads((saved / INDEX_FILE).read_text(encoding="utf-8"))
    assert index["is_sample"] is True
    assert [i["home_id"] for i in index["items"]] == [s.home_id for s in spec.SAMPLE_REQUESTS]
    for item in index["items"]:
        assert item["file"] == demo_file_name(item["home_id"])
        document = json.loads((saved / item["file"]).read_text(encoding="utf-8"))
        assert document["is_sample"] is True
        assert "架空" in document["note"]
        response = RehearsalResponse.model_validate(document["response"])
        assert response.assumptions.uses_sample_data
        assert response.legs and all(leg.geometry for leg in response.legs)
