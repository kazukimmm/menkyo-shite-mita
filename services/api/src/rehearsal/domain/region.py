"""地域設定（config/regions/<地域>.yaml）の型。"""

from __future__ import annotations

import math
from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from rehearsal.domain.common import Frozen, MunicipalityCode


class BBox(Frozen):
    west: float = Field(ge=-180, le=180)
    south: float = Field(ge=-90, le=90)
    east: float = Field(ge=-180, le=180)
    north: float = Field(ge=-90, le=90)

    @model_validator(mode="after")
    def _check_order(self) -> BBox:
        if self.west >= self.east or self.south >= self.north:
            raise ValueError("bbox は west < east かつ south < north にする")
        return self

    def contains(self, lat: float, lon: float) -> bool:
        return self.south <= lat <= self.north and self.west <= lon <= self.east

    def intersects(self, other: BBox) -> bool:
        return not (
            other.east < self.west
            or self.east < other.west
            or other.north < self.south
            or self.north < other.south
        )

    def expand_km(self, km: float) -> BBox:
        """四方に km の余白を付けた四角（緯度 1 度 ≒ 111km、経度は緯度で縮む）。"""
        dlat = km / 111.0
        mid = math.radians((self.south + self.north) / 2)
        dlon = km / (111.0 * max(math.cos(mid), 0.01))
        return BBox(
            west=max(-180.0, self.west - dlon),
            south=max(-90.0, self.south - dlat),
            east=min(180.0, self.east + dlon),
            north=min(90.0, self.north + dlat),
        )

    @staticmethod
    def union(boxes: list[BBox]) -> BBox:
        return BBox(
            west=min(b.west for b in boxes),
            south=min(b.south for b in boxes),
            east=max(b.east for b in boxes),
            north=max(b.north for b in boxes),
        )


# pipeline が扱う範囲：demo＝デモ地域（と余白）だけ、all＝地域全体
Scope = Literal["demo", "all"]
SCOPES: tuple[Scope, ...] = ("demo", "all")
# フィードの出どころ：gtfs-data-jp＝GTFS データリポジトリ、odpt＝公共交通オープンデータセンター
# （ODPT_API_KEY を付けて取る）、url＝そのほかの公開 URL、none＝どこにも公開されていない、
# manual＝公開されていないので人が手で作った（path に GTFS の表を置いたフォルダー）
FeedSource = Literal["gtfs-data-jp", "odpt", "url", "manual", "none"]


class GtfsFeed(Frozen):
    id: str
    name: str
    url: str = ""
    license: str = ""
    source: FeedSource = "url"
    # source: manual のときの、GTFS の表を置いたフォルダー（リポジトリのルートから）
    path: str = ""
    # demo：デモ地域を走る（--scope demo でも取る）。all：県全域に広げたときだけ取る
    scope: Scope = "demo"
    provider: str = Field(default="", description="提供者（事業者・自治体）の名前")
    attribution: str = Field(default="", description="出典の表示文（画面とレポートに出す）")
    valid_from: date | None = Field(
        default=None, description="有効期間の始まり（一覧で確かめた時点）"
    )
    valid_to: date | None = Field(
        default=None, description="有効期間の終わり（一覧で確かめた時点）"
    )
    note: str = ""
    # 検証エラーのときの扱い（中身を見て use / exclude に決め、理由を open-questions に書く）。
    # undecided はエラーがあれば使わず、make validate-gtfs REGION=... を失敗にする
    on_validation_errors: Literal["undecided", "use", "exclude"] = "undecided"

    @property
    def requires_odpt_key(self) -> bool:
        """ODPT（公共交通オープンデータセンター）の鍵を URL に付けて取るか。"""
        return self.source == "odpt"

    def in_scope(self, scope: Scope) -> bool:
        return scope == "all" or self.scope == "demo"


class DemoMunicipality(Frozen):
    """デモ地域の市町村。範囲は行政区域が入るまで、設定に手で書いた四角を使う。"""

    code: MunicipalityCode
    name: str
    # 読みがな（分からなければ空）
    reading: str = ""
    # 仮：行政区域（国土数値情報）を取り込むまでの、手で書いたおおよその四角
    bbox: BBox


