"""/health の応答を作る。"""

from __future__ import annotations

from typing import Literal

from rehearsal.adapters.factory import Adapters
from rehearsal.adapters.real_parts import real_parts, unimplemented_adapters
from rehearsal.api.convert import region_summary
from rehearsal.api.precomputed import PrecomputedDemos
from rehearsal.api.schemas import (
    ApiKeys,
    Components,
    ComponentStatus,
    DatasetStatus,
    HealthResponse,
    RealPart,
)
from rehearsal.ports import RoutingTimeoutError, RoutingUnavailableError
from rehearsal.settings import Settings
from rehearsal.status import api_key_status, unset_env_names


def routing_status(routing: ComponentStatus, adapters: Adapters) -> Literal["ok", "degraded"]:
    """OTP を選んでいるのに使えないあいだは degraded。外からの死活監視はこれを見る。

    混んでいて時間切れになっただけなら ok のまま（止まってはいない）。
    """
    if routing.selected != "otp":
        return "ok"
    if routing.active != "otp":
        return "degraded"
    try:
        adapters.routing.check()
    except RoutingTimeoutError:
        return "ok"
    except RoutingUnavailableError:
        return "degraded"
    return "ok"


def build_health(
    settings: Settings, adapters: Adapters, real_adapters: Adapters, demos: PrecomputedDemos
) -> HealthResponse:
    """real_adapters は DATA_MODE=real にしたときの読み込み口（real_parts の一覧に使う）。"""
    region = adapters.region
    components = {
        name: ComponentStatus(
            setting=c.setting,
            selected=c.selected,
            active=c.active,
            is_fake=c.is_fake,
            warning=c.warning,
        )
        for name, c in adapters.components(settings).items()
    }
    return HealthResponse(
        status=routing_status(components["routing"], adapters),
        region=region_summary(region),
        components=Components(**components),
        api_keys=ApiKeys(**api_key_status(settings)),
        unset=unset_env_names(settings),
        datasets=[
            DatasetStatus(**d.model_dump()) for d in [*adapters.datasets(), *demos.describe()]
        ],
        real_parts=[RealPart(**p.model_dump()) for p in real_parts(real_adapters)],
        unimplemented=unimplemented_adapters(),
    )
