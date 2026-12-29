"""市町村・メッシュ・住所検索の結果。"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, StringConstraints, field_validator

from rehearsal.domain.common import Frozen, Latitude, Longitude, MunicipalityCode

# 4分の1地域メッシュ（約250m）のコード：3次メッシュ8桁 + 2分の1 + 4分の1 = 10桁
QuarterMeshCode = Annotated[str, StringConstraints(pattern=r"^\d{8}[1-4]{2}$")]


class Municipality(Frozen):
    code: MunicipalityCode
    name: str
    boundary: dict[str, Any] = Field(description="境界（GeoJSON の Polygon か MultiPolygon）")
    is_sample: bool

    @field_validator("boundary")
    @classmethod
    def _check_geometry(cls, value: dict[str, Any]) -> dict[str, Any]:
        if value.get("type") not in {"Polygon", "MultiPolygon"}:
            raise ValueError("境界は GeoJSON の Polygon か MultiPolygon にする")
        if not value.get("coordinates"):
            raise ValueError("境界の座標がありません")
        return value


class MeshCell(Frozen):
    mesh_code: QuarterMeshCode
    lat: Latitude = Field(description="メッシュの中心")
    lon: Longitude = Field(description="メッシュの中心")
    municipality_code: MunicipalityCode
    pop_75plus: float | None = Field(
        ge=0, description="将来推計の75歳以上人口。None は「不明」（0 人とは違う）"
    )
    is_sample: bool


class GeocodeCandidate(Frozen):
    """住所検索の候補1つ。"""

    label: str
    lat: Latitude
    lon: Longitude
    source: str
    is_sample: bool
