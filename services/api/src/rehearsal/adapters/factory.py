"""設定（DATA_MODE・ROUTING_ENGINE・GEOCODER・SUPPORT_RULES_SOURCE・STORAGE）から読み込み口を作る工場。

どの実装を使うかはここだけで決める。
呼び出し側は Adapters の各項目（ports のインターフェース）を使う。
DATA_MODE=real のときは data/fixtures を一切読まない。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property

import httpx

from rehearsal.adapters.common import (
    ADDRESSES_SAMPLE,
    MESHES_SAMPLE,
    MUNICIPALITIES_SAMPLE,
    PLACES_SAMPLE,
    ROUTING_SCENARIOS_DIR,
    SUPPORT_RULES_MANUAL,
    SUPPORT_RULES_SAMPLE,
    SamplePolicy,
)
from rehearsal.adapters.geocoder import FixtureGeocoder, GsiGeocoder, UnavailableGeocoder
from rehearsal.adapters.gtfs_calendar import NearbyCalendars
from rehearsal.adapters.meshes import CsvMeshRepository, RealMeshRepository
from rehearsal.adapters.municipalities import GeoJsonMunicipalityResolver
from rehearsal.adapters.places import CsvPlaceRepository
from rehearsal.adapters.rail_fares import CsvRailFares, NoRailFares
from rehearsal.adapters.routing import FakeRoutingEngine, OtpRoutingEngine
from rehearsal.adapters.storage import LocalStorage
from rehearsal.adapters.support_rules import CsvSupportRuleRepository
from rehearsal.data_files import (
    MESHES_KEY,
    MUNICIPALITIES_KEY,
    PIPELINE_DIR,
    PLACES_KEY,
    RAIL_FARES_KEY,
    region_key,
)
from rehearsal.domain import DatasetStatus, RegionConfig
from rehearsal.ports import (
    Describable,
    Geocoder,
    MeshRepository,
    MunicipalityResolver,
    PlaceRepository,
    RailFareRepository,
    RoutingEngine,
    RoutingUnavailableError,
    Storage,
    SupportRuleRepository,
)
from rehearsal.settings import Settings
from rehearsal.status import ComponentStatus, resolve_components


@dataclass(frozen=True)
class Adapters:
    region: RegionConfig
    storage: Storage
    places: PlaceRepository
    support_rules: SupportRuleRepository
    municipalities: MunicipalityResolver
    geocoder: Geocoder
    meshes: MeshRepository
    routing: RoutingEngine
    rail_fares: RailFareRepository = field(default_factory=NoRailFares)
    # 起動時に決まった状態（OTP に繋がらず偽物に戻したなど）。
    # 設定だけで決まる状態を上書きする
    overrides: dict[str, ComponentStatus] = field(default_factory=dict)

    @cached_property
    def nearby_calendars(self) -> NearbyCalendars:
        return NearbyCalendars(self.storage, self.region)

    def components(self, settings: Settings) -> dict[str, ComponentStatus]:
        """各部分の実際の状態（/health と起動ログで使う）。"""
        return {**resolve_components(settings), **self.overrides}

    def sources(self) -> list[tuple[str, Describable]]:
        """データを読む部品（置き場のほか全部）と、その呼び名。"""
        # 鉄道の運賃表を決めていない地域では、状態の一覧に出さない（足りないデータに見えないように）
        rail: list[tuple[str, Describable]] = (
            [] if isinstance(self.rail_fares, NoRailFares) else [("鉄道の運賃", self.rail_fares)]
        )
        return [
            ("行政区域", self.municipalities),
            ("行き先", self.places),
            ("返納支援ルール", self.support_rules),
            ("住所検索", self.geocoder),
            ("250m メッシュ", self.meshes),
            ("経路計算", self.routing),
            *rail,
        ]

    def datasets(self) -> list[DatasetStatus]:
        """各データの状態。読めないものは落とさず、理由を note に入れる。"""
        result = []
        for name, source in self.sources():
            try:
                result.append(source.describe())
            except Exception as e:
                result.append(DatasetStatus(name=name, count=None, note=str(e)))
        return result


def build_storage(settings: Settings) -> Storage:
    """リポジトリのルート。pipeline の成果物は、その下の var/storage を読む。"""
    return LocalStorage(settings.repo_root)


def build_pipeline_storage(settings: Settings) -> Storage:
    """pipeline の置き場（var/storage）。"""
    return LocalStorage(settings.repo_root / PIPELINE_DIR)


def build_routing(
    settings: Settings,
    region: RegionConfig,
    storage: Storage,
    *,
    http_client: httpx.Client | None = None,
) -> tuple[RoutingEngine, ComponentStatus | None]:
    """ROUTING_ENGINE から経路エンジンを作る。

    otp を選んでも OTP_URL が空、または OTP に繋がらなければ偽物に戻し、
    その状態を返す（落とさない）。
    偽物は DATA_MODE=fixture のときだけシナリオ（data/fixtures/routing）を読む。
    """
    fixture = settings.data_mode == "fixture"
    fake = (
        FakeRoutingEngine.from_storage(
            storage, ROUTING_SCENARIOS_DIR, timezone=region.timezone, policy=SamplePolicy.ONLY
        )
        if fixture
        else FakeRoutingEngine([], timezone=region.timezone)
    )
    component = resolve_components(settings)["routing"]
    if component.active != "otp" or not settings.otp_url:
        return fake, None
    otp = OtpRoutingEngine(
        settings.otp_url, client=http_client, max_concurrent=settings.otp_parallel
    )
    try:
        otp.check()
    except RoutingUnavailableError as e:
        warning = f"ROUTING_ENGINE=otp ですが OpenTripPlanner に繋がらないため偽物で動作中（{e}）"
        return fake, ComponentStatus("ROUTING_ENGINE", "otp", "fake", True, warning)
    return otp, None


def build_adapters(
    settings: Settings,
    region: RegionConfig | None = None,
    *,
    http_client: httpx.Client | None = None,
    storage: Storage | None = None,
) -> Adapters:
    region = region or settings.load_region()
    storage = storage or build_storage(settings)
    components = resolve_components(settings)
    fixture = settings.data_mode == "fixture"
    policy = SamplePolicy.ONLY if fixture else SamplePolicy.EXCLUDE

    # 行き先・行政区域・メッシュ：DATA_MODE で決める
    places: PlaceRepository
    meshes: MeshRepository
    if fixture:
        places = CsvPlaceRepository(storage, PLACES_SAMPLE, policy=policy)
        municipality_key = MUNICIPALITIES_SAMPLE
        meshes = CsvMeshRepository(storage, MESHES_SAMPLE, policy=policy)
    else:
        places = CsvPlaceRepository(
            storage,
            region_key(region.id, PLACES_KEY),
            policy=policy,
            missing_hint="pipeline の extract-places を動かしてください",
        )
        municipality_key = region_key(region.id, MUNICIPALITIES_KEY)
        meshes = RealMeshRepository(storage, region_key(region.id, MESHES_KEY))
    municipalities = GeoJsonMunicipalityResolver(
        storage,
        municipality_key,
        policy=policy,
        missing_hint="pipeline の fetch-municipalities を動かしてください",
    )

    # 返納支援ルール：本番も CSV。DATA_MODE で読むファイルを変える
    support_rules = CsvSupportRuleRepository(
        storage,
        SUPPORT_RULES_SAMPLE if fixture else SUPPORT_RULES_MANUAL,
        prefecture_wide_code=region.prefecture_wide_code,
        policy=policy,
    )

    # 住所検索：GEOCODER で決める（real でサンプル住所は使わない）
    geocoder: Geocoder
    active_geocoder = components["geocoder"].active
    if active_geocoder == "gsi":
        geocoder = GsiGeocoder(http_client, bbox=region.bbox)
    elif active_geocoder == "fixture":
        geocoder = FixtureGeocoder(storage, ADDRESSES_SAMPLE)
    else:
        geocoder = UnavailableGeocoder(components["geocoder"].warning or "住所検索なし")

    routing, routing_status = build_routing(settings, region, storage, http_client=http_client)

    # 鉄道の運賃表：手で作った運賃表のある地域だけ
    rail_fares: RailFareRepository = (
        CsvRailFares(storage, region_key(region.id, RAIL_FARES_KEY), region.rail_fares)
        if region.rail_fares is not None and not fixture
        else NoRailFares()
    )

    return Adapters(
        region=region,
        storage=storage,
        places=places,
        support_rules=support_rules,
        municipalities=municipalities,
        geocoder=geocoder,
        meshes=meshes,
        routing=routing,
        rail_fares=rail_fares,
        overrides={"routing": routing_status} if routing_status else {},
    )
