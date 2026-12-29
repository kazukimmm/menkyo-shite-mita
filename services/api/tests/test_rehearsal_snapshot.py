"""見本の住所3軒の「車なしの1週間」を、保存した期待値（data/fixtures/expected）と比べる。

計算を変えて結果が変わったときは、差分を確かめてから ``make expected`` で作り直す。
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from rehearsal.adapters.factory import build_adapters
from rehearsal.domain import PlaceCategory
from rehearsal.domain.rehearsal import ReasonCode, RehearsalRequest, RehearsalResult, Status
from rehearsal.service import simulate
from rehearsal.settings import Settings, find_repo_root

MakeSettings = Callable[..., Settings]  # conftest.py の make_settings

EXPECTED_DIR = find_repo_root() / "data" / "fixtures" / "expected"
FILES = sorted(EXPECTED_DIR.glob("*_SAMPLE.json"))


def load(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def run(path: Path, make_settings: MakeSettings) -> tuple[dict[str, Any], RehearsalResult]:
    document = load(path)
    settings = make_settings(data_mode="fixture", routing_engine="fake")
    request = RehearsalRequest.model_validate(document["request"])
    return document, simulate(request, build_adapters(settings), settings)


def statuses(result: RehearsalResult) -> Counter[Status]:
    return Counter(v.status for d in result.week for v in d.visits)


def test_three_sample_homes_are_saved() -> None:
    assert len(FILES) == 3
    for path in FILES:
        document = load(path)
        assert document["is_sample"] is True
        assert "架空" in document["note"]


@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_result_matches_the_saved_snapshot(path: Path, make_settings: MakeSettings) -> None:
    document, result = run(path, make_settings)
    assert result.model_dump(mode="json") == document["result"]


def by_home(make_settings: MakeSettings) -> dict[str, RehearsalResult]:
    return {load(p)["home_id"]: run(p, make_settings)[1] for p in FILES}


def test_the_three_homes_show_green_yellow_and_red(make_settings: MakeSettings) -> None:
    results = by_home(make_settings)
    station, hill, hamlet = (results[k] for k in ("home-station", "home-hill", "home-hamlet"))

    # 駅前：緑が多い
    s = statuses(station)
    assert s[Status.GREEN] > s[Status.YELLOW] + s[Status.RED]
    # 坂の上：急坂を避けると黄が出る（理由は TOO_STEEP）
    hill_visits = [v for d in hill.week for v in d.visits]
    assert any(v.status is Status.YELLOW and ReasonCode.TOO_STEEP in v.reasons for v in hill_visits)
    # 奥集落：赤が出る
    assert statuses(hamlet)[Status.RED] >= 1

    # 費用と家族の負担は、駅前 < 坂の上・奥集落
    assert station.family_burden.one_ways < hill.family_burden.one_ways
    assert station.family_burden.one_ways < hamlet.family_burden.one_ways
    for r in results.values():
        assert 0 <= r.week_cost.with_support.total_yen <= r.week_cost.without_support.total_yen


def test_a_hospital_errand_can_go_to_a_chosen_clinic(make_settings: MakeSettings) -> None:
    """通院の用事で診療所を選んでも「行き先が見つからない」にならず、そこへ行く1週間になる。"""
    settings = make_settings(data_mode="fixture", routing_engine="fake")
    adapters = build_adapters(settings)
    home = load(FILES[0])["request"]["home"]
    clinics = adapters.places.find_nearby(
        home["lat"], home["lon"], radius_m=30_000, categories=[PlaceCategory.CLINIC]
    )
    clinic = clinics[PlaceCategory.CLINIC][0].place
    request = RehearsalRequest.model_validate(
        {
            **load(FILES[0])["request"],
            "errands": [{"category": "hospital", "times_per_week": 1, "place_id": clinic.id}],
        }
    )
    result = simulate(request, adapters, settings)
    visits = [v for d in result.week for v in d.visits]
    assert visits and {v.place_id for v in visits} == {clinic.id}
    assert not any("見つからない" in a for a in result.assumptions)