class SanityPoint(Frozen):
    """結果の妥当性チェック（make sanity）とデータの健康診断（make data-report）で使う代表地点。"""

    id: str
    label: str
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class DemoHome(Frozen):
    """デモ用の住所（build-demo で結果を事前計算する）。"""

    id: str
    label: str
    # 読みがな（分からなければ空）
    reading: str = ""
    # demo_municipalities の code（画面で市町村ごとに分けて並べる）
    municipality: MunicipalityCode | None = None
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class MunicipalityBoundaries(Frozen):
    """行政区域（市町村の境界）の取得元と出典。"""

    # 空なら取りに行かず、手で置いたファイル（data/raw/<地域>/municipalities.*）だけを読む
    url: str = ""
    edition: str  # 例：2026年（令和8年）版
    as_of: date
    license: str
    attribution: str


class FacilityDataset(Frozen):
    """施設データ（国土数値情報）の取得元と出典。"""

    url: str
    edition: str
    as_of: date
    license: str
    attribution: str


class CommunityFacilities(Frozen):
    """公民館・市民センターと老人福祉センターの取得元。"""

    assembly: FacilityDataset  # 市町村役場等及び公的集会施設（P05）
    welfare: FacilityDataset  # 福祉施設（P14）


class RailStation(Frozen):
    name: str
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class UncoveredRail(Frozen):
    """時刻表が公開されていないため、計算に入っていない鉄道。"""

    show_notice: bool = Field(
        default=True, description="画面に注記を出すか。時刻表を取り込めたら false にする"
    )

    label: str = Field(min_length=1, description="画面に出す鉄道の名前")
    near_station_m: float = Field(
        gt=0, description="家からこの直線距離以内なら「駅が近い」とみなす"
    )
    stations: list[RailStation]


class RailFareSource(Frozen):
    """鉄道の駅と駅の運賃表（人が手で作った CSV）の読み方。"""

    path: str = Field(description="運賃表の CSV（リポジトリのルートから）")
    operators: dict[str, str] = Field(description="運賃表の operator → GTFS の agency_id")
    junctions: list[str] = Field(
        default_factory=list, description="会社の境目の駅（区切って会社ごとの運賃を足す）"
    )
    limited_express_routes: list[str] = Field(
        default_factory=list, description="特急料金の要る路線（GTFS の route_id）"
    )


class RailStationSource(Frozen):
    """手で作った時刻表の、空欄の駅の位置を埋めるデータ（国土数値情報の鉄道）。"""

    url: str
    edition: str
    as_of: date
    license: str
    attribution: str
    feed: str = Field(description="位置を埋めるフィードの id（gtfs_feeds）")
    operators: dict[str, str] = Field(
        description="stops.txt の x_operator → 国土数値情報の運営会社"
    )


class DataSource(Frozen):
    operator: str
    title: str
    revised: str = ""
    url: str
    used_for: str = ""


class HandmadeRail(Frozen):
    """人が手で作った鉄道の時刻表・運賃の説明（「使っているデータについて」に出す）。"""

    text: str
    sources: list[DataSource]


class TaxiFare(Frozen):
    """距離制運賃（中型・普通車）。"""

    initial_distance_m: int = Field(gt=0, description="初乗り距離")
    initial_fare_yen: int = Field(ge=0, description="初乗り運賃")
    step_distance_m: int = Field(gt=0, description="加算距離")
    step_fare_yen: int = Field(ge=0, description="加算運賃")
    source: str
    source_url: str = ""
    as_of: date
    detour_ratio: float = Field(
        ge=1, description="車の道がつながらないとき、道のりを直線距離の何倍とみなすか"
    )


class OnDemandService(Frozen):
    """予約して乗る乗り物（乗合タクシーなど）。時刻は計算に入っておらず、案内だけを出す。"""

    municipality_code: MunicipalityCode
    name: str
    areas: str = Field(description="走っている地域（画面の文にそのまま使う）")
    how_to_use: str = Field(description="予約や登録の仕方")
    contact: str = Field(description="問い合わせ先（窓口の名前と電話番号）")
    source_url: str
    as_of: date


