"""「車なしの1週間」の期待値（スナップショット）を作る。

    make expected      # = rehearsal-pipeline expected

架空町の見本の住所3軒（spec.SAMPLE_REQUESTS）について、偽物の経路エンジンと架空のサンプルで
計算した結果を data/fixtures/expected/<家>_SAMPLE.json に書く。
services/api/tests/test_rehearsal_snapshot.py が、いまの計算と比べる。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rehearsal.adapters.factory import build_adapters
from rehearsal.domain.rehearsal import RehearsalRequest, RehearsalResult
from rehearsal.service import simulate
from rehearsal.settings import Settings
from rehearsal_pipeline.fixtures import spec

EXPECTED_DIR = Path("data") / "fixtures" / "expected"
NOTE = "架空（SAMPLE）：架空町の見本の住所で計算した期待値。手で直さない（make expected）"


def fixture_settings() -> Settings:
    """手元の .env や環境変数に左右されない、偽物とサンプルだけの設定。"""
    return Settings(
        _env_file=None,
        data_mode="fixture",
        region=None,
        routing_engine="fake",
        otp_url=None,
        geocoder="fixture",
        support_rules_source="csv",
        storage="local",
    )


def expected_file_name(home_id: str) -> str:
    return f"{home_id}_SAMPLE.json"


def sample_request(sample: spec.SampleRequest) -> RehearsalRequest:
    home = next(h for h in spec.HOMES if h.id == sample.home_id)
    return RehearsalRequest.model_validate(
        {"home": {"lat": home.lat, "lon": home.lon}, **sample.request}
    )


def expected_document(
    sample: spec.SampleRequest, request: RehearsalRequest, result: RehearsalResult
) -> dict[str, Any]:
    return {
        "is_sample": True,
        "note": NOTE,
        "home_id": sample.home_id,
        "expected": sample.expected,
        "request": request.model_dump(mode="json"),
        "result": result.model_dump(mode="json"),
    }


def dump_document(document: dict[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, indent=1) + "\n"


def write_expected(out_dir: Path, settings: Settings | None = None) -> list[Path]:
    resolved = settings or fixture_settings()
    adapters = build_adapters(resolved)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for sample in spec.SAMPLE_REQUESTS:
        request = sample_request(sample)
        result = simulate(request, adapters, resolved)
        path = out_dir / expected_file_name(sample.home_id)
        text = dump_document(expected_document(sample, request, result))
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(path)
    return written
