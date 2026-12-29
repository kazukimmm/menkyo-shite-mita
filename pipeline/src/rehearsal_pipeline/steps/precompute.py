"""precompute-demos：見本の住所の結果を、画面で選べる条件の数だけ前もって計算する。

結果は置き場の build/precomputed/<家>.json。make release-data がデータの版に入れ、API がそのまま返す
（rehearsal/api/precomputed.py）。

- 見本の住所を選んだあとに画面で変えられるのは「歩ける距離」（WALK_CHOICES）と
  「支援を使う・使わない」。  支援あり・なしの額は1つの結果に両方入っているので、
  歩ける距離の数だけ計算する。はじめの結果に出る「こうすると良くなる」の案の先も計算しておく
- 経路の問い合わせは歩ける距離によらず同じなので、家ごとに1回だけ聞いて使い回す
- 本番と同じ部品（本物の OTP）で計算する。偽物が混じっていたら失敗にする
- どのデータで計算したか（ファイルのハッシュ）を書く。make release-data が、版に入れるデータと比べる
"""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from rehearsal.adapters.factory import Adapters
from rehearsal.api.cache import base_scope
from rehearsal.api.precomputed import demo_document
from rehearsal.domain import SanityPoint
from rehearsal.domain.rehearsal import RehearsalRequest, WalkPreference
from rehearsal.ports import RoutingEngine
from rehearsal.rehearsal_config import load_rehearsal_settings
from rehearsal.service import rehearse, round_home
from rehearsal.settings import Settings
from rehearsal_pipeline.expected import sample_request
from rehearsal_pipeline.fixtures import spec
from rehearsal_pipeline.perf import WALK_CHOICES
from rehearsal_pipeline.sanity import point_request
from rehearsal_pipeline.stages import PipelineContext, Report

PRECOMPUTED_DIR = "build/precomputed"
# make otp-up の場所
DEFAULT_OTP_URL = "http://localhost:8080"


class PrecomputeError(Exception):
    """人が直せる失敗（OTP が動いていないなど）。"""


class RememberingEngine:
    """同じ問い合わせには、前の答えを返す経路エンジン（条件だけを変えて何度も計算するため）。"""

    def __init__(self, inner: RoutingEngine) -> None:
        self._inner = inner
        self._answers: dict[tuple[object, ...], Any] = {}
        self._lock = threading.Lock()
        self.asked = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def _ask(self, method: str, *args: Any) -> Any:
        key = (method, *(repr(a) for a in args))
        with self._lock:
            if key in self._answers:
                return self._answers[key]
        answer = getattr(self._inner, method)(*args)
        with self._lock:
            self._answers[key] = answer
            self.asked += 1
        return answer

    def search_departures(self, *args: Any) -> Any:
        return self._ask("search_departures", *args)

    def plan_car(self, *args: Any) -> Any:
        return self._ask("plan_car", *args)


def production_settings(settings: Settings, *, is_sample: bool) -> Settings:
    """本番（compose.prod.yml）と同じ部品。住所検索は計算に使わないが、結果の「使った部品」に出る。"""
    geocoder = "fixture" if is_sample else "gsi"
    return settings.model_copy(
        update={
            "routing_engine": "otp",
            "otp_url": settings.otp_url or DEFAULT_OTP_URL,
            "geocoder": geocoder,
        }
    )


def release_inputs(root: Path, region_id: str) -> dict[str, str]:
    """データの版に入るデータ（見本の結果と、画面に配るファイルを除く）のハッシュ。"""
    path = root / "scripts" / "data_release.py"
    module = importlib.util.spec_from_file_location("data_release", path)
    if module is None or module.loader is None:
        raise PrecomputeError("scripts/data_release.py が読めません")
    data_release = importlib.util.module_from_spec(module)
    sys.modules.setdefault("data_release", data_release)
    module.loader.exec_module(data_release)
    try:
        inputs: dict[str, str] = data_release.input_hashes(root, region_id)
    except data_release.ReleaseError as e:
        raise PrecomputeError(str(e)) from None
    return inputs


