"""行き先の読み込み口（PlaceRepository）の実装。

架空のサンプルも、pipeline の extract-places が書いた本物（OSM・不動産情報ライブラリ・
手入力を合わせたもの）も、同じ形の CSV（rehearsal/data_files.py）なので同じ実装で読む。
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import cached_property

from rehearsal.adapters.common import (
    SamplePolicy,
    check_sample,
    describe_error,
    read_csv_rows,
    require_data,
)
from rehearsal.core.places import nearby_by_category
from rehearsal.data_files import row_to_place
from rehearsal.domain import DatasetStatus, NearbyPlace, Place, PlaceCategory
from rehearsal.ports import Storage

DATASET_NAME = "行き先"


class CsvPlaceRepository:
    implemented = True

    def __init__(
        self, storage: Storage, key: str, *, policy: SamplePolicy, missing_hint: str = ""
    ) -> None:
        self._storage = storage
        self._key = key
        self._policy = policy
        self._missing_hint = missing_hint

    @cached_property
    def places(self) -> list[Place]:
        require_data(self._storage, self._key, DATASET_NAME, self._missing_hint)
        result: list[Place] = []
        for number, row in enumerate(read_csv_rows(self._storage, self._key), start=2):
            try:
                place = row_to_place(row)
            except ValueError as e:
                raise describe_error(self._key, number, e) from e
            if check_sample(self._key, number, place.is_sample, self._policy):
                result.append(place)
        return result

    def find_nearby(
        self,
        lat: float,
        lon: float,
        *,
        radius_m: float,
        categories: Iterable[PlaceCategory] | None = None,
        limit_per_category: int | None = None,
    ) -> dict[PlaceCategory, list[NearbyPlace]]:
        return nearby_by_category(
            self.places,
            lat,
            lon,
            radius_m=radius_m,
            categories=categories,
            limit_per_category=limit_per_category,
        )

    def describe(self) -> DatasetStatus:
        return DatasetStatus(
            name=DATASET_NAME,
            count=len(self.places),
            is_sample=self._policy is SamplePolicy.ONLY,
        )
