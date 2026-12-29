from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from rehearsal.settings import TRACKED_ENV_NAMES, Settings

MakeSettings = Callable[..., Settings]


@pytest.fixture
def make_settings(monkeypatch: pytest.MonkeyPatch) -> MakeSettings:
    """手元の .env や環境変数に左右されない設定を作る。"""
    for name in TRACKED_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)

    def _make(**env: Any) -> Settings:
        for key, value in env.items():
            monkeypatch.setenv(key.upper(), str(value))
        return Settings(_env_file=None)

    return _make
