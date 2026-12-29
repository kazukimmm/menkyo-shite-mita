"""手元と本番の比べ方（scripts/compare_results.py）：違いを見つけ、座標は出さない。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

PATH = Path(__file__).resolve().parents[2] / "scripts" / "compare_results.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("compare_results", PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


differences = _load().differences


def test_same_results_have_no_difference() -> None:
    body = {"legs": [{"id": "a", "geometry": [[1.5, 2.5]]}], "cost": 100}
    assert differences(body, {**body}) == []


def test_finds_changed_values_and_counts() -> None:
    a = {"cost": 100, "legs": [{"mode": "BUS"}], "todo": ["x"]}
    b = {"cost": 200, "legs": [{"mode": "TAXI"}], "todo": []}
    assert differences(a, b) == [
        "cost：100 → 200",
        "legs[0].mode：BUS → TAXI",
        "todo：件数 1 → 0",
    ]


def test_coordinates_are_never_shown() -> None:
    a = {"legs": [{"geometry": [[1.2345, 2.3456]], "lat": 1.2345}]}
    b = {"legs": [{"geometry": [[9.8765, 2.3456]], "lat": 9.8765}]}
    shown = "".join(differences(a, b))
    assert "geometry" in shown and "lat" in shown
    assert "1.2345" not in shown and "9.8765" not in shown
