"""API のエンドポイント。形は packages/contracts/openapi.yaml（正本）に合わせる。

ログには処理時間と件数だけを出す。住所の文字列・緯度経度は出さない。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status

from rehearsal.adapters.gtfs_calendar import load_feed_states
from rehearsal.api.cache import cache_key
from rehearsal.api.convert import to_geocode_candidate, to_place, to_support_rule
from rehearsal.api.deps import (
    AdaptersDep,
    CacheScopeDep,
    DemosDep,
    GeocoderDep,
    JobsDep,
    MunicipalitiesDep,
    PlacesDep,
    RealAdaptersDep,
    RegionDep,
    RehearsalAdaptersDep,
    RehearsalSettingsDep,
    ResultCacheDep,
    SettingsDep,
    SupportRulesDep,
)
from rehearsal.api.errors import OutsideRegionError
from rehearsal.api.jobs import BUSY_RETRY_AFTER_S, MSG_BUSY, MSG_FAILED, BusyError, Job
from rehearsal.api.schemas import (
    DemosResponse,
    ErrorResponse,
    FeedOut,
    FeedsResponse,
    GeocodeResponse,
    HealthResponse,
    PlacesResponse,
    RehearsalJob,
    RehearsalResponse,
    SupportResponse,
    ValidationErrorResponse,
)
from rehearsal.api.status import build_health
from rehearsal.domain import PlaceCategory
from rehearsal.domain.rehearsal import RehearsalRequest
from rehearsal.planning import ProgressFn
from rehearsal.service import inside_region, rehearse, round_home

logger = logging.getLogger("rehearsal.api")

VALIDATION: dict[int | str, dict[str, Any]] = {
    422: {"model": ValidationErrorResponse, "description": "入力が正しくない"},
    429: {"model": ErrorResponse, "description": "同じ接続元からの呼び出しが多すぎる"},
}
NOT_READY: dict[int | str, dict[str, Any]] = {
    503: {"model": ErrorResponse, "description": "必要なデータがまだ取り込まれていない"}
}
# 仮: 行き先の探す範囲の上限（docs/open-questions.md #30）
MAX_PLACES_RADIUS_M = 30000
MAX_PLACES_LIMIT = 50
DEFAULT_PLACES_LIMIT = 10
GEOCODE_QUERY_MAX = 200
# POST /rehearsal が結果を待つ上限（秒）。proxy の待ち時間（deploy/proxy/Caddyfile）より短くする
SYNC_WAIT_S = 600.0

router = APIRouter()


def _ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000


@router.get(
    "/geocode",
    response_model=GeocodeResponse,
    operation_id="geocode",
    tags=["lookup"],
    summary="住所の文字列から候補を探す",
    responses=VALIDATION,
)
def geocode(
    q: Annotated[str, Query(min_length=1, max_length=GEOCODE_QUERY_MAX)],
    geocoder: GeocoderDep,
) -> GeocodeResponse:
    started = time.perf_counter()
    candidates = [to_geocode_candidate(c) for c in geocoder.search(q)]
    logger.info("geocode candidates=%d %.0fms", len(candidates), _ms(started))
    return GeocodeResponse(candidates=candidates)


@router.get(
    "/feeds",
    response_model=FeedsResponse,
    operation_id="listFeeds",
    tags=["lookup"],
    summary="時刻表の一覧（使っているもの・対象外のもの）",
    responses={429: VALIDATION[429]},
)
def list_feeds(adapters: AdaptersDep) -> FeedsResponse:
    region = adapters.region
    return FeedsResponse(
        feeds=[
            FeedOut(**f.model_dump(), is_sample=region.is_sample)
            for f in load_feed_states(adapters.storage, region)
        ]
    )


@router.get(
    "/places",
    response_model=PlacesResponse,
    operation_id="listPlaces",
    tags=["lookup"],
    summary="近くの行き先",
    responses={**VALIDATION, **NOT_READY},
)
def list_places(
    lat: Annotated[float, Query(ge=-90, le=90)],
    lon: Annotated[float, Query(ge=-180, le=180)],
    places: PlacesDep,
    rehearsal_settings: RehearsalSettingsDep,
    category: PlaceCategory | None = None,
    radius_m: Annotated[float | None, Query(gt=0, le=MAX_PLACES_RADIUS_M)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PLACES_LIMIT)] = DEFAULT_PLACES_LIMIT,
) -> PlacesResponse:
    started = time.perf_counter()
    found = places.find_nearby(
        lat,
        lon,
        radius_m=radius_m or rehearsal_settings.candidate_max_distance_m,
        categories=[category] if category else None,
        limit_per_category=limit,
    )
    items = [to_place(n) for c in PlaceCategory for n in found.get(c, [])]
    logger.info("places count=%d %.0fms", len(items), _ms(started))
    return PlacesResponse(places=items)


CANNOT_CALCULATE: dict[int | str, dict[str, Any]] = {
    503: {"model": ErrorResponse, "description": "計算できない・順番待ちがいっぱい"}
}


def busy() -> HTTPException:
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        MSG_BUSY,
        headers={"Retry-After": str(BUSY_RETRY_AFTER_S)},
    )


@dataclass(frozen=True)
class Calculator:
    """計算の受付口。残っている結果を探し、無ければ順番待ちの列に入れる。"""

    adapters: RehearsalAdaptersDep
    settings: SettingsDep
    rehearsal_settings: RehearsalSettingsDep
    cache: ResultCacheDep
    scope: CacheScopeDep
    jobs: JobsDep
    demos: DemosDep

    def submit(self, body: RehearsalRequest) -> Job:
        started = time.perf_counter()
        region = self.adapters.region
        if not inside_region(region, body.home.lat, body.home.lon):
            raise OutsideRegionError(region.name)
        # ここから先は丸めた場所だけを使う（入力された場所は、ジョブにも結果にも残さない）
        request = round_home(body)
        key = cache_key(request, scope=self.scope)
        for name, found in (("demo", self.demos.get(key)), ("hit", self.cache.get(key))):
            if found is not None:
                _log_rehearsal(found, name, started)
                return self.jobs.add_finished(key, found)

        def run(on_progress: ProgressFn) -> RehearsalResponse:
            begun = time.perf_counter()
            response = rehearse(
                request,
                self.adapters,
                self.settings,
                self.rehearsal_settings,
                max_workers=self.settings.otp_parallel,
                on_progress=on_progress,
            )
            self.cache.put(key, response)
            _log_rehearsal(response, "miss", begun)
            return response

        try:
            return self.jobs.submit(key, run)
        except BusyError:
            raise busy() from None


CalculatorDep = Annotated[Calculator, Depends()]


@router.post(
    "/rehearsal",
    response_model=RehearsalResponse,
    operation_id="runRehearsal",
    tags=["rehearsal"],
    summary="車なしの1週間を計算する",
    responses={**VALIDATION, **CANNOT_CALCULATE},
)
def run_rehearsal(body: RehearsalRequest, calculator: CalculatorDep) -> RehearsalResponse:
    job = calculator.submit(body)
    try:
        calculator.jobs.wait(job, SYNC_WAIT_S)
    except BusyError:
        raise busy() from None
    if job.result is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, job.error or MSG_FAILED)
    return job.result


@router.post(
    "/rehearsal/jobs",
    response_model=RehearsalJob,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="createRehearsalJob",
    tags=["rehearsal"],
    summary="計算を受け付ける",
    responses={**VALIDATION, **CANNOT_CALCULATE},
)
def create_rehearsal_job(body: RehearsalRequest, calculator: CalculatorDep) -> RehearsalJob:
    return calculator.jobs.view_of(calculator.submit(body))


@router.get(
    "/rehearsal/jobs/{job_id}",
    response_model=RehearsalJob,
    operation_id="getRehearsalJob",
    tags=["rehearsal"],
    summary="計算の様子と結果",
    responses={
        404: {"model": ErrorResponse, "description": "その計算は無い"},
        422: VALIDATION[422],
    },
)
def get_rehearsal_job(
    job_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{16,64}$")], jobs: JobsDep
) -> RehearsalJob:
    job = jobs.view(job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "その計算は見つかりません")
    return job


@router.get(
    "/demos",
    response_model=DemosResponse,
    operation_id="listDemos",
    tags=["rehearsal"],
    summary="見本の住所の一覧",
    responses={429: VALIDATION[429]},
)
def list_demos(demos: DemosDep) -> DemosResponse:
    return DemosResponse(demos=demos.homes)


def _log_rehearsal(response: RehearsalResponse, cache: str, started: float) -> None:
    visits = sum(len(d.visits) for d in response.week)
    logger.info(
        "rehearsal errands=%d visits=%d legs=%d cache=%s %.0fms",
        len(response.errands),
        visits,
        len(response.legs),
        cache,
        _ms(started),
    )


@router.get(
    "/support",
    response_model=SupportResponse,
    operation_id="listSupport",
    tags=["lookup"],
    summary="返納支援の一覧",
    responses={**VALIDATION, **NOT_READY},
)
def list_support(
    municipality_code: Annotated[str, Query(pattern=r"^\d{5}$")],
    support_rules: SupportRulesDep,
    municipalities: MunicipalitiesDep,
    region: RegionDep,
) -> SupportResponse:
    started = time.perf_counter()
    rules = support_rules.find_by_municipality(municipality_code)
    municipality = municipalities.get(municipality_code)
    out = [to_support_rule(r, region.prefecture_wide_code) for r in rules]
    logger.info("support rules=%d %.0fms", len(out), _ms(started))
    return SupportResponse(
        municipality_code=municipality_code,
        municipality_name=municipality.name if municipality else None,
        table_empty=support_rules.is_empty(),
        needs_review=any(r.needs_review for r in rules),
        is_sample=any(r.is_sample for r in rules),
        rules=out,
    )


@router.get(
    "/health",
    response_model=HealthResponse,
    operation_id="getHealth",
    tags=["status"],
    summary="生存確認と設定の状態",
)
def health(
    settings: SettingsDep, adapters: AdaptersDep, real_adapters: RealAdaptersDep, demos: DemosDep
) -> HealthResponse:
    return build_health(settings, adapters, real_adapters, demos)
