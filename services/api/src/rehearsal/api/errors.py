"""エラーの応答。入力の値（住所・緯度経度）は応答にもログにも入れない。"""

from __future__ import annotations

import logging

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from rehearsal.api.schemas import ErrorResponse, ValidationErrorItem, ValidationErrorResponse

logger = logging.getLogger("rehearsal.api")

UNPROCESSABLE = 422
MSG_DATA_NOT_READY = "必要なデータがまだ取り込まれていません"


class OutsideRegionError(Exception):
    """自宅が対象の地域の外。"""

    def __init__(self, region_name: str) -> None:
        super().__init__(region_name)
        self.region_name = region_name


def _loc(loc: object) -> list[str | int]:
    if not isinstance(loc, (list, tuple)):
        return [str(loc)]
    return [x if isinstance(x, int) else str(x) for x in loc]


def validation_body(errors: list[dict[str, object]]) -> ValidationErrorResponse:
    """FastAPI の検証エラーから、場所・文・種類だけを残す（input と ctx は捨てる）。"""
    return ValidationErrorResponse(
        detail=[
            ValidationErrorItem(
                loc=_loc(e.get("loc")), msg=str(e.get("msg")), type=str(e.get("type"))
            )
            for e in errors
        ]
    )


async def handle_validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    body = validation_body([dict(e) for e in exc.errors()])
    return JSONResponse(status_code=UNPROCESSABLE, content=body.model_dump(mode="json"))


async def handle_data_not_ready(_: Request, exc: Exception) -> JSONResponse:
    """本物のデータがまだ取り込まれていない（pipeline を動かす前）。"""
    logger.warning("data not ready: %s", exc)
    return JSONResponse(
        status_code=503, content=ErrorResponse(detail=MSG_DATA_NOT_READY).model_dump(mode="json")
    )


async def handle_outside_region(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, OutsideRegionError)
    body = ValidationErrorResponse(
        detail=[
            ValidationErrorItem(
                loc=["body", "home"],
                msg=f"自宅が対象の地域（{exc.region_name}）の外です",
                type="outside_region",
            )
        ]
    )
    return JSONResponse(status_code=UNPROCESSABLE, content=body.model_dump(mode="json"))
