"""座標から市町村を決める読み込み口（MunicipalityResolver）の実装。

GeoJSON の境界（FeatureCollection。properties に code・name・is_sample）を shapely で判定する。
偽物（架空町）と本物（国土数値情報の行政区域を取り込んだもの）で同じ実装を使い、読むファイルだけ変える。
"""

from __future__ import annotations

from functools import cached_property

from shapely.geometry import Point, shape
from shapely.geometry.base import BaseGeometry
from shapely.prepared import PreparedGeometry, prep

from rehearsal.adapters.common import (
    SamplePolicy,
    check_sample,
    describe_error,
    require_data,
)
from rehearsal.data_files import feature_to_municipality, read_feature_collection
from rehearsal.domain import DatasetStatus, Municipality
from rehearsal.ports import Storage

DATASET_NAME = "行政区域"


class GeoJsonMunicipalityResolver:
    implemented = True

    def __init__(
        self, storage: Storage, key: str, *, policy: SamplePolicy, missing_hint: str = ""
    ) -> None:
        self._storage = storage
        self._key = key
        self._policy = policy
        self._missing_hint = missing_hint

    @cached_property
    def _loaded(self) -> list[tuple[Municipality, BaseGeometry, PreparedGeometry[BaseGeometry]]]:
        require_data(self._storage, self._key, DATASET_NAME, self._missing_hint)
        features = read_feature_collection(self._key, self._storage.read_bytes(self._key))
        loaded = []
        for number, feature in enumerate(features, start=1):
            try:
                municipality = feature_to_municipality(feature)
                geometry = shape(municipality.boundary)
            except ValueError as e:
                raise describe_error(self._key, number, e) from e
            if check_sample(self._key, number, municipality.is_sample, self._policy):
                loaded.append((municipality, geometry, prep(geometry)))
        return loaded

    def resolve(self, lat: float, lon: float) -> str | None:
        point = Point(lon, lat)
        for municipality, _, prepared in self._loaded:
            if prepared.covers(point):
                return municipality.code
        return None

    def get(self, code: str) -> Municipality | None:
        return next((m for m, _, _ in self._loaded if m.code == code), None)

    def describe(self) -> DatasetStatus:
        return DatasetStatus(
            name=DATASET_NAME,
            count=len(self._loaded),
            is_sample=self._policy is SamplePolicy.ONLY,
        )