def demo_homes(ctx: PipelineContext) -> list[tuple[dict[str, Any], RehearsalRequest]]:
    """見本の住所と、はじめの条件。"""
    if ctx.region.is_sample:
        homes = {h.id: h for h in spec.HOMES}
        return [
            (
                {
                    "home_id": s.home_id,
                    "label": next(iter(homes[s.home_id].aliases), homes[s.home_id].label),
                    "reading": homes[s.home_id].reading,
                    "municipality": spec.TOWN_NAME,
                    "municipality_reading": spec.TOWN_READING,
                    "address": homes[s.home_id].label,
                    "expected": s.expected,
                    "is_sample": True,
                },
                sample_request(s),
            )
            for s in spec.SAMPLE_REQUESTS
        ]
    towns = {m.code: m for m in ctx.region.demo_municipalities}
    return [
        (
            {
                "home_id": h.id,
                "label": h.label,
                "reading": h.reading,
                "municipality": towns[h.municipality].name if h.municipality else "",
                "municipality_reading": towns[h.municipality].reading if h.municipality else "",
                "address": "",
                "expected": "",
                "is_sample": False,
            },
            point_request(
                ctx, SanityPoint(id=h.id, label=h.label, lat=h.lat, lon=h.lon)
            ).model_copy(update={"errands": ctx.config.demo.errands}),
        )
        for h in ctx.region.demo_homes
    ]


def variants(request: RehearsalRequest) -> list[RehearsalRequest]:
    """画面で選べる条件の全部。はじめの条件を先頭にする。"""
    walks = [request.walk.max_meters]
    walks += [m for m in WALK_CHOICES if m != request.walk.max_meters]
    return [
        request.model_copy(
            update={
                "walk": WalkPreference(max_meters=m, avoid_steep=request.walk.avoid_steep),
            }
        )
        for m in walks
    ]


def precompute_demos(
    ctx: PipelineContext,
    report: Report,
    *,
    settings: Settings | None = None,
    inputs: Callable[[], Mapping[str, str]] | None = None,
    allow_fake: bool = False,
) -> None:
    homes = demo_homes(ctx)
    if not homes:
        report.skip(
            "デモ用の住所",
            "demo_homes が未設定のためスキップ",
            f"config/regions/{ctx.region.id}.yaml の demo_homes に id・label・lat・lon を入れる",
        )
        return
    resolved = settings or production_settings(ctx.settings, is_sample=ctx.region.is_sample)
    adapters: Adapters = ctx.adapters(resolved)
    if adapters.routing.name != "otp" and not allow_fake:
        raise PrecomputeError(
            "OpenTripPlanner に繋がりません（make otp-up REGION=… を先に。OTP_URL も確かめる）"
        )
    hashes = inputs() if inputs else release_inputs(ctx.repo_root, ctx.region.id)
    scope = base_scope(adapters, resolved)
    rehearsal_settings = load_rehearsal_settings(resolved.config_dir)
    engine = RememberingEngine(adapters.routing)
    adapters = replace(adapters, routing=engine)
    count = 0
    for home, request in homes:
        results = [
            (r, rehearse(round_home(r), adapters, resolved, rehearsal_settings))
            for r in variants(request)
        ]
        # はじめの結果に出る「こうすると良くなる」の案も、押したらすぐ出るようにする
        known = {round_home(q).model_dump_json() for q, _ in results}
        for option in results[0][1].options:
            if option.request.model_dump_json() not in known:
                results.append(
                    (
                        option.request,
                        rehearse(option.request, adapters, resolved, rehearsal_settings),
                    )
                )
        count += len(results)
        key = f"{PRECOMPUTED_DIR}/{home['home_id']}.json"
        doc = demo_document(home, results, base_scope=scope, inputs=hashes)
        ctx.store.write_text(key, json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n")
        report.wrote(key)
    # 一覧から外した家の古い結果を、データの版に入れない
    current = {f"{PRECOMPUTED_DIR}/{home['home_id']}.json" for home, _ in homes}
    for key in ctx.store.list_keys(PRECOMPUTED_DIR):
        if key not in current:
            ctx.store.delete(key)
    report.count("homes", len(homes))
    report.count("results", count)
    report.count("routing_queries", engine.asked)
