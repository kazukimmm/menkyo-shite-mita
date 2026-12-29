"""「車なしの1週間」の設定（config/rehearsal.yaml）と祝日（config/holidays.yaml）の読み込み。"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import yaml

from rehearsal.domain.rehearsal import RehearsalSettings

REHEARSAL_FILE = "rehearsal.yaml"
HOLIDAYS_FILE = "holidays.yaml"


def _load(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} の中身が読めません")
    return data


def load_rehearsal_settings(config_dir: Path, **overrides: Any) -> RehearsalSettings:
    """既定値を読み、overrides で一部を差し替える。"""
    return RehearsalSettings.model_validate({**_load(config_dir / REHEARSAL_FILE), **overrides})


def load_holidays(config_dir: Path) -> frozenset[date]:
    values = _load(config_dir / HOLIDAYS_FILE).get("holidays") or []
    return frozenset(v if isinstance(v, date) else date.fromisoformat(str(v)) for v in values)
