"""メッシュの読み込み口（MeshRepository）の実装。形は rehearsal/data_files.py。"""

from __future__ import annotations

from functools import cached_property

from rehearsal.adapters.common import (
    SamplePolicy,
    check_sample,
    describe_error,
    read_csv_rows,
    require_data,
)
from rehearsal.data_files import row_to_mesh
from rehearsal.domain import DatasetStatus, MeshCell
from rehearsal.ports import Storage

DATASET_NAME = "250m メッシュ"


class CsvMeshRepository:
    """メッシュの CSV を読む（架空のサンプル）。"""

    implemented = True

    def __init__(
        self, storage: Storage, key: str, *, policy: SamplePolicy, missing_hint: str = ""
    ) -> None:
        self._storage = storage
        self._key = key
        self._policy = policy
        self._missing_hint = missing_hint

    @cached_property
    def cells(self) -> list[MeshCell]:
        require_data(self._storage, self._key, DATASET_NAME, self._missing_hint)
        result: list[MeshCell] = []
        for number, row in enumerate(read_csv_rows(self._storage, self._key), start=2):
            try:
                cell = row_to_mesh(row)
            except ValueError as e:
                raise describe_error(self._key, number, e) from e
            if check_sample(self._key, number, cell.is_sample, self._policy):
                result.append(cell)
        return result

    def find_by_municipality(self, municipality_code: str) -> list[MeshCell]:
        return sorted(
            (c for c in self.cells if c.municipality_code == municipality_code),
            key=lambda c: c.mesh_code,
        )

    def list_cells(self) -> list[MeshCell]:
        return sorted(self.cells, key=lambda c: c.mesh_code)

    def describe(self) -> DatasetStatus:
        unknown = sum(c.pop_75plus is None for c in self.cells)
        return DatasetStatus(
            name=DATASET_NAME,
            count=len(self.cells),
            note=f"人口が不明のメッシュ {unknown} 件" if unknown else None,
            is_sample=self._policy is SamplePolicy.ONLY,
        )


class RealMeshRepository(CsvMeshRepository):
    """本物のメッシュ：pipeline の fetch-mesh-population が書いた、将来推計人口つきのメッシュ。

    人口を取り込めなかったメッシュは「不明」（None）のまま返す（0 人にしない）。
    """

    implemented = True

    def __init__(self, storage: Storage, key: str) -> None:
        super().__init__(
            storage,
            key,
            policy=SamplePolicy.EXCLUDE,
            missing_hint="pipeline の fetch-mesh-population を動かしてください",
        )
