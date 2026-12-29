"""FastAPI アプリ。API の形は packages/contracts/openapi.yaml が正本。

起動時に設定から読み込み口（経路計算・住所検索・行き先・返納支援・行政区域）を組み立て、
エンドポイントには依存性注入（rehearsal/api/deps.py）で渡す。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from rehearsal import __version__
from rehearsal.adapters.common import DataNotReadyError
from rehearsal.adapters.factory import Adapters, build_adapters
from rehearsal.adapters.real_parts import real_mode_adapters
from rehearsal.api.cache import ResultCache, base_scope, build_result_cache, full_scope
from rehearsal.api.errors import (
    OutsideRegionError,
    handle_data_not_ready,
    handle_outside_region,
    handle_validation_error,
)
from rehearsal.api.jobs import JobQueue
from rehearsal.api.logs import install_log_redaction, log_timing
from rehearsal.api.precomputed import load_precomputed, load_release_id
from rehearsal.api.rate_limit import RateLimiter, parse_networks, rate_limit_middleware
from rehearsal.api.routes import router
from rehearsal.domain.rehearsal import RehearsalSettings
from rehearsal.rehearsal_config import load_rehearsal_settings
from rehearsal.settings import Settings, get_settings
from rehearsal.status import log_datasets, log_startup_status

logger = logging.getLogger("rehearsal")

DESCRIPTION = (
    "免許返納リハーサルの API。偽物やサンプルデータで計算したときは、"
    "結果の assumptions に書く（画面に「サンプルデータで表示中」と出す）。"
)


def create_app(
    settings: Settings | None = None,
    adapters: Adapters | None = None,
    *,
    rehearsal_settings: RehearsalSettings | None = None,
    result_cache: ResultCache | None = None,
) -> FastAPI:
    """アプリを作る。テストでは設定・読み込み口・置き場を渡して差し替える。"""
    install_log_redaction()
    resolved = settings or get_settings()
    adapters = adapters or build_adapters(resolved)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        install_log_redaction()
        log_startup_status(resolved, logger, adapters.components(resolved))
        log_datasets([*adapters.datasets(), *app.state.demos.describe()], logger)
        if resolved.cors_allow_origins is None:
            logger.info(
                "CORS：CORS_ALLOW_ORIGINS が未設定のため、手元の画面（localhost）だけを許可"
            )
        yield

    app = FastAPI(
        title="免許返納リハーサル API",
        version=__version__,
        description=DESCRIPTION,
        lifespan=lifespan,
        separate_input_output_schemas=False,
    )
    app.state.settings = resolved
    app.state.adapters = adapters
    app.state.real_adapters = real_mode_adapters(resolved, adapters)
    app.state.rehearsal_settings = rehearsal_settings or load_rehearsal_settings(
        resolved.config_dir
    )
    release_id = load_release_id(adapters.storage)
    base = base_scope(adapters, resolved)
    app.state.result_cache = (
        result_cache if result_cache is not None else build_result_cache(resolved, release_id)
    )
    app.state.cache_scope = full_scope(base, release_id)
    app.state.demos = load_precomputed(
        adapters.storage,
        release_id=release_id,
        base_scope=base,
        scope=app.state.cache_scope,
        order=[h.id for h in adapters.region.demo_homes],
    )
    app.state.jobs = JobQueue(
        max_running=resolved.server_cpus, max_waiting=resolved.max_waiting_rehearsals
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    if resolved.rate_limit_per_5_minutes > 0:
        limiter = RateLimiter(resolved.rate_limit_per_5_minutes)
        app.middleware("http")(
            rate_limit_middleware(limiter, parse_networks(resolved.trusted_proxies))
        )
    app.middleware("http")(log_timing)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(OutsideRegionError, handle_outside_region)
    app.add_exception_handler(DataNotReadyError, handle_data_not_ready)
    app.include_router(router)
    return app


logging.basicConfig(level=logging.INFO, format="%(levelname)s:     [%(name)s] %(message)s")
app = create_app()
