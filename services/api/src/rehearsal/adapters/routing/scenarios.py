"""偽物の経路エンジンが返す「シナリオ」（OTP の結果を保存した JSON）の形と読み込み。

1ファイルが「ある出発地からある目的地へ、ある種類の日（平日など）」の1日分の経路。
公共交通を使う経路は1日分すべて（時刻つき）、徒歩だけの経路は1本（時刻は問い合わせに合わせて動かす）。
pipeline の routing-scenarios が OTP に問い合わせて作る。
"""

from __future__ import annotations

import json
from datetime import date
from typing import Literal

from pydantic import ValidationError

from rehearsal.adapters.common import DataFileError, SamplePolicy
from rehearsal.domain import Itinerary, WalkOptions
from rehearsal.domain.common import Frozen, Latitude, Longitude
from rehearsal.ports import Storage

DayType = Literal["weekday", "weekend"]


class ScenarioPoint(Frozen):
    id: str
    label: str
    lat: Latitude
    lon: Longitude


class RoutingScenario(Frozen):
    is_sample: bool
    note: str
    source: str
    day_type: DayType
    reference_date: date
    origin: ScenarioPoint
    destination: ScenarioPoint
    walk_options: WalkOptions
    transit_itineraries: list[Itinerary]
    walk_only: Itinerary | None = None


def scenario_file_name(day_type: DayType, origin_id: str, destination_id: str) -> str:
    return f"{day_type}__{origin_id}__{destination_id}.json"


def dump_scenario(scenario: RoutingScenario) -> str:
    """毎回同じ文字列になるよう、項目の順と字下げを固定して書き出す。"""
    return json.dumps(scenario.model_dump(mode="json"), ensure_ascii=False, indent=1) + "\n"


def load_scenarios(storage: Storage, prefix: str, *, policy: SamplePolicy) -> list[RoutingScenario]:
    """prefix の下の *.json をすべて読む（名前順）。無ければ空。"""
    scenarios: list[RoutingScenario] = []
    for key in sorted(k for k in storage.list_keys(prefix) if k.endswith(".json")):
        try:
            scenario = RoutingScenario.model_validate_json(storage.read_bytes(key))
        except ValidationError as e:
            raise DataFileError(f"{key} の形が違います（{e.error_count()} 件）") from None
        if policy is SamplePolicy.ONLY and not scenario.is_sample:
            raise DataFileError(f"{key} に is_sample=true（架空）の印がありません")
        if policy is SamplePolicy.EXCLUDE and scenario.is_sample:
            continue
        scenarios.append(scenario)
    return scenarios
