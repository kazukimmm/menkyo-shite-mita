"""外部とつながる部分のインターフェース（読み込み口）。

実装は rehearsal.adapters にあり、どれを使うかは rehearsal.adapters.factory が設定から決める。
呼び出し側はこのインターフェースだけを使い、偽物か本物かで分岐しない。
どの読み込み口も describe() で「何件読めたか・注意書き」を返す（/health と起動ログで使う）。
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from rehearsal.core.rail_fares import RailFareTable
from rehearsal.domain import (
    DatasetStatus,
    GeocodeCandidate,
    MeshCell,
    Municipality,
    NearbyPlace,
    PlaceCategory,
    SupportRule,
)


class Describable(Protocol):
    @property
    def implemented(self) -> bool:
        """実装済みか（False は骨組みのまま）。クラスに印として書く。"""
        ...

    def describe(self) -> DatasetStatus: ...


class Storage(Protocol):
    """ファイルの読み書き。key はリポジトリのルート（S3 ではバケット）からの / 区切りの道筋。"""

    @property
    def implemented(self) -> bool: ...

    def read_bytes(self, key: str) -> bytes: ...
    def write_bytes(self, key: str, data: bytes) -> None: ...
    def exists(self, key: str) -> bool: ...
    def list_keys(self, prefix: str) -> list[str]: ...
    def delete(self, key: str) -> None:
        """消す（無ければ何もしない）。"""
        ...


class PlaceRepository(Describable, Protocol):
    def find_nearby(
        self,
        lat: float,
        lon: float,
        *,
        radius_m: float,
        categories: Iterable[PlaceCategory] | None = None,
        limit_per_category: int | None = None,
    ) -> dict[PlaceCategory, list[NearbyPlace]]:
        """近くの行き先を種類ごとに、近い順で返す。"""
        ...


class SupportRuleRepository(Describable, Protocol):
    def find_by_municipality(self, municipality_code: str) -> list[SupportRule]:
        """市町村の支援ルールと、県全域の支援ルールを合わせて返す。"""
        ...

    def is_empty(self) -> bool:
        """表に1件も入っていない（未入力）か。"""
        ...


class MunicipalityResolver(Describable, Protocol):
    def resolve(self, lat: float, lon: float) -> str | None:
        """座標が入る市町村のコード。どこにも入らなければ None。"""
        ...

    def get(self, code: str) -> Municipality | None: ...


class Geocoder(Describable, Protocol):
    def search(self, query: str) -> list[GeocodeCandidate]:
        """住所の文字列から座標の候補を返す。"""
        ...


class MeshRepository(Describable, Protocol):
    def find_by_municipality(self, municipality_code: str) -> list[MeshCell]: ...

    def list_cells(self) -> list[MeshCell]:
        """地域のすべてのメッシュ（メッシュ番号の順）。"""
        ...


class RailFareRepository(Describable, Protocol):
    def table(self) -> RailFareTable | None:
        """鉄道の駅と駅の運賃表。この地域に無いか、まだ作っていなければ None。"""
        ...


# 経路計算の差し替え口は ports/routing.py（ここからも import できる）
from rehearsal.ports.routing import (  # noqa: E402
    RoutingEngine,
    RoutingError,
    RoutingResponseError,
    RoutingTimeoutError,
    RoutingUnavailableError,
)

__all__ = [
    "Describable",
    "Geocoder",
    "MeshRepository",
    "MunicipalityResolver",
    "PlaceRepository",
    "RailFareRepository",
    "RoutingEngine",
    "RoutingError",
    "RoutingResponseError",
    "RoutingTimeoutError",
    "RoutingUnavailableError",
    "Storage",
    "SupportRuleRepository",
]
