"""pipeline の設定（config/pipeline.yaml）。

地域によらない値だけを置く（地域の値は config/regions）。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from rehearsal.domain.rehearsal import Errand


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class GtfsValidationConfig(_Frozen):
    # エラーのあるフィードも使うか（false ならエラーのあるフィードは clean に入れない）
    use_feeds_with_errors: bool = False
    # 期限切れの判定に使う日（空なら検証ツールの既定＝実行した日）
    date: str | None = None


class PublicationConfig(_Frozen):
    # 公開を止めない最後の日（この日まで有効期間が続かないフィードを警告する）
    until: date


class FeedCatalogConfig(_Frozen):
    base_url: str
    request_interval_s: float = Field(ge=0)


class DemConfig(_Frozen):
    tile_url: str
    zoom: int = Field(ge=1, le=18)
    request_interval_s: float = Field(ge=0)
    max_tiles: int = Field(ge=1)


class FacilitiesConfig(_Frozen):
    """公民館・老人福祉センターの選び方（steps/facilities.py）。"""

    assembly_kinds: list[str]  # 集会施設（P05）の分類のうち使うもの
    welfare_kinds: dict[str, str]  # 福祉施設（P14）の中分類 → 短い名前に足す言葉
    senior_words: list[str]
    community_words: list[str]
    exclude_words: list[str]
    same_place_m: float = Field(gt=0)
    same_name_ratio: float = Field(gt=0, le=1)


class PlacesConfig(_Frozen):
    # 手入力の行き先が OSM の行き先を置き換えるとみなす距離（同じ種類のとき）
    override_radius_m: float = Field(gt=0)
    default_stay_minutes: dict[str, int]
    facilities: FacilitiesConfig
    reinfolib_url: str
    reinfolib_zoom: int = Field(ge=11, le=15)
    reinfolib_request_interval_s: float = Field(ge=0)
    reinfolib_max_tiles: int = Field(ge=1)


class MunicipalitiesConfig(_Frozen):
    # 境界を簡略化する幅（m）。大きいほど軽く、粗くなる
    simplify_tolerance_m: float = Field(gt=0)


class MeshPopulationConfig(_Frozen):
    url: str
    # 使う推計の年（API の PTD_<年>）
    year: int = Field(ge=2025, le=2070, multiple_of=5)
    zoom: int = Field(ge=11, le=15)
    request_interval_s: float = Field(ge=0)
    max_tiles: int = Field(ge=1)
    attribution: str


class StandardErrand(_Frozen):
    category: str
    times_per_week: int = Field(ge=1, le=7)


class MeshConfig(_Frozen):
    errands: list[StandardErrand]
    walk_max_meters: float = Field(gt=0)
    avoid_steep: bool
    age_group: str
    default_workers: int = Field(ge=1)
    # 同じ色のメッシュがこの割合以上なら、健康診断で「結果が極端」と警告する
    extreme_ratio: float = Field(gt=0, le=1)


class DemoConfig(_Frozen):
    """画面で選べる家に、はじめから入れておく予定。"""

    errands: list[Errand] = Field(min_length=1)


class SanityConfig(_Frozen):
    walk_max_speed_mps: float = Field(gt=0)
    walk_max_detour_ratio: float = Field(gt=1)
    walk_slack_seconds: float = Field(ge=0)
    walk_min_check_m: float = Field(ge=0)
    max_transit_fare_yen: int = Field(gt=0)
    taxi_min_ratio: float = Field(gt=0, le=1)


class PipelineConfig(_Frozen):
    gtfs_validation: GtfsValidationConfig
    publication: PublicationConfig
    feed_catalog: FeedCatalogConfig
    dem: DemConfig
    places: PlacesConfig
    municipalities: MunicipalitiesConfig
    mesh_population: MeshPopulationConfig
    mesh: MeshConfig
    demo: DemoConfig
    sanity: SanityConfig


def load_pipeline_config(config_dir: Path) -> PipelineConfig:
    data = yaml.safe_load((config_dir / "pipeline.yaml").read_text(encoding="utf-8"))
    return PipelineConfig.model_validate(data)
