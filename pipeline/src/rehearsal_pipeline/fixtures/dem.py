"""架空町の標高（GeoTIFF）を作る。坂の上の家と奥集落のあたりが高い。すべて架空。

- 谷（南）がおよそ 120m、北へゆるく上がる
- 坂の上の家のまわりに丘（+85m）、奥集落のまわりに台地（+110m）
- 谷の本線ぞいは少し低い
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

from rehearsal_pipeline.fixtures import spec

RESOLUTION_DEG = 0.0001  # 約10m
MARGIN_DEG = 0.001


def _bounds() -> tuple[float, float, float, float]:
    south = spec.MESH_SOUTH - MARGIN_DEG
    west = spec.MESH_WEST - MARGIN_DEG
    north = spec.MESH_SOUTH + spec.MESH_ROWS / 480 + MARGIN_DEG
    east = spec.MESH_WEST + spec.MESH_COLS / 320 + MARGIN_DEG
    return south, west, north, east


def _bump(
    lat: np.ndarray, lon: np.ndarray, center: tuple[float, float], sigma: float
) -> np.ndarray:
    d2 = (lat - center[0]) ** 2 + (lon - center[1]) ** 2
    result: np.ndarray = np.exp(-d2 / (2 * sigma**2))
    return result


def elevation_grid() -> tuple[np.ndarray, tuple[float, float, float, float]]:
    south, west, north, east = _bounds()
    rows = round((north - south) / RESOLUTION_DEG)
    cols = round((east - west) / RESOLUTION_DEG)
    # 画素の中心の座標（行 0 が北）
    lat = north - (np.arange(rows) + 0.5) * RESOLUTION_DEG
    lon = west + (np.arange(cols) + 0.5) * RESOLUTION_DEG
    lat2, lon2 = np.meshgrid(lat, lon, indexing="ij")

    homes = {h.id: (h.lat, h.lon) for h in spec.HOMES}
    z = 120 + (lat2 - spec.MESH_SOUTH) / (spec.MESH_ROWS / 480) * 40
    z += 85 * _bump(lat2, lon2, homes["home-hill"], 0.0018)
    z += 110 * _bump(lat2, lon2, homes["home-hamlet"], 0.0022)
    z -= 10 * np.exp(-(((lat2 - 33.7021) / 0.0006) ** 2))
    return np.round(z, 1).astype("float32"), (south, west, north, east)


def write_dem(path: Path) -> None:
    grid, (_, west, north, _) = elevation_grid()
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=grid.shape[0],
        width=grid.shape[1],
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(west, north, RESOLUTION_DEG, RESOLUTION_DEG),
        compress="deflate",
    ) as dst:
        dst.write(grid, 1)
        dst.update_tags(note="架空 SAMPLE：架空町の標高（m）。実在の地形ではない")
