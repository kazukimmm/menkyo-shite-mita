from __future__ import annotations

import json
from pathlib import Path

import pytest

from rehearsal.settings import TRACKED_ENV_NAMES, Settings
from rehearsal_pipeline.cli import app, main
from rehearsal_pipeline.health import missing_sections, report_file_name, report_path
from rehearsal_pipeline.steps.run import STEP_NAMES


@pytest.fixture
def empty_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    for name in TRACKED_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    return Settings(_env_file=None)


def test_status_runs_with_empty_env(
    empty_settings: Settings,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert main(["status"], settings=empty_settings) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["region"]["id"] == empty_settings.load_region().id
    assert all(d["count"] for d in report["datasets"])
    assert all(c["is_fake"] for c in report["components"].values())
    assert "未設定：OTP_URL（偽物で動作中）" in caplog.text


def test_regions_lists_configured_region(
    empty_settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["regions"], settings=empty_settings) == 0
    assert empty_settings.load_region().id in capsys.readouterr().out.split()


def test_data_report_check_writes_outside_docs(
    empty_settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CI 用：--out-dir に書き、docs/ は書き換えない。--check は必須の節を確かめる。"""
    region_id = empty_settings.load_region().id
    docs = empty_settings.repo_root / report_path(region_id)
    before = docs.read_bytes() if docs.exists() else None
    args = ["data-report", "--region", region_id, "--out-dir", str(tmp_path), "--check"]
    assert main(args, settings=empty_settings) == 0
    written = tmp_path / report_file_name(region_id)
    assert written.exists() and missing_sections(written.read_text(encoding="utf-8")) == []
    assert "必須の節：そろっています" in capsys.readouterr().out
    assert (docs.read_bytes() if docs.exists() else None) == before


def test_missing_sections_finds_dropped_headings() -> None:
    text = "# t\n\n## GTFS（時刻表）\n\n## 基準週\n\n## 次に人がやること\n\n- なし\n"
    assert missing_sections(text) == [
        "24時を過ぎる便",
        "公開期間中の有効期間",
        "運賃の無いフィード",
        "行き先",
        "返納支援",
        "OTP",
        "メッシュ",
        "本物のデータで使う部品",
        "未実装のコード",
    ]


def test_every_pipeline_step_has_a_command() -> None:
    assert set(STEP_NAMES) <= {c.name for c in app.registered_commands}
