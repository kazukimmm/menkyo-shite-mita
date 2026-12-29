"""設定から「各部分が偽物か本物か」を決め、起動時のログを出す。

本物を選んでも必要な値（URL）が無ければ偽物に戻し、警告を付ける（落とさない）。
鍵の値は扱わず、設定済みかどうかだけを返す。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from rehearsal.domain import DatasetStatus
from rehearsal.regions import resolve_region_id
from rehearsal.settings import TRACKED_ENV_NAMES, Settings

# 環境変数ごとに「空欄のとき何で動くか」。ここに無いものは偽物（サンプル）で動く
_DEFAULT_NOTES: dict[str, str] = {
    "REGION": "DATA_MODE に合わせた既定の地域 {region} で動作中",
    "SUPPORT_RULES_SOURCE": "既定の csv を使用",
    "OTP_HEAP": "既定値を使用",
    "STORAGE": "既定の local（ディスク）を使用",
    "AWS_REGION": "既定値 {aws_region} を使用",
    **dict.fromkeys(
        (
            "RESULT_CACHE",
            "RESULT_CACHE_TTL_SECONDS",
            "RESULT_CACHE_DIR",
            "RESULT_CACHE_MAX_MB",
            "SERVER_CPUS",
            "MAX_WAITING_REHEARSALS",
        ),
        "既定値を使用",
    ),
    "AWS_ACCOUNT_ID": "AWS へのデプロイなしで動作中",
}


@dataclass(frozen=True)
class ComponentStatus:
    setting: str
    selected: str
    active: str
    is_fake: bool
    warning: str | None = None


def resolve_components(settings: Settings) -> dict[str, ComponentStatus]:
    """外部とつながる各部分について、実際に使う側（偽物か本物か）を決める。"""
    if settings.routing_engine == "otp" and not settings.otp_url:
        routing = ComponentStatus(
            "ROUTING_ENGINE",
            "otp",
            "fake",
            True,
            "ROUTING_ENGINE=otp ですが OTP_URL が未設定のため偽物で動作中",
        )
    else:
        routing = ComponentStatus(
            "ROUTING_ENGINE",
            settings.routing_engine,
            settings.routing_engine,
            settings.routing_engine == "fake",
        )

    # 返納支援と置き場は、本番も csv・local。偽物かどうかは、架空のサンプルを読むかで決まる
    fixture = settings.data_mode == "fixture"
    if settings.data_mode == "real" and settings.geocoder == "fixture":
        geocoder = ComponentStatus(
            "GEOCODER",
            "fixture",
            "none",
            True,
            "DATA_MODE=real ではサンプル住所を使わないため住所検索なし"
            "（GEOCODER=gsi にしてください）",
        )
    else:
        geocoder = ComponentStatus(
            "GEOCODER", settings.geocoder, settings.geocoder, settings.geocoder == "fixture"
        )

    return {
        "data": ComponentStatus(
            "DATA_MODE",
            settings.data_mode,
            settings.data_mode,
            fixture,
        ),
        "routing": routing,
        "geocoder": geocoder,
        "support_rules": ComponentStatus(
            "SUPPORT_RULES_SOURCE",
            settings.support_rules_source,
            settings.support_rules_source,
            fixture,
        ),
        "storage": ComponentStatus("STORAGE", settings.storage, settings.storage, fixture),
    }


def api_key_status(settings: Settings) -> dict[str, bool]:
    """鍵が設定済みかどうか（値は返さない）。"""
    return {
        "ODPT_API_KEY": settings.odpt_api_key is not None,
        "REINFOLIB_API_KEY": settings.reinfolib_api_key is not None,
    }


def unset_env_names(settings: Settings) -> list[str]:
    """空欄（未設定）で既定値を使っている環境変数の名前。"""
    return [name for name in TRACKED_ENV_NAMES if name.lower() not in settings.model_fields_set]


def startup_messages(
    settings: Settings, components: dict[str, ComponentStatus] | None = None
) -> list[str]:
    """起動時に出すログの文面。住所や鍵の値は含めない。

    components を渡せば、起動時に決まった状態（OTP に繋がらず偽物に戻したなど）を使う。
    """
    components = components or resolve_components(settings)
    region_id = resolve_region_id(settings.region, settings.data_mode, settings.config_dir)
    values = {"region": region_id, "aws_region": settings.aws_region}
    messages = [
        f"未設定：{name}（{_DEFAULT_NOTES.get(name, '偽物で動作中').format(**values)}）"
        for name in unset_env_names(settings)
    ]
    messages += [c.warning for c in components.values() if c.warning]
    return messages


def log_startup_status(
    settings: Settings,
    logger: logging.Logger,
    components: dict[str, ComponentStatus] | None = None,
) -> None:
    components = components or resolve_components(settings)
    for message in startup_messages(settings, components):
        logger.warning(message)
    for name, component in components.items():
        kind = "偽物" if component.is_fake else "本物"
        logger.info("%s: %s（%s）", name, component.active, kind)


def log_datasets(datasets: list[DatasetStatus], logger: logging.Logger) -> None:
    """各データの件数と注意書き（座標や住所は出さない）。"""
    for d in datasets:
        count = "?" if d.count is None else f"{d.count}件"
        sample = "（架空 SAMPLE）" if d.is_sample else ""
        note = f"：{d.note}" if d.note else ""
        level = (
            logging.WARNING if d.count is None or d.needs_review or d.count == 0 else logging.INFO
        )
        logger.log(level, "データ %s %s%s%s", d.name, count, sample, note)
