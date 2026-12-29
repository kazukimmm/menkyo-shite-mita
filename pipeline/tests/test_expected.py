from __future__ import annotations

from pathlib import Path

import pytest

from rehearsal.settings import TRACKED_ENV_NAMES, Settings, find_repo_root
from rehearsal_pipeline.cli import main
from rehearsal_pipeline.expected import (
    EXPECTED_DIR,
    expected_file_name,
    fixture_settings,
    sample_request,
)
from rehearsal_pipeline.fixtures import spec


def test_sample_requests_use_the_sample_homes() -> None:
    homes = {h.id: h for h in spec.HOMES}
    assert [s.home_id for s in spec.SAMPLE_REQUESTS] == [h.id for h in spec.HOMES]
    for sample in spec.SAMPLE_REQUESTS:
        request = sample_request(sample)
        assert (request.home.lat, request.home.lon) == (
            homes[sample.home_id].lat,
            homes[sample.home_id].lon,
        )
        assert "SAMPLE" in expected_file_name(sample.home_id)


def test_fixture_settings_ignore_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROUTING_ENGINE", "otp")
    monkeypatch.setenv("DATA_MODE", "real")
    s = fixture_settings()
    assert (s.routing_engine, s.data_mode) == ("fake", "fixture")


def test_expected_files_are_up_to_date(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """make expected で作り直した結果が、保存してあるものと同じ（作り直し忘れを見つける）。"""
    for name in TRACKED_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    assert main(["expected", "--out", str(tmp_path)], settings=Settings(_env_file=None)) == 0
    saved = find_repo_root() / EXPECTED_DIR
    made = sorted(p.name for p in tmp_path.iterdir())
    assert made == sorted(p.name for p in saved.glob("*_SAMPLE.json"))
    for name in made:
        assert (tmp_path / name).read_bytes() == (saved / name).read_bytes(), name
