"""返納支援（運転免許を返した人への交通の割引・券など）。"""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from pydantic import Field, model_validator

from rehearsal.domain.common import Frozen, MunicipalityCode


class SupportType(StrEnum):
    PERCENT_OFF = "percent_off"  # ○割引
    HALF_FARE = "half_fare"  # 半額
    FULL_EXEMPTION = "full_exemption"  # 無料
    PASS_DISCOUNT = "pass_discount"  # 定期券・フリーパスの割引
    SPECIAL_FARE = "special_fare"  # 特別な運賃・切符（単位が % なら割引率、円なら1回○円）
    ANNUAL_VOUCHER = "annual_voucher"  # 年間の利用券（○円分）
    ONE_TIME_VOUCHER = "one_time_voucher"  # 1回だけの利用券
    TICKET = "ticket"  # 回数券の配布
    FEE_SUBSIDY = "fee_subsidy"  # 手数料の補助など（運賃に効かない）
    UNKNOWN = "unknown"  # 内容が分からない


# 費用の計算に使わない種類（README の決まり）
NOT_FOR_COST: frozenset[SupportType] = frozenset({SupportType.UNKNOWN, SupportType.FEE_SUBSIDY})


class TransportMode(StrEnum):
    BUS = "bus"
    TRAIN = "train"
    TRAM = "tram"
    TAXI = "taxi"
    DEMAND = "demand"  # デマンド交通・乗合タクシー
    FERRY = "ferry"
    OTHER = "other"


# GTFS の時刻表で走る乗り物（事業者の agency_id で対象を決める）
TRANSIT_SUPPORT_MODES: frozenset[TransportMode] = frozenset(
    {TransportMode.BUS, TransportMode.TRAIN, TransportMode.TRAM, TransportMode.FERRY}
)


class ValueUnit(StrEnum):
    PERCENT = "percent"  # 割引率（%）
    YEN = "yen"  # 金額（円）
    COUNT = "count"  # 枚数・回数
    NONE = "none"  # 値なし


class SupportConditions(Frozen):
    min_age: int | None = Field(default=None, ge=0)
    residence_required: bool | None = None
    needs_driving_history_certificate: bool | None = None
    other: str | None = None


class SupportRule(Frozen):
    municipality_code: MunicipalityCode
    support_id: str
    provider: str
    modes: list[TransportMode]
    agency_ids: list[str] = Field(default_factory=list)
    # その支援が使える市町村（住んでいる場所の条件の municipality_code とは別）。空は「未定」
    applies_in_municipalities: list[MunicipalityCode] = Field(default_factory=list)
    type: SupportType
    area_label: str = ""
    service_names: list[str] = Field(default_factory=list)
    value_unit: ValueUnit
    needs_review: bool
    review_note: str = ""
    value_min: float | None = None
    value_max: float | None = None
    conditions: SupportConditions = Field(default_factory=SupportConditions)
    how_to_apply: str = ""
    source_url: str
    as_of: date | None = None
    is_sample: bool

    @property
    def usable_for_cost(self) -> bool:
        return self.type not in NOT_FOR_COST

    @model_validator(mode="after")
    def _check_values(self) -> SupportRule:
        if (
            self.value_min is not None
            and self.value_max is not None
            and self.value_min > self.value_max
        ):
            raise ValueError(f"{self.support_id}: value_min が value_max より大きい")
        return self
