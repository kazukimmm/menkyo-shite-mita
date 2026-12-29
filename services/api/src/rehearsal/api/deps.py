"""依存性注入：設定から組み立てた読み込み口を、エンドポイントに渡す。

組み立ては create_app が起動時に1回だけ行い（adapters/factory.py の build_adapters）、
app.state に置く。
テストでは app.dependency_overrides で部品ごとに差し替えられる。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Annotated

from fastapi import Depends, Request

from rehearsal.adapters.factory import Adapters
from rehearsal.api.cache import ResultCache
from rehearsal.api.jobs import JobQueue
from rehearsal.api.precomputed import PrecomputedDemos
from rehearsal.domain import RegionConfig
from rehearsal.domain.rehearsal import RehearsalSettings
from rehearsal.ports import (
    Geocoder,
    MunicipalityResolver,
    PlaceRepository,
    SupportRuleRepository,
)
from rehearsal.ports.routing import RoutingEngine
from rehearsal.settings import Settings


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_adapters(request: Request) -> Adapters:
    adapters: Adapters = request.app.state.adapters
    return adapters


def get_rehearsal_settings(request: Request) -> RehearsalSettings:
    value: RehearsalSettings = request.app.state.rehearsal_settings
    return value


def get_result_cache(request: Request) -> ResultCache:
    cache: ResultCache = request.app.state.result_cache
    return cache


def get_cache_scope(request: Request) -> str:
    scope: str = request.app.state.cache_scope
    return scope


def get_jobs(request: Request) -> JobQueue:
    jobs: JobQueue = request.app.state.jobs
    return jobs


def get_demos(request: Request) -> PrecomputedDemos:
    demos: PrecomputedDemos = request.app.state.demos
    return demos


def get_real_adapters(request: Request) -> Adapters:
    """DATA_MODE=real にしたときの読み込み口（/health の部品の一覧だけに使う）。"""
    adapters: Adapters = request.app.state.real_adapters
    return adapters


AdaptersDep = Annotated[Adapters, Depends(get_adapters)]
RealAdaptersDep = Annotated[Adapters, Depends(get_real_adapters)]


def get_region(adapters: AdaptersDep) -> RegionConfig:
    return adapters.region


def get_routing_engine(adapters: AdaptersDep) -> RoutingEngine:
    return adapters.routing


def get_geocoder(adapters: AdaptersDep) -> Geocoder:
    return adapters.geocoder


def get_place_repository(adapters: AdaptersDep) -> PlaceRepository:
    return adapters.places


def get_support_rule_repository(adapters: AdaptersDep) -> SupportRuleRepository:
    return adapters.support_rules


def get_municipality_resolver(adapters: AdaptersDep) -> MunicipalityResolver:
    return adapters.municipalities


def get_rehearsal_adapters(
    adapters: AdaptersDep,
    routing: Annotated[RoutingEngine, Depends(get_routing_engine)],
    places: Annotated[PlaceRepository, Depends(get_place_repository)],
    support_rules: Annotated[SupportRuleRepository, Depends(get_support_rule_repository)],
    municipalities: Annotated[MunicipalityResolver, Depends(get_municipality_resolver)],
) -> Adapters:
    """計算に使う部品をまとめ直す（部品ごとの差し替えを計算にも効かせる）。"""
    return replace(
        adapters,
        routing=routing,
        places=places,
        support_rules=support_rules,
        municipalities=municipalities,
    )


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
RegionDep = Annotated[RegionConfig, Depends(get_region)]
GeocoderDep = Annotated[Geocoder, Depends(get_geocoder)]
PlacesDep = Annotated[PlaceRepository, Depends(get_place_repository)]
SupportRulesDep = Annotated[SupportRuleRepository, Depends(get_support_rule_repository)]
MunicipalitiesDep = Annotated[MunicipalityResolver, Depends(get_municipality_resolver)]
RehearsalAdaptersDep = Annotated[Adapters, Depends(get_rehearsal_adapters)]
RehearsalSettingsDep = Annotated[RehearsalSettings, Depends(get_rehearsal_settings)]
ResultCacheDep = Annotated[ResultCache, Depends(get_result_cache)]
CacheScopeDep = Annotated[str, Depends(get_cache_scope)]
JobsDep = Annotated[JobQueue, Depends(get_jobs)]
DemosDep = Annotated[PrecomputedDemos, Depends(get_demos)]
