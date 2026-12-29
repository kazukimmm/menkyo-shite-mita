"""fetch-mesh-population：250m メッシュと、将来推計の75歳以上人口を用意する。

- 対象の市町村は地域設定の mesh_municipalities
- 人口：不動産情報ライブラリ API（国土数値情報 250m メッシュ別将来推計人口）。
  人の住むメッシュだけが返るので、それをそのまま使う
- REINFOLIB_API_KEY が空なら、行政区域の中のメッシュの形だけを作り、人口は「不明」（空欄）にする。
  0 人とは書かない
"""

from __future__ import annotations

import shapely
from shapely.geometry import box, shape
from shapely.geometry.base import BaseGeometry

from rehearsal.adapters.common import MESHES_SAMPLE, DataNotReadyError, read_csv_rows
from rehearsal.adapters.storage import LocalStorage
from rehearsal.core.mesh import quarter_mesh_center, quarter_mesh_codes_in
from rehearsal.data_files import MESHES_KEY, meshes_csv, row_to_mesh
from rehearsal.domain import MeshCell
from rehearsal_pipeline.sources import MeshPopulationSource
from rehearsal_pipeline.stages import PipelineContext, Report

ITEM = "メッシュ（250m）の75歳以上人口"


def cells_in(code: str, boundary: BaseGeometry) -> list[MeshCell]:
    """中心が市町村に入るメッシュ全部。人口は不明。"""
    west, south, east, north = boundary.bounds
    codes = quarter_mesh_codes_in(south, west, north, east)
    centers = [quarter_mesh_center(c) for c in codes]
    inside = shapely.contains_xy(boundary, [lon for _, lon in centers], [lat for lat, _ in centers])
    return [
        MeshCell(
            mesh_code=mesh,
            lat=lat,
            lon=lon,
            municipality_code=code,
            pop_75plus=None,
            is_sample=False,
        )
        for mesh, (lat, lon), hit in zip(codes, centers, inside, strict=True)
        if hit
    ]


def _sample(ctx: PipelineContext, report: Report) -> list[MeshCell]:
    report.read(MESHES_SAMPLE)
    return [row_to_mesh(r) for r in read_csv_rows(LocalStorage(ctx.repo_root), MESHES_SAMPLE)]


def _real(
    ctx: PipelineContext, report: Report, source: MeshPopulationSource | None
) -> list[MeshCell] | None:
    region = ctx.region
    if not region.mesh_municipalities:
        report.skip(
            "メッシュ（250m）",
            "対象の市町村が未設定のためスキップ",
            f"config/regions/{region.id}.yaml の mesh_municipalities に市町村コードを入れる",
        )
        return None
    resolver = ctx.adapters().municipalities
    boundaries: dict[str, BaseGeometry] = {}
    try:
        for code in region.mesh_municipalities:
            municipality = resolver.get(code)
            if municipality is None:
                raise ValueError(f"mesh_municipalities の {code} が行政区域にありません")
            boundaries[code] = shape(municipality.boundary)
    except DataNotReadyError:
        report.skip(
            "メッシュ（250m）",
            "行政区域が無いためスキップ",
            "fetch-municipalities を先に動かす",
        )
        return None
    if source is None:
        report.skip(
            ITEM,
            "REINFOLIB_API_KEY が未設定のため、人口は「不明」（メッシュの形だけ作る）",
            ".env の REINFOLIB_API_KEY に不動産情報ライブラリ API の鍵を入れる",
        )
        return [c for code, b in boundaries.items() for c in cells_in(code, b)]
    report.read(source.name)
    cells = []
    for code, boundary in boundaries.items():
        found = source.populations(box(*boundary.bounds), code)
        for mesh, population in sorted(found.items()):
            lat, lon = quarter_mesh_center(mesh)
            cells.append(
                MeshCell(
                    mesh_code=mesh,
                    lat=lat,
                    lon=lon,
                    municipality_code=code,
                    pop_75plus=population,
                    is_sample=False,
                )
            )
        if not found:
            report.warn(f"{code} の人口のメッシュが0件です")
    return cells


def fetch_mesh_population(
    ctx: PipelineContext, report: Report, *, source: MeshPopulationSource | None
) -> None:
    sample = ctx.region.is_sample
    cells = _sample(ctx, report) if sample else _real(ctx, report, source)
    if cells is None:
        return
    comment = "架空 SAMPLE：架空町の 250m メッシュ" if sample else ""
    cells = sorted(cells, key=lambda c: c.mesh_code)
    ctx.store.write_text(MESHES_KEY, meshes_csv(cells, comment))
    report.wrote(MESHES_KEY)
    unknown = sum(c.pop_75plus is None for c in cells)
    report.count("meshes", len(cells))
    report.count("population_known", len(cells) - unknown)
    report.count("population_unknown", unknown)
