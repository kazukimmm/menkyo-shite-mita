"""build-demo：デモ用の住所の結果（API の応答の形）を事前計算して置き場の build/demo に保存する。

架空の地域は見本の3軒（pipeline の fixtures/spec.py）。ほかの地域は config/regions の demo_homes に
「標準の用事セット」で計算する。data/fixtures/demo（画面のデモモード）は make demo-results で作る。
"""

from __future__ import annotations

import json

from rehearsal.domain.rehearsal import RehearsalRequest
from rehearsal.rehearsal_config import load_rehearsal_settings
from rehearsal.service import rehearse
from rehearsal_pipeline.demo import demo_document, index_document
from rehearsal_pipeline.expected import dump_document, sample_request
from rehearsal_pipeline.fixtures import spec
from rehearsal_pipeline.stages import PipelineContext, Report

DEMO_DIR = "build/demo"


def build_demo(ctx: PipelineContext, report: Report) -> None:
    region = ctx.region
    adapters = ctx.adapters()
    rehearsal_settings = load_rehearsal_settings(ctx.settings.config_dir)
    documents = []
    if region.is_sample:
        report.read("pipeline/src/rehearsal_pipeline/fixtures/spec.py（見本の3軒）")
        for sample in spec.SAMPLE_REQUESTS:
            request = sample_request(sample)
            response = rehearse(request, adapters, ctx.settings, rehearsal_settings)
            documents.append(demo_document(sample, request, response))
    elif not region.demo_homes:
        report.skip(
            "デモ用の住所",
            "demo_homes が未設定のためスキップ",
            f"config/regions/{region.id}.yaml の demo_homes に id・label・lat・lon を入れる",
        )
        return
    else:
        report.read(f"config/regions/{region.id}.yaml（demo_homes）")
        cfg = ctx.config.mesh
        for home in region.demo_homes:
            request = RehearsalRequest.model_validate(
                {
                    "home": {"lat": home.lat, "lon": home.lon},
                    "errands": [
                        {"category": e.category, "times_per_week": e.times_per_week}
                        for e in cfg.errands
                    ],
                    "walk": {"max_meters": cfg.walk_max_meters, "avoid_steep": cfg.avoid_steep},
                    "age_group": cfg.age_group,
                }
            )
            response = rehearse(request, adapters, ctx.settings, rehearsal_settings)
            documents.append(
                {
                    "is_sample": False,
                    "home_id": home.id,
                    "label": home.label,
                    "address": home.label,
                    "expected": "",
                    "request": request.model_dump(mode="json"),
                    "response": response.model_dump(mode="json"),
                }
            )
    for doc in documents:
        key = f"{DEMO_DIR}/{doc['home_id']}.json"
        ctx.store.write_text(key, dump_document(doc))
        report.wrote(key)
    index = index_document(documents)
    index["is_sample"] = region.is_sample
    for item in index["items"]:
        item["file"] = f"{item['home_id']}.json"
    ctx.store.write_text(
        f"{DEMO_DIR}/index.json", json.dumps(index, ensure_ascii=False, indent=1) + "\n"
    )
    report.wrote(f"{DEMO_DIR}/index.json")
    report.count("homes", len(documents))
