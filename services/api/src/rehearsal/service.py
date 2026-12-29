"""読み込み口（Adapters）から計算の中心に渡す値を集めて、「車なしの1週間」を計算する。"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from rehearsal.adapters.factory import Adapters
from rehearsal.adapters.gtfs_calendar import load_feed_infos, load_service_calendar
from rehearsal.api.convert import Component, ResponseMeta, latest, region_summary, to_response
from rehearsal.api.schemas import DataAsOf, RehearsalResponse
from rehearsal.core.candidates import select_candidates
from rehearsal.core.mesh import home_mesh_center
from rehearsal.core.options import KnownRoutes, suggest_options
from rehearsal.core.rail_fares import unknown_rail_legs
from rehearsal.core.rehearsal import Planners, RehearsalContext, run_rehearsal
from rehearsal.core.routing import merge_itineraries
from rehearsal.core.uncovered_rail import near_uncovered_station
from rehearsal.domain import CarRoute, Itinerary, RegionConfig
from rehearsal.domain.rehearsal import (
    CarQuery,
    GeoPoint,
    RehearsalRequest,
    RehearsalResult,
    RehearsalSettings,
    TripQuery,
)
from rehearsal.planning import DEFAULT_MAX_WORKERS, EnginePlanners, ProgressFn
from rehearsal.rehearsal_config import load_holidays, load_rehearsal_settings
from rehearsal.settings import Settings

logger = logging.getLogger(__name__)


def inside_region(region: RegionConfig, lat: float, lon: float) -> bool:
    b = region.bbox
    return b.south <= lat <= b.north and b.west <= lon <= b.east


def round_home(request: RehearsalRequest) -> RehearsalRequest:
    """家の場所を約 25m の升目の中心に丸める。

    API は丸めた場所で計算する。同じ升目なら同じ結果になるので使い回せ、
    残しておく結果（経路の線の始まり）にも、入力された場所そのものが入らない。
    """
    lat, lon = home_mesh_center(request.home.lat, request.home.lon)
    return request.model_copy(update={"home": GeoPoint(lat=lat, lon=lon)})


def build_context(
    request: RehearsalRequest,
    adapters: Adapters,
    settings: Settings,
    rehearsal_settings: RehearsalSettings,
) -> RehearsalContext:
    region = adapters.region
    home = request.home
    # 行き先を自分で選んだときは、用事と違う種類の所でもよい（通院の用事で診療所を選ぶなど）ので、
    # 種類で絞らずに読む
    chosen = any(e.place_id is not None for e in request.errands)
    categories = None if chosen else {e.category for e in request.errands}
    nearby = adapters.places.find_nearby(
        home.lat,
        home.lon,
        radius_m=rehearsal_settings.candidate_max_distance_m,
        categories=categories,
    )
    nearby_places = [n.place for items in nearby.values() for n in items]
    targets = [
        n.place
        for e in request.errands
        for n in select_candidates(
            nearby_places,
            home,
            e.category,
            limit=rehearsal_settings.candidates_per_category,
            max_distance_m=rehearsal_settings.candidate_max_distance_m,
            place_id=e.place_id,
        )
    ]
    calendar = load_service_calendar(adapters.storage, region)
    municipality = adapters.municipalities.resolve(home.lat, home.lon)
    town = adapters.municipalities.get(municipality) if municipality else None
    return RehearsalContext(
        places=nearby_places,
        support_rules=adapters.support_rules.find_by_municipality(municipality)
        if municipality
        else [],
        support_table_empty=adapters.support_rules.is_empty(),
        taxi_fare=region.taxi_fare,
        home_municipality_code=municipality,
        prefecture_wide_code=region.prefecture_wide_code,
        holidays=load_holidays(settings.config_dir),
        calendar=calendar,
        trip_calendar=adapters.nearby_calendars.near(
            [(home.lat, home.lon), *((p.lat, p.lon) for p in targets)],
            rehearsal_settings.timetable_margin_km,
        )
        if calendar is not None
        else None,
        tz=ZoneInfo(region.timezone),
        home_municipality_name=town.name if town else "",
        prefecture_name=region.name,
        rail_included=region_summary(region).uncovered_rail is None
        or region.handmade_rail is not None,
        rail_fares=adapters.rail_fares.table(),
        on_demand=[s for s in region.on_demand_services if s.municipality_code == municipality],
    )


@dataclass
class RecordingPlanners:
    """求めた経路を覚えておく（条件を変えた案の計算に使い回す）。"""

    inner: Planners
    trips: dict[str, Sequence[Itinerary]] = field(default_factory=dict)
    cars: dict[str, CarRoute | None] = field(default_factory=dict)

    def transit(self, queries: Sequence[TripQuery]) -> Mapping[str, Sequence[Itinerary]]:
        found = self.inner.transit(queries)
        self.trips.update(found)
        return found

    def less_walking(self, queries: Sequence[TripQuery]) -> Mapping[str, Sequence[Itinerary]]:
        if self.inner.less_walking is None:
            return {}
        found = self.inner.less_walking(queries)
        for key, more in found.items():
            self.trips[key] = merge_itineraries(self.trips.get(key, []), more)
        return found

    def car(self, queries: Sequence[CarQuery]) -> Mapping[str, CarRoute | None]:
        found = self.inner.car(queries)
        self.cars.update(found)
        return found

    def planners(self) -> Planners:
        return Planners(transit=self.transit, car=self.car, less_walking=self.less_walking)

    def known(self) -> KnownRoutes:
        return KnownRoutes(transit=self.trips, car=self.cars)


def simulate_in_context(
    request: RehearsalRequest,
    adapters: Adapters,
    settings: Settings,
    rehearsal_settings: RehearsalSettings,
    *,
    max_workers: int = DEFAULT_MAX_WORKERS,
    on_progress: ProgressFn | None = None,
) -> tuple[RehearsalResult, RehearsalContext, RecordingPlanners]:
    context = build_context(request, adapters, settings, rehearsal_settings)
    recording = RecordingPlanners(
        EnginePlanners(
            adapters.routing, max_workers=max_workers, on_progress=on_progress
        ).planners()
    )
    result = run_rehearsal(request, rehearsal_settings, context, recording.planners())
    unknown = unknown_rail_legs(result.legs)
    if unknown:
        # 駅の名前は家の場所の手がかりになるので、件数だけを残す
        logger.warning("鉄道運賃不明：%d 区間", unknown)
    return result, context, recording


def simulate(
    request: RehearsalRequest,
    adapters: Adapters,
    settings: Settings,
    rehearsal_settings: RehearsalSettings | None = None,
    *,
    max_workers: int = DEFAULT_MAX_WORKERS,
) -> RehearsalResult:
    resolved = rehearsal_settings or load_rehearsal_settings(settings.config_dir)
    result, _, _ = simulate_in_context(
        request, adapters, settings, resolved, max_workers=max_workers
    )
    return result


def data_as_of(adapters: Adapters, context: RehearsalContext) -> list[DataAsOf]:
    """計算に使ったデータの時点（時刻表・タクシー運賃・返納支援・行き先）。"""
    region = adapters.region
    items = [
        DataAsOf(
            name=f"時刻表（GTFS）：{feed.publisher or feed.folder}",
            as_of=None,
            version=feed.version,
            valid_from=feed.start,
            valid_to=feed.end,
            is_sample=region.is_sample,
        )
        for feed in load_feed_infos(adapters.storage, region)
    ]
    items.append(
        DataAsOf(
            name=f"タクシー運賃（{region.taxi_fare.source}）",
            as_of=region.taxi_fare.as_of,
            version=None,
            valid_from=None,
            valid_to=None,
            is_sample=region.is_sample,
        )
    )
    rules = context.support_rules
    items.append(
        DataAsOf(
            name="返納支援ルール",
            as_of=latest(r.as_of for r in rules),
            version=None,
            valid_from=None,
            valid_to=None,
            is_sample=any(r.is_sample for r in rules),
        )
    )
    boundaries = region.municipality_boundaries
    if boundaries is not None:
        items.append(
            DataAsOf(
                name=f"行政区域（{boundaries.attribution}）",
                as_of=boundaries.as_of,
                version=boundaries.edition,
                valid_from=None,
                valid_to=None,
                is_sample=region.is_sample,
            )
        )
    if region.community_facilities is not None:
        for data in (region.community_facilities.assembly, region.community_facilities.welfare):
            items.append(
                DataAsOf(
                    name=f"公民館・老人福祉センターの場所（{data.attribution}）",
                    as_of=data.as_of,
                    version=data.edition,
                    valid_from=None,
                    valid_to=None,
                    is_sample=region.is_sample,
                )
            )
    places = adapters.places.describe()
    items.append(
        DataAsOf(
            name=places.name,
            as_of=None,
            version=None,
            valid_from=None,
            valid_to=None,
            is_sample=places.is_sample or any(p.is_sample for p in context.places),
        )
    )
    return items


def response_meta(
    request: RehearsalRequest,
    adapters: Adapters,
    settings: Settings,
    rehearsal_settings: RehearsalSettings,
    context: RehearsalContext,
) -> ResponseMeta:
    return ResponseMeta(
        region=adapters.region,
        settings=rehearsal_settings.model_dump(mode="json"),
        high_cost_yen=rehearsal_settings.high_cost_yen,
        components=[
            Component(name=name, active=c.active, is_fake=c.is_fake)
            for name, c in adapters.components(settings).items()
        ],
        data_as_of=data_as_of(adapters, context),
        support_rules=list(context.support_rules),
        uses_sample_places=any(p.is_sample for p in context.places),
        near_uncovered_station=near_uncovered_station(
            request.home.lat, request.home.lon, adapters.region.uncovered_rail
        ),
    )


def rehearse(
    request: RehearsalRequest,
    adapters: Adapters,
    settings: Settings,
    rehearsal_settings: RehearsalSettings,
    *,
    max_workers: int = DEFAULT_MAX_WORKERS,
    on_progress: ProgressFn | None = None,
) -> RehearsalResponse:
    """API の応答の形で計算する（POST /rehearsal と make demo-results が使う）。"""
    result, context, recording = simulate_in_context(
        request,
        adapters,
        settings,
        rehearsal_settings,
        max_workers=max_workers,
        on_progress=on_progress,
    )
    suggestions = suggest_options(
        request, result, rehearsal_settings, context, recording.known(), recording.inner
    )
    meta = response_meta(request, adapters, settings, rehearsal_settings, context)
    return to_response(result, meta, suggestions)
