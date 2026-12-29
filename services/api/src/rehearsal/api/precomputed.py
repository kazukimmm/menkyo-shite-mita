"""前もって計算した見本の住所の結果（pipeline の precompute-demos が作り、データの版に入れる）。

置き場は var/release（本番は、展開したデータの版をそのまま読ませる）：

- manifest.json：データの版の名前（release id）
- demo/<家>.json：見本の住所1つの、条件ごとの結果

別の版のデータや、別の計算の中身で作った結果は使わない（古い結果を出さない）。
使えないときも一覧には出し（住所と条件は古くならない）、選ばれたらふつうに計算する。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from rehearsal.api.cache import cache_key
from rehearsal.api.convert import outcome_of_response
from rehearsal.api.schemas import DemoHomeOut, RehearsalResponse
from rehearsal.domain import DatasetStatus
from rehearsal.domain.rehearsal import RehearsalRequest
from rehearsal.ports import Storage

logger = logging.getLogger("rehearsal.api")

RELEASE_DIR = "var/release"
MANIFEST_KEY = f"{RELEASE_DIR}/manifest.json"
DEMO_DIR = f"{RELEASE_DIR}/demo"
DATASET_NAME = "見本の住所の結果"


def load_release_id(storage: Storage) -> str | None:
    """使っているデータの版の名前。版として置かれていなければ None（手元の開発など）。"""
    if not storage.exists(MANIFEST_KEY):
        return None
    try:
        return str(json.loads(storage.read_bytes(MANIFEST_KEY))["name"])
    except (ValueError, KeyError, TypeError):
        logger.warning("データの版の manifest.json が読めません")
        return None


def demo_document(
    home: Mapping[str, Any],
    results: Sequence[tuple[RehearsalRequest, RehearsalResponse]],
    *,
    base_scope: str,
    inputs: Mapping[str, str],
) -> dict[str, Any]:
    """demo/<家>.json の中身。release_id は、データの版を作るとき（make release-data）に入る。"""
    return {
        "release_id": None,
        "base_scope": base_scope,
        "inputs": dict(inputs),
        **home,
        "results": [
            {"request": q.model_dump(mode="json"), "response": r.model_dump(mode="json")}
            for q, r in results
        ],
    }


@dataclass(frozen=True)
class PrecomputedDemos:
    homes: list[DemoHomeOut] = field(default_factory=list)
    # キー → 応答の JSON（使うときに読む）
    results: Mapping[str, bytes] = field(default_factory=dict)
    stale: int = 0
    in_release: bool = False

    def get(self, key: str) -> RehearsalResponse | None:
        found = self.results.get(key)
        return RehearsalResponse.model_validate_json(found) if found is not None else None

    def describe(self) -> list[DatasetStatus]:
        """/health に出す状態。データの版として置かれていない（手元の開発など）なら出さない。"""
        if not self.in_release:
            return []
        note = f"{self.stale}件は別の版で計算したもののため使わない" if self.stale else None
        return [
            DatasetStatus(
                name=DATASET_NAME,
                count=len(self.results),
                note=note or (None if self.homes else "データの版に入っていない"),
                is_sample=any(h.is_sample for h in self.homes),
            )
        ]


def load_precomputed(
    storage: Storage,
    *,
    release_id: str | None,
    base_scope: str,
    scope: str,
    order: Sequence[str] = (),
) -> PrecomputedDemos:
    homes: list[DemoHomeOut] = []
    results: dict[str, bytes] = {}
    stale = 0
    for name in storage.list_keys(DEMO_DIR) if release_id else []:
        try:
            doc = json.loads(storage.read_bytes(name))
            items = [
                (RehearsalRequest.model_validate(r["request"]), r["response"])
                for r in doc["results"]
            ]
            fresh = doc["release_id"] == release_id and doc["base_scope"] == base_scope
            home = DemoHomeOut(
                home_id=doc["home_id"],
                label=doc["label"],
                reading=doc.get("reading", ""),
                municipality=doc.get("municipality", ""),
                municipality_reading=doc.get("municipality_reading", ""),
                address=doc["address"],
                expected=doc["expected"],
                is_sample=doc["is_sample"],
                ready=fresh,
                request=items[0][0],
                outcome=outcome_of_response(RehearsalResponse.model_validate(items[0][1]))
                if fresh
                else None,
            )
        except (ValueError, KeyError, TypeError, IndexError) as e:
            logger.warning("見本の住所の結果が読めません（%s）", type(e).__name__)
            continue
        homes.append(home)
        if not fresh:
            stale += len(items)
            continue
        for request, response in items:
            results[cache_key(request, scope=scope)] = json.dumps(
                response, ensure_ascii=False
            ).encode()
    # 地域設定に書いた順に並べる
    places = {home_id: i for i, home_id in enumerate(order)}
    homes.sort(key=lambda h: places.get(h.home_id, len(places)))
    if stale:
        logger.warning(
            "見本の住所の結果 %d 件は、別の版のデータか計算で作ったものなので使いません", stale
        )
    return PrecomputedDemos(homes, results, stale, in_release=release_id is not None)
