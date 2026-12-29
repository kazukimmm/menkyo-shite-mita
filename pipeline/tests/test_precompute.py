"""見本の住所の事前計算（precompute-demos）と、それをデータの版に入れるところ。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rehearsal.adapters.routing.fake import FakeRoutingEngine
from rehearsal.adapters.storage import LocalStorage
from rehearsal.api.cache import base_scope
from rehearsal.domain.rehearsal import RehearsalRequest
from rehearsal.regions import load_region
from rehearsal.settings import Settings, find_repo_root
from rehearsal_pipeline.cli import main
from rehearsal_pipeline.fixtures import spec
from rehearsal_pipeline.perf import WALK_CHOICES, bodies
from rehearsal_pipeline.stages import PipelineContext, Report, make_context
from rehearsal_pipeline.steps.precompute import (
    PRECOMPUTED_DIR,
    PrecomputeError,
    RememberingEngine,
    demo_homes,
    precompute_demos,
    production_settings,
    variants,
)


@pytest.fixture
def ctx(tmp_path: Path) -> PipelineContext:
    return make_context(Settings(_env_file=None), "sample", storage=LocalStorage(tmp_path))


def test_every_choice_of_the_result_page_is_calculated(ctx: PipelineContext) -> None:
    ctx.store.write_text(f"{PRECOMPUTED_DIR}/old-home.json", "{}")
    report = Report("precompute-demos", ctx.region.id)
    precompute_demos(ctx, report, settings=ctx.settings, inputs=lambda: {"a": "1"}, allow_fake=True)
    assert report.counts["homes"] == len(spec.SAMPLE_REQUESTS)
    assert report.counts["results"] >= len(spec.SAMPLE_REQUESTS) * len(WALK_CHOICES)
    keys = ctx.store.list_keys(PRECOMPUTED_DIR)
    assert len(keys) == len(spec.SAMPLE_REQUESTS)  # 一覧から外れた家の結果は残さない
    scope = base_scope(ctx.adapters(), ctx.settings)
    for key in keys:
        doc = json.loads(ctx.store.read_bytes(key))
        assert (doc["release_id"], doc["base_scope"], doc["inputs"]) == (None, scope, {"a": "1"})
        assert doc["is_sample"] and "SAMPLE" in doc["address"]
        walks = {r["request"]["walk"]["max_meters"] for r in doc["results"]}
        assert walks == set(WALK_CHOICES)
        # はじめの結果に出る「こうすると良くなる」の案の先も入っていて、同じものは2回入れない
        done = [json.dumps(r["request"], sort_keys=True) for r in doc["results"]]
        assert len(done) == len(set(done))
        for option in doc["results"][0]["response"]["options"]:
            assert any(
                r["request"]["errands"] == option["request"]["errands"] for r in doc["results"]
            )
        for r in doc["results"]:
            # 支援あり・なしは、1つの結果に両方ある
            assert {"with_support", "without_support"} <= set(r["response"]["week_cost"])


def test_first_choice_is_the_starting_condition(ctx: PipelineContext) -> None:
    _, request = demo_homes(ctx)[0]
    assert variants(request)[0] == request


def test_the_same_question_is_asked_once(ctx: PipelineContext) -> None:
    engine = RememberingEngine(FakeRoutingEngine([], timezone=ctx.region.timezone))
    home = RehearsalRequest.model_validate(bodies(ctx, 1)[0][1]).home
    from rehearsal.domain import Location

    a, b = Location(lat=home.lat, lon=home.lon), Location(lat=home.lat + 0.01, lon=home.lon)
    assert engine.plan_car(a, b) == engine.plan_car(a, b)
    engine.plan_car(b, a)
    assert (engine.asked, engine.name) == (2, "fake")


def test_fake_routing_is_refused(ctx: PipelineContext) -> None:
    with pytest.raises(PrecomputeError, match="OpenTripPlanner"):
        precompute_demos(ctx, Report("x", "sample"), settings=ctx.settings, inputs=dict)


def test_failure_is_told_to_make(monkeypatch: pytest.MonkeyPatch) -> None:
    """失敗したら 0 以外で終わる（make が続きを動かさないように）。"""

    def fail(*_: object, **__: object) -> None:
        raise PrecomputeError("OTP がない")

    monkeypatch.setattr("rehearsal_pipeline.steps.precompute.precompute_demos", fail)
    settings = Settings(_env_file=None)
    assert main(["precompute-demos", "--region", "sample"], settings) == 1


def test_parts_are_the_same_as_production() -> None:
    settings = production_settings(Settings(_env_file=None), is_sample=False)
    assert (settings.routing_engine, settings.geocoder) == ("otp", "gsi")


def test_real_regions_have_demo_homes() -> None:
    """デモ住所のある地域は、id が重ならず、全部が計算の対象になる。"""
    folder = find_repo_root() / "config/regions"
    for path in folder.glob("*.yaml"):
        region = load_region(folder, path.stem)
        ids = [h.id for h in region.demo_homes]
        assert len(ids) == len(set(ids))
