"""adapters で共通に使う部品（CSV の読み方・データ置き場の道筋・エラー）。"""

from __future__ import annotations

import csv
import io
from enum import StrEnum

from pydantic import ValidationError

from rehearsal.ports import Storage

# --- データ置き場の道筋（リポジトリのルートから） ---
FIXTURES_DIR = "data/fixtures"
PLACES_SAMPLE = f"{FIXTURES_DIR}/places_sample.csv"
ADDRESSES_SAMPLE = f"{FIXTURES_DIR}/addresses_sample.csv"
SUPPORT_RULES_SAMPLE = f"{FIXTURES_DIR}/support_rules_sample.csv"
MUNICIPALITIES_SAMPLE = f"{FIXTURES_DIR}/municipalities_sample.geojson"
MESHES_SAMPLE = f"{FIXTURES_DIR}/meshes_sample.csv"
# 偽物の経路エンジンが返すシナリオ（OTP の結果を保存したもの。1ファイル1シナリオ）
ROUTING_SCENARIOS_DIR = f"{FIXTURES_DIR}/routing"

SUPPORT_RULES_MANUAL = "data/manual/support_rules.csv"
PLACES_OVERRIDE_MANUAL = "data/manual/places_override.csv"


class SamplePolicy(StrEnum):
    """架空のサンプル（is_sample=true）をどう扱うか。"""

    ONLY = "only"  # fixture：サンプルしか受け付けない（印の付け忘れを見つける）
    EXCLUDE = "exclude"  # real：サンプルは読み込まない


class DataNotReadyError(FileNotFoundError):
    """本物のデータがまだ取り込まれていない（pipeline を動かせば入る）。"""


class DataFileError(ValueError):
    """データファイルの中身が読めない。住所や座標はメッセージに入れない。"""


def require_data(storage: Storage, key: str, what: str, hint: str = "") -> None:
    """データのファイルが無ければ、何をすればよいかの分かるエラーにする。"""
    if not storage.exists(key):
        raise DataNotReadyError(f"{what}のデータがありません：{key}。{hint}".rstrip("。") + "。")


def parse_bool(value: str | None, *, default: bool | None = None) -> bool | None:
    if value is None or value.strip() == "":
        return default
    v = value.strip().lower()
    if v in {"true", "1", "yes", "y", "はい", "○"}:
        return True
    if v in {"false", "0", "no", "n", "いいえ", "×"}:
        return False
    raise ValueError(f"真偽値ではありません：{value}")


def parse_list(value: str | None) -> list[str]:
    """「|」区切りの一覧。"""
    if not value:
        return []
    return [v.strip() for v in value.split("|") if v.strip()]


def none_if_blank(value: str | None) -> str | None:
    return None if value is None or value.strip() == "" else value.strip()


def read_csv_rows(storage: Storage, key: str) -> list[dict[str, str]]:
    """CSV（UTF-8、BOM 可、# で始まる行はコメント）を読む。"""
    text = storage.read_bytes(key).decode("utf-8-sig")
    lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    return list(csv.DictReader(io.StringIO("\n".join(lines))))


def describe_error(key: str, row_number: int, error: Exception) -> DataFileError:
    if isinstance(error, ValidationError):
        fields = ", ".join(".".join(str(p) for p in e["loc"]) for e in error.errors())
        return DataFileError(f"{key} の {row_number} 行目が読めません（項目：{fields}）")
    return DataFileError(f"{key} の {row_number} 行目が読めません（{error}）")


def check_sample(key: str, row_number: int, is_sample: bool, policy: SamplePolicy) -> bool:
    """このまま使ってよい行か。fixture で印の無い行はエラーにする。"""
    if policy is SamplePolicy.ONLY and not is_sample:
        raise DataFileError(f"{key} の {row_number} 行目に is_sample=true（架空）の印がありません")
    return not (policy is SamplePolicy.EXCLUDE and is_sample)
