"""API のログ。処理時間と件数だけを出し、住所・緯度経度（問い合わせの文字列）は出さない。"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import Response

logger = logging.getLogger("rehearsal.api")

ACCESS_LOGGER = "uvicorn.access"
# 外へ問い合わせるときの URL（住所・緯度経度を含む）を INFO で出すライブラリ。警告以上だけにする
QUIET_LOGGERS = ("httpx", "httpcore", "urllib3", "botocore")


def strip_query(path: str) -> str:
    """「/geocode?q=…」→「/geocode」。"""
    return path.split("?", 1)[0]


class RedactQueryFilter(logging.Filter):
    """uvicorn のアクセスログから、問い合わせの文字列（?以降）と接続元を消す。"""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        # uvicorn のアクセスログは (接続元, メソッド, パス, HTTP の版, 状態コード)
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            record.args = ("-", args[1], strip_query(args[2]), args[3], args[4])
        return True


def install_log_redaction() -> None:
    """アクセスログから問い合わせの文字列を消し、外への問い合わせの URL を出さないようにする。"""
    access = logging.getLogger(ACCESS_LOGGER)
    if not any(isinstance(f, RedactQueryFilter) for f in access.filters):
        access.addFilter(RedactQueryFilter())
    for name in QUIET_LOGGERS:
        quiet = logging.getLogger(name)
        if quiet.getEffectiveLevel() < logging.WARNING:
            quiet.setLevel(logging.WARNING)


async def log_timing(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """リクエストごとに「メソッド パス 状態 ミリ秒」だけを出す（問い合わせの文字列は出さない）。"""
    started = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - started) * 1000
    logger.info(
        "%s %s %d %.0fms", request.method, request.url.path, response.status_code, elapsed_ms
    )
    return response
