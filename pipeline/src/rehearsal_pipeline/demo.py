"""デモ用の結果（API の応答の形）を作る。

    make demo-results      # = rehearsal-pipeline demo-results

架空町の見本の住所3軒（spec.SAMPLE_REQUESTS）について、POST /rehearsal と同じ計算をして、
応答をそのまま data/fixtures/demo/<家>_SAMPLE.json に書く。一覧は index_SAMPLE.json。
画面のデモ用ボタン（API なしで結果を見せる）と、審査用の事前計算に使う。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rehearsal.adapters.factory import build_adapters
from rehearsal.api.schemas import RehearsalResponse
from rehearsal.domain.rehearsal import RehearsalRequest
from rehearsal.rehearsal_config import load_rehearsal_settings
from rehearsal.service import rehearse
from rehearsal.settings import Settings
from rehearsal_pipeline.expected import dump_document, fixture_settings, sample_request
from rehearsal_pipeline.fixtures import spec

DEMO_DIR = Path("data") / "fixtures" / "demo"
INDEX_FILE = "index_SAMPLE.json"
NOTE = (
    "架空（SAMPLE）：架空町の見本の住所で計算した API の応答（デモ用）。"
    "手で直さない（make demo-results）"
)


def demo_file_name(home_id: str) -> str:
    return f"{home_id}_SAMPLE.json"


def demo_document(
    sample: spec.SampleRequest, request: RehearsalRequest, response: RehearsalResponse
) -> dict[str, Any]:
    home = next(h for h in spec.HOMES if h.id == sample.home_id)
    return {
        "is_sample": True,
        "note": NOTE,
        "home_id": sample.home_id,
        "label": home.aliases[0] if home.aliases else home.label,
        "reading": home.reading,
        "municipality": spec.TOWN_NAME,
        "municipality_reading": spec.TOWN_READING,
        "address": home.label,
        "expected": sample.expected,
        "request": request.model_dump(mode="json"),
        "response": response.model_dump(mode="json"),
    }


def index_document(documents: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "is_sample": True,
        "note": NOTE,
        "items": [
            {
                "home_id": d["home_id"],
                "label": d["label"],
                "reading": d["reading"],
                "municipality": d["municipality"],
                "municipality_reading": d["municipality_reading"],
                "address": d["address"],
                "expected": d["expected"],
                "file": demo_file_name(d["home_id"]),
            }
            for d in documents
        ],
    }


def write_demo_results(out_dir: Path, settings: Settings | None = None) -> list[Path]:
    resolved = settings or fixture_settings()
    adapters = build_adapters(resolved)
    rehearsal_settings = load_rehearsal_settings(resolved.config_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    documents = []
    for sample in spec.SAMPLE_REQUESTS:
        request = sample_request(sample)
        response = rehearse(request, adapters, resolved, rehearsal_settings)
        document = demo_document(sample, request, response)
        documents.append(document)
        path = out_dir / demo_file_name(sample.home_id)
        path.write_text(dump_document(document), encoding="utf-8", newline="\n")
        written.append(path)
    index = out_dir / INDEX_FILE
    index.write_text(dump_document(index_document(documents)), encoding="utf-8", newline="\n")
    written.append(index)
    return written
