"""固まったコンテナの見張り（deploy/healer/heal.py）：いつ・どれを再起動するか。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

PATH = Path(__file__).resolve().parents[2] / "deploy" / "healer" / "heal.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("heal", PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


heal = _load()


def _seen(**states: str) -> list[Any]:
    parsed: list[Any] = heal.parse(
        {
            "Id": f"id-{service}",
            "Labels": {"com.docker.compose.service": service},
            "Status": f"Up 5 minutes ({state})",
        }
        for service, state in states.items()
    )
    return parsed


def _services(watcher: Any, **states: str) -> list[str]:
    return [c.service for c in watcher.to_restart(_seen(**states))]


def test_restarts_only_after_three_times_in_a_row() -> None:
    w = heal.Watcher()
    states = [_services(w, api="unhealthy", otp="healthy") for _ in range(4)]
    assert states == [[], [], ["api"], []]


def test_recovery_resets_the_count() -> None:
    w = heal.Watcher()
    for state in ("unhealthy", "unhealthy", "healthy", "unhealthy", "unhealthy"):
        assert _services(w, proxy=state) == []
    assert _services(w, proxy="unhealthy") == ["proxy"]


def test_otp_is_fixed_before_api() -> None:
    w = heal.Watcher()
    for _ in range(2):
        assert _services(w, api="unhealthy", otp="unhealthy") == []
    assert _services(w, api="unhealthy", otp="unhealthy") == ["otp"]
    # otp が起動している間は、api に触らない。otp が戻っても api がだめなままなら直す
    assert _services(w, api="unhealthy", otp="health: starting") == []
    after = [_services(w, api="unhealthy", otp="healthy") for _ in range(3)]
    assert after == [[], [], ["api"]]


def test_starting_and_healthy_are_left_alone() -> None:
    w = heal.Watcher()
    for _ in range(5):
        assert _services(w, api="health: starting", otp="healthy", proxy="healthy") == []


def test_only_marked_containers_of_this_project_are_listed() -> None:
    path = heal.list_path("rehearsal-x")
    assert "rehearsal.heal%3Dtrue" in path and "rehearsal-x" in path
