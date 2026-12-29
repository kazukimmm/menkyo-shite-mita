"""返納支援ルールの読み込み口（SupportRuleRepository）の実装。

CSV の列の説明は data/manual/README.md。書き起こしの形
（data/manual/support_rules_README.md。gtfs_agency_ids・documents・limits の列）も読める。
読むときに下の SUPPORT_RULE_COLUMNS の形に直す。
"""

from __future__ import annotations

from functools import cached_property

from rehearsal.adapters.common import (
    SamplePolicy,
    check_sample,
    describe_error,
    none_if_blank,
    parse_bool,
    parse_list,
    read_csv_rows,
)
from rehearsal.core.support import MSG_EMPTY_TABLE, rules_for_municipality
from rehearsal.domain import DatasetStatus, SupportRule
from rehearsal.ports import Storage

DATASET_NAME = "返納支援ルール"

# CSV の列（この順で並べる。data/manual/README.md と同じ）
SUPPORT_RULE_COLUMNS = [
    "municipality_code",
    "support_id",
    "provider",
    "modes",
    "agency_ids",
    "applies_in_municipalities",
    "type",
    "area_label",
    "service_names",
    "value_unit",
    "value_min",
    "value_max",
    "needs_review",
    "review_note",
    "min_age",
    "residence_required",
    "needs_driving_history_certificate",
    "other_conditions",
    "how_to_apply",
    "source_url",
    "as_of",
    "is_sample",
]


# 書き起こし（data/manual/support_rules_README.md）の列の形。上の形と同じに直して読む
DELIVERED_COLUMNS = [
    "support_id",
    "municipality_code",
    "area_label",
    "provider",
    "modes",
    "service_names",
    "gtfs_agency_ids",
    "applies_in_municipalities",
    "type",
    "value_min",
    "value_max",
    "value_unit",
    "min_age",
    "residence_required",
    "documents",
    "how_to_apply",
    "limits",
    "source_url",
    "as_of",
    "needs_review",
    "review_note",
]
# 書き起こしの乗り物の言葉 → 計算で使う言葉（コミュニティバスもバスとして扱う）
DELIVERED_MODES = {"community_bus": "bus", "rail": "train", "none": "other"}
# 書き起こしの単位 → 計算で使う単位（年額は annual_voucher の type が表す）
DELIVERED_UNITS = {"yen_per_year": "yen"}


def is_delivered_format(columns: list[str]) -> bool:
    return "gtfs_agency_ids" in columns and "agency_ids" not in columns


def normalize_row(row: dict[str, str]) -> dict[str, str]:
    """書き起こしの形の行を SUPPORT_RULE_COLUMNS の形に直す。もとから同じ形ならそのまま。"""
    if "gtfs_agency_ids" not in row or "agency_ids" in row:
        return row

    def get(column: str) -> str:
        return (row.get(column) or "").strip()

    modes: list[str] = []
    for mode in parse_list(get("modes")):
        mapped = DELIVERED_MODES.get(mode, mode)
        if mapped not in modes:
            modes.append(mapped)
    other = []
    if get("limits"):
        other.append(get("limits"))
    if get("documents"):
        other.append(f"必要な書類：{get('documents')}")
    unit = get("value_unit")
    out = {column: get(column) for column in SUPPORT_RULE_COLUMNS if column in row}
    out |= {
        "modes": "|".join(modes),
        "agency_ids": get("gtfs_agency_ids"),
        "value_unit": DELIVERED_UNITS.get(unit, unit),
        "other_conditions": "。".join(other),
        # 書き起こしには無い列：運転経歴証明書は documents に書いてある（ここでは決めない）
        "needs_driving_history_certificate": "",
        "is_sample": "false",
    }
    return out


def row_to_rule(row: dict[str, str]) -> SupportRule:
    row = normalize_row(row)
    min_age = none_if_blank(row.get("min_age"))
    return SupportRule.model_validate(
        {
            "municipality_code": (row.get("municipality_code") or "").strip(),
            "support_id": (row.get("support_id") or "").strip(),
            "provider": (row.get("provider") or "").strip(),
            "modes": parse_list(row.get("modes")),
            "agency_ids": parse_list(row.get("agency_ids")),
            "applies_in_municipalities": parse_list(row.get("applies_in_municipalities")),
            "type": none_if_blank(row.get("type")) or "unknown",
            "area_label": (row.get("area_label") or "").strip(),
            "service_names": parse_list(row.get("service_names")),
            "value_unit": none_if_blank(row.get("value_unit")) or "none",
            "value_min": none_if_blank(row.get("value_min")),
            "value_max": none_if_blank(row.get("value_max")),
            # 空欄は「要確認」とみなす（確かめていない値を確かなものとして使わない）
            "needs_review": parse_bool(row.get("needs_review"), default=True),
            "review_note": (row.get("review_note") or "").strip(),
            "conditions": {
                "min_age": int(min_age) if min_age else None,
                "residence_required": parse_bool(row.get("residence_required")),
                "needs_driving_history_certificate": parse_bool(
                    row.get("needs_driving_history_certificate")
                ),
                "other": none_if_blank(row.get("other_conditions")),
            },
            "how_to_apply": (row.get("how_to_apply") or "").strip(),
            "source_url": (row.get("source_url") or "").strip(),
            "as_of": none_if_blank(row.get("as_of")),
            "is_sample": parse_bool(row.get("is_sample"), default=False),
        }
    )


class CsvSupportRuleRepository:
    """CSV の支援ルール。本物は data/manual/support_rules.csv、偽物は架空のサンプル。

    ファイルが無い・列名だけ（0件）でもエラーにせず「支援ルール0件（未入力）」とする。
    """

    implemented = True

    def __init__(
        self, storage: Storage, key: str, *, prefecture_wide_code: str, policy: SamplePolicy
    ) -> None:
        self._storage = storage
        self._key = key
        self._prefecture_wide_code = prefecture_wide_code
        self._policy = policy
        self._skipped_samples = 0

    @cached_property
    def _rules(self) -> list[SupportRule]:
        if not self._storage.exists(self._key):
            return []
        rules: list[SupportRule] = []
        seen: set[str] = set()
        for number, row in enumerate(read_csv_rows(self._storage, self._key), start=2):
            if not any((v or "").strip() for v in row.values()):
                continue  # 空行
            try:
                rule = row_to_rule(row)
            except ValueError as e:
                raise describe_error(self._key, number, e) from e
            if rule.support_id in seen:
                raise describe_error(self._key, number, ValueError("support_id が重複"))
            seen.add(rule.support_id)
            if check_sample(self._key, number, rule.is_sample, self._policy):
                rules.append(rule)
            else:
                self._skipped_samples += 1
        return rules

    def find_by_municipality(self, municipality_code: str) -> list[SupportRule]:
        return rules_for_municipality(self._rules, municipality_code, self._prefecture_wide_code)

    def is_empty(self) -> bool:
        return not self._rules

    def describe(self) -> DatasetStatus:
        rules = self._rules
        notes = []
        if not rules:
            notes.append(MSG_EMPTY_TABLE)
        if self._skipped_samples:
            notes.append(f"架空のサンプル {self._skipped_samples} 件は読み込まない")
        review = sum(r.needs_review for r in rules)
        if review:
            notes.append(f"要確認 {review} 件")
        return DatasetStatus(
            name=DATASET_NAME,
            count=len(rules),
            note="、".join(notes) or None,
            needs_review=review > 0,
            is_sample=self._policy is SamplePolicy.ONLY,
        )
