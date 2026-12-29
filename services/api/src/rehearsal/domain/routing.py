"""経路の型（公共交通＋徒歩の経路候補と、車の道のり）。外部に触れない。"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Self

from pydantic import AwareDatetime, Field, model_validator

from rehearsal.domain.common import Frozen, Latitude, Longitude

# 仮: 高齢の方の歩く速さ。一般的な既定（約1.33m/秒）より遅めにした（docs/open-questions.md）
DEFAULT_WALK_SPEED_MPS = 1.0
# 仮: 1つの経路で歩いてよい合計の距離（docs/open-questions.md）
DEFAULT_MAX_WALK_DISTANCE_M = 1000.0

# 標高の点：(区間の始まりからの距離 m, 標高 m)
ElevationPoint = tuple[float, float]


class LegMode(StrEnum):
    WALK = "WALK"
    BUS = "BUS"
    RAIL = "RAIL"
    TRAM = "TRAM"
    FERRY = "FERRY"
    TAXI = "TAXI"


TRANSIT_MODES = frozenset({LegMode.BUS, LegMode.RAIL, LegMode.TRAM, LegMode.FERRY})


class TimeMode(StrEnum):
    """指定した時刻が「出発」か「到着」か。"""

    DEPART = "depart"
    ARRIVE = "arrive"


class Location(Frozen):
    """経路の出発地・目的地。label は画面に出す名前（住所そのものは入れない）。"""

    lat: Latitude
    lon: Longitude
    label: str | None = None


class WalkOptions(Frozen):
    speed_mps: Annotated[float, Field(gt=0, le=3)] = DEFAULT_WALK_SPEED_MPS
    max_distance_m: Annotated[float, Field(gt=0)] = DEFAULT_MAX_WALK_DISTANCE_M
    # True なら、時間がかかっても、あまり歩かず急な坂も避ける経路を探す
    less_walking: bool = False
    # less_walking のとき、その人が歩ける距離（m）。短い人ほど、歩かない経路を強く優先する
    walkable_m: Annotated[float, Field(gt=0)] | None = None


class FarePart(Frozen):
    """鉄道の区間の運賃を、会社ごとに分けたもの（会社をまたぐ列車は2つ以上になる）。"""

    agency_id: str
    from_name: str
    to_name: str
    fare_yen: Annotated[int, Field(ge=0)]
    express_fee_yen: Annotated[int, Field(ge=0)] = 0
    # 運賃表に「要確認」と書いてある区間
    needs_review: bool = False


# 中身が同じ「入れた項目の名前」の集まりを1つだけ持つための控え（種類は数通りしかない）
_LEG_FIELD_NAMES: dict[frozenset[str], set[str]] = {}


class Leg(Frozen):
    id: str
    mode: LegMode
    from_name: str
    to_name: str
    from_stop_id: str | None = None
    to_stop_id: str | None = None
    start_time: AwareDatetime
    end_time: AwareDatetime
    distance_m: Annotated[float, Field(ge=0)]
    geometry: str = Field(description="エンコード済みポリライン（精度 1e-5）")
    route_id: str | None = None
    route_name: str | None = None
    agency_id: str | None = None
    trip_id: str | None = None
    # タクシーの乗る場所・降りる場所の市町村（支援の使える地域の判定に使う）。不明なら None
    from_municipality_code: str | None = None
    to_municipality_code: str | None = None
    fare_yen: Annotated[int, Field(ge=0)] | None = Field(default=None, description="不明なら None")
    # 車の道がつながらず、直線距離から見積もったタクシーの区間（運賃・時間・道のりは概算）
    fare_estimated: bool = False
    # 運賃表から引いた鉄道の区間だけ。fare_yen はこの合計（特急料金を含む）
    fare_parts: list[FarePart] = Field(default_factory=list)
    # 前の列車と通しの運賃（前の区間に入れてある）
    fare_with_previous: bool = False
    elevation_profile: list[ElevationPoint] | None = Field(
        default=None, description="徒歩のときだけ。[(距離 m, 標高 m)]"
    )
    # 経路エンジンが、坂のために歩く時間へもう足している（下りで引いていれば負）秒数。
    # 坂の補正（core/slope.py）は、これを除いてから自分の分を足す（二重に数えないため）
    engine_slope_seconds: float = 0.0

    @model_validator(mode="after")
    def _check(self) -> Leg:
        if self.end_time < self.start_time:
            raise ValueError("区間の到着が出発より前です")
        if self.elevation_profile is not None and self.mode is not LegMode.WALK:
            raise ValueError("標高は徒歩の区間だけに入れる")
        return self

    def model_copy(self, *, update: Mapping[str, Any] | None = None, deep: bool = False) -> Self:
        """写し。1回の計算で何万本も作るので、項目の名前の集まり（1本で約 2KB）は使い回す。"""
        copied = super().model_copy(update=update, deep=deep)
        names = copied.model_fields_set
        shared = _LEG_FIELD_NAMES.setdefault(frozenset(names), names)
        object.__setattr__(copied, "__pydantic_fields_set__", shared)
        return copied

    @property
    def is_transit(self) -> bool:
        return self.mode in TRANSIT_MODES

    @property
    def duration_s(self) -> float:
        return (self.end_time - self.start_time).total_seconds()


class Itinerary(Frozen):
    start_time: AwareDatetime
    end_time: AwareDatetime
    legs: list[Leg]

    @model_validator(mode="after")
    def _check(self) -> Itinerary:
        if not self.legs:
            raise ValueError("経路に区間がありません")
        if self.end_time < self.start_time:
            raise ValueError("経路の到着が出発より前です")
        return self

    @property
    def walk_distance_m(self) -> float:
        return sum(leg.distance_m for leg in self.legs if leg.mode is LegMode.WALK)

    @property
    def has_transit(self) -> bool:
        return any(leg.is_transit for leg in self.legs)


class DepartureSearch(Frozen):
    """出発の時間帯を決めて探した結果（RoutingEngine.search_departures）。"""

    itineraries: list[Itinerary] = Field(
        description="公共交通の経路（出発の早い順に数本）と徒歩だけの経路。歩く距離の上限を超えるものは除く"
    )
    none_in_window: bool = Field(
        description="True なら、探した時間帯に出発する公共交通の経路は（歩く距離を問わず）1本もない"
    )
    complete: bool = Field(
        default=False,
        description="True なら、探した時間帯の経路はこれで全部（続きを探さなくてよい）",
    )
    cut_off: bool = Field(
        default=False,
        description="True なら、返せる本数の上限に達して途中で切れた（時間帯を短くして探し直す）",
    )


class CarRoute(Frozen):
    """車の道のり（タクシー代の計算に使う）。"""

    distance_m: Annotated[float, Field(ge=0)]
    duration_s: Annotated[float, Field(ge=0)] | None = None
    geometry: str = Field(description="エンコード済みポリライン（精度 1e-5）")


def is_weekday(when: datetime) -> bool:
    """月〜金か（祝日は見ない）。"""
    return when.weekday() < 5