class RegionConfig(Frozen):
    id: str
    name: str
    bbox: BBox
    timezone: str
    gtfs_feeds: list[GtfsFeed]
    osm_extract_url: str = ""
    taxi_fare: TaxiFare
    prefecture_wide_code: MunicipalityCode = Field(
        description="県全域の支援ルールに付ける市町村コード（都道府県コード + 000）"
    )
    is_sample: bool = False
    # デモ用の住所（空なら build-demo は飛ばす。架空の地域は pipeline の見本の3軒を使う）
    demo_homes: list[DemoHome] = Field(default_factory=list)
    # 代表地点（空なら make sanity と、data-report の OTP の確認は飛ばす）
    sanity_points: list[SanityPoint] = Field(default_factory=list)
    # デモ地域（空なら --scope demo でも地域全体を扱う）と、その境界に付ける余白
    demo_municipalities: list[DemoMunicipality] = Field(default_factory=list)
    demo_margin_km: float = Field(default=5.0, ge=0)
    # 行政区域の取得元（空なら取り込まない。架空の地域は data/fixtures の見本を使う）
    municipality_boundaries: MunicipalityBoundaries | None = None
    # 公民館・老人福祉センターの取得元（空なら取り込まない。架空の地域は見本の行き先を使う）
    community_facilities: CommunityFacilities | None = None
    # 計算に入っていない鉄道（無ければ空）
    uncovered_rail: UncoveredRail | None = None
    # 人が手で作った鉄道の時刻表・運賃（無ければ空）
    handmade_rail: HandmadeRail | None = None
    rail_fares: RailFareSource | None = None
    # 予約して乗る乗り物（時刻は計算に入れず、公共交通で行けない用事がある人に案内する）
    on_demand_services: list[OnDemandService] = Field(default_factory=list)
    rail_stations: RailStationSource | None = None
    # メッシュ地図を作る市町村のコード（空なら作らない。架空の地域は見本のメッシュを使う）
    mesh_municipalities: list[MunicipalityCode] = Field(default_factory=list)
    # scoped() が入れる、扱う範囲の四角（デモ地域ごと）。空なら bbox 1つ。設定ファイルには書かない
    scope_boxes: list[BBox] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_feeds(self) -> RegionConfig:
        ids = [f.id for f in self.gtfs_feeds]
        if len(ids) != len(set(ids)):
            raise ValueError("gtfs_feeds の id が重複しています")
        if any(f.source == "manual" and not f.path for f in self.gtfs_feeds):
            raise ValueError("source: manual のフィードには path が要ります")
        if self.rail_stations is not None and self.rail_stations.feed not in ids:
            raise ValueError("rail_stations の feed が gtfs_feeds に無い")
        codes = [m.code for m in self.demo_municipalities]
        if len(codes) != len(set(codes)):
            raise ValueError("demo_municipalities の code が重複しています")
        unknown = [h.id for h in self.demo_homes if h.municipality not in (None, *codes)]
        if unknown:
            raise ValueError("demo_homes の municipality が demo_municipalities に無い")
        return self

    def _clip(self, box: BBox) -> BBox:
        return BBox(
            west=max(box.west, self.bbox.west),
            south=max(box.south, self.bbox.south),
            east=min(box.east, self.bbox.east),
            north=min(box.north, self.bbox.north),
        )

    def areas(self, scope: Scope) -> list[BBox]:
        """扱う範囲の四角。demo はデモ地域ごとの四角に余白を付けたもの（地域の範囲を超えない）。

        離れたデモ地域を1つの大きな四角にまとめない（間の町まで取り込まない）ため、地域ごとに分ける。
        """
        if scope == "all" or not self.demo_municipalities:
            return [self.bbox]
        return [self._clip(m.bbox.expand_km(self.demo_margin_km)) for m in self.demo_municipalities]

    def area_boxes(self) -> list[BBox]:
        """この設定が扱う四角（scoped() の後はデモ地域ごと、それ以外は bbox 1つ）。"""
        return list(self.scope_boxes) or [self.bbox]

    def covers(self, lat: float, lon: float) -> bool:
        return any(b.contains(lat, lon) for b in self.area_boxes())

    def scoped(self, scope: Scope) -> RegionConfig:
        """範囲とフィードを scope に絞った地域設定（pipeline の各コマンドはこれを使う）。

        bbox はデモ地域の四角をすべて囲む四角、scope_boxes はデモ地域ごとの四角。
        """
        if scope == "all":
            return self
        boxes = self.areas(scope)
        return self.model_copy(
            update={
                "bbox": BBox.union(boxes),
                "scope_boxes": boxes,
                "gtfs_feeds": [f for f in self.gtfs_feeds if f.in_scope(scope)],
            }
        )
