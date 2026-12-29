"""公民館・市民センターと、老人福祉センター（国土数値情報の施設データから）。

- 集会施設（P05）：公民館・市民会館・コミュニティセンターなど。名前の言葉で選び分ける
- 福祉施設（P14）：老人福祉センター・老人憩の家。名前が「海老川」のように短いので、種類の名前を足す
- 同じ施設が両方のデータや、表記ゆれで2回載っていることがあるので、近くて名前の似たものは1つにする

選ぶ言葉・外す言葉は config/pipeline.yaml、
取得元は config/regions/<地域>.yaml の community_facilities。
"""

from __future__ import annotations

import hashlib
import io
import json
import unicodedata
import zipfile
from collections.abc import Iterable
from difflib import SequenceMatcher
from typing import Any

from rehearsal.core.geo import haversine_m
from rehearsal.domain import FacilityDataset, RegionConfig
from rehearsal_pipeline.config import FacilitiesConfig
from rehearsal_pipeline.sources import ExternalPlace, Fetcher
from rehearsal_pipeline.stages import PipelineContext, Report

COMMUNITY = "community_center"
SENIOR = "senior_center"
CATEGORIES = (COMMUNITY, SENIOR)
RAW_DIR = "raw/facilities"
ITEM = "公民館・老人福祉センター（国土数値情報）"
ID_PREFIX = "ksj-"
NAME_DIGITS = 5  # 位置を ID に使うときの小数の桁（約1m）


def _features(data: bytes) -> list[dict[str, Any]]:
    """配布の zip（か GeoJSON）の中の GeoJSON の地物。"""
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".geojson")]
            if len(names) != 1:
                raise ValueError(f"zip の中の GeoJSON が1つではありません（{len(names)} 個）")
            data = zf.read(names[0])
    return list(json.loads(data.decode("utf-8-sig")).get("features", []))


def _place(code: str, category: str, name: str, feature: dict[str, Any]) -> ExternalPlace:
    lon, lat = feature["geometry"]["coordinates"][:2]
    lat, lon = round(float(lat), 7), round(float(lon), 7)
    material = f"{code}|{name}|{lat:.{NAME_DIGITS}f}|{lon:.{NAME_DIGITS}f}"
    digest = hashlib.sha256(material.encode()).hexdigest()[:10]
    return ExternalPlace(f"{ID_PREFIX}{digest}", category, name, lat, lon)


def assembly_category(kind: str, name: str, cfg: FacilitiesConfig) -> str | None:
    """集会施設（P05）の種類。行き先に出さないものは None。"""
    if kind not in cfg.assembly_kinds or any(w in name for w in cfg.exclude_words):
        return None
    if any(w in name for w in cfg.senior_words):
        return SENIOR
    return COMMUNITY if any(w in name for w in cfg.community_words) else None


def parse_assembly(
    features: Iterable[dict[str, Any]], cfg: FacilitiesConfig
) -> list[ExternalPlace]:
    places = []
    for f in features:
        p = f["properties"]
        name = str(p.get("P05_003") or "").strip()
        category = assembly_category(str(p.get("P05_002")), name, cfg)
        if name and category is not None:
            places.append(_place(str(p.get("P05_001")), category, name, f))
    return places


def welfare_name(name: str, label: str) -> str:
    """「海老川」→「海老川老人福祉センター」。施設の名前になっているものはそのまま。"""
    return name if "センター" in name or label in name else f"{name}{label}"


def parse_welfare(features: Iterable[dict[str, Any]], cfg: FacilitiesConfig) -> list[ExternalPlace]:
    places = []
    for f in features:
        p = f["properties"]
        name = str(p.get("P14_008") or "").strip()
        label = cfg.welfare_kinds.get(str(p.get("P14_006")))
        if name and label is not None:
            places.append(_place(str(p.get("P14_003")), SENIOR, welfare_name(name, label), f))
    return places


def _plain(name: str) -> str:
    return "".join(unicodedata.normalize("NFKC", name).split())


def is_same(a: ExternalPlace, b: ExternalPlace, cfg: FacilitiesConfig) -> bool:
    """近くて、名前がほとんど同じ（表記ゆれ・二重の登録）。"""
    if a.category != b.category:
        return False
    if haversine_m(a.lat, a.lon, b.lat, b.lon) > cfg.same_place_m:
        return False
    return SequenceMatcher(None, _plain(a.name), _plain(b.name)).ratio() >= cfg.same_name_ratio


def without_duplicates(
    places: Iterable[ExternalPlace], cfg: FacilitiesConfig
) -> list[ExternalPlace]:
    """先にあるものを残す（集会施設のほうが正式な名前なので、先に渡す）。"""
    kept: list[ExternalPlace] = []
    for p in places:
        if not any(is_same(p, k, cfg) for k in kept):
            kept.append(p)
    return kept


def _load(
    ctx: PipelineContext, report: Report, fetcher: Fetcher, key: str, data: FacilityDataset
) -> list[dict[str, Any]]:
    if not ctx.store.exists(key):
        ctx.store.write_bytes(key, fetcher.get(data.url))
        report.wrote(key)
    report.read(key)
    return _features(ctx.store.read_bytes(key))


def facilities(ctx: PipelineContext, report: Report, *, fetcher: Fetcher) -> list[ExternalPlace]:
    region: RegionConfig = ctx.region
    source = region.community_facilities
    if source is None:
        report.skip(
            ITEM,
            "取得元が未設定のためスキップ",
            f"config/regions/{region.id}.yaml の community_facilities に url を入れる",
        )
        return []
    cfg = ctx.config.places.facilities
    found: list[ExternalPlace] = []
    try:
        assembly = _load(ctx, report, fetcher, f"{RAW_DIR}/assembly.zip", source.assembly)
        found += parse_assembly(assembly, cfg)
        welfare = _load(ctx, report, fetcher, f"{RAW_DIR}/welfare.zip", source.welfare)
        found += parse_welfare(welfare, cfg)
    except (FileNotFoundError, RuntimeError) as e:
        # 取れなくても、ほかの行き先は作る
        report.skip(ITEM, str(e), "URL を確かめて、もう一度 extract-places を動かす")
    inside = [p for p in found if region.covers(p.lat, p.lon)]
    return without_duplicates(inside, cfg)
