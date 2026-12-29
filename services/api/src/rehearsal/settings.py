"""環境変数の読み込み（pydantic-settings）。

すべての項目に既定値があるので、``.env`` が無くても空欄でも起動できる。
空欄（``OTP_URL=``）は「未設定」として扱い、既定値を使う。
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from rehearsal.domain.region import RegionConfig
from rehearsal.regions import load_region_for_settings

# CPU 1つあたり、OTP に同時に問い合わせる数（測った値は docs/perf.md）
OTP_REQUESTS_PER_CPU = 2
_ROOT_MARKER = Path("config") / "regions"
# CORS_ALLOW_ORIGINS が空のときに許可する、手元の画面の開発サーバー（vite dev / preview）
DEV_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
)


def find_repo_root(start: Path | None = None) -> Path:
    """``config/regions`` を含むフォルダ（リポジトリのルート）を探す。

    ``REHEARSAL_ROOT`` があればそれを使う。無ければ今いるフォルダから上へたどる。
    見つからなければ今いるフォルダを返す。
    """
    env_root = os.environ.get("REHEARSAL_ROOT")
    if env_root:
        return Path(env_root)
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (candidate / _ROOT_MARKER).is_dir():
            return candidate
    return here


class Settings(BaseSettings):
    """アプリ全体の設定。項目名は環境変数名を小文字にしたもの。"""

    model_config = SettingsConfigDict(
        env_file=find_repo_root() / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
    )

    # データと地域
    data_mode: Literal["fixture", "real"] = "fixture"
    # 空欄なら config/defaults.yaml の既定（DATA_MODE ごと）を使う
    region: str | None = None

    # 外部とつながる部分
    routing_engine: Literal["fake", "otp"] = "fake"
    otp_url: str | None = None
    # OTP（java）のヒープの上限（例 2g）。pipeline の otp build / up が使う
    otp_heap: str = "2g"
    geocoder: Literal["fixture", "gsi"] = "fixture"
    support_rules_source: Literal["csv"] = "csv"
    # 公開先は1台のサーバー。本番もディスクを使う（S3 は作らない。docs/open-questions.md #40）
    storage: Literal["local"] = "local"

    # 鍵（値はログにも応答にも出さない）
    odpt_api_key: SecretStr | None = None
    reinfolib_api_key: SecretStr | None = None

    # API
    # 画面のドメイン（カンマ区切り）。空なら開発用に localhost の画面だけを許可する
    cors_allow_origins: str | None = None
    # 計算結果の置き場。memory = API のメモリ（同じ条件を数分間使い回す） / disk = ディスク
    # （データの版が変わるまで使い回す。消えても作り直せる） / none = 置かない
    result_cache: Literal["memory", "disk", "none"] = "memory"
    # disk のときの置き場（リポジトリのルートから）と、大きさの上限（超えたら古いものから消す）
    result_cache_dir: str = "var/cache/results"
    result_cache_max_mb: int = Field(default=500, ge=1)
    # 仮: 5分（docs/open-questions.md #30）
    result_cache_ttl_seconds: int = Field(default=300, ge=0, le=86400)

    # 計算に使う CPU の数。同時に動かす計算の数と、OTP への同時の問い合わせの数を、ここから決める
    server_cpus: int = Field(default=2, ge=1, le=64)
    # 仮: 順番待ちの上限。超えたら「混み合っています」と断る
    max_waiting_rehearsals: int = Field(default=20, ge=0)

    # 同じ接続元の IP から 5 分に受ける回数の上限（0 なら制限しない）
    rate_limit_per_5_minutes: int = Field(default=0, ge=0)
    # X-Forwarded-For を信じてよい中継の IP・範囲（カンマか空白区切り）。空なら信じない
    trusted_proxies: str | None = None

    # AWS
    aws_account_id: str | None = None
    aws_region: str = "ap-northeast-1"

    @property
    def otp_parallel(self) -> int:
        """OTP に同時に問い合わせる数（計算をまたいだ合計）。"""
        return self.server_cpus * OTP_REQUESTS_PER_CPU

    @property
    def cors_origins(self) -> list[str]:
        """CORS で許可するドメイン。空なら開発用の localhost（画面の開発サーバー）。"""
        if self.cors_allow_origins:
            return [o.strip().rstrip("/") for o in self.cors_allow_origins.split(",") if o.strip()]
        return list(DEV_CORS_ORIGINS)

    @property
    def repo_root(self) -> Path:
        return find_repo_root()

    @property
    def config_dir(self) -> Path:
        return self.repo_root / "config"

    @property
    def regions_dir(self) -> Path:
        return self.repo_root / _ROOT_MARKER

    def load_region(self) -> RegionConfig:
        """この設定で使う地域を読む（REGION が空なら DATA_MODE ごとの既定）。"""
        return load_region_for_settings(self.region, self.data_mode, self.config_dir)


# 状態の報告に使う環境変数の名前（.env.example のうち API・pipeline が使うもの）
TRACKED_ENV_NAMES: tuple[str, ...] = (
    "DATA_MODE",
    "REGION",
    "ROUTING_ENGINE",
    "OTP_URL",
    "OTP_HEAP",
    "GEOCODER",
    "SUPPORT_RULES_SOURCE",
    "STORAGE",
    "CORS_ALLOW_ORIGINS",
    "RESULT_CACHE",
    "RESULT_CACHE_TTL_SECONDS",
    "RESULT_CACHE_DIR",
    "RESULT_CACHE_MAX_MB",
    "SERVER_CPUS",
    "MAX_WAITING_REHEARSALS",
    "RATE_LIMIT_PER_5_MINUTES",
    "TRUSTED_PROXIES",
    "ODPT_API_KEY",
    "REINFOLIB_API_KEY",
    "AWS_ACCOUNT_ID",
    "AWS_REGION",
)


@lru_cache
def get_settings() -> Settings:
    """設定を1回だけ読み込んで使い回す。"""
    return Settings()
