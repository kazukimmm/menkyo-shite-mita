"""地図タイル（XYZ）の計算と、地理院の標高タイル（PNG）を GeoTIFF につなぐ処理。

標高 PNG の決まり（国土地理院）：x = 2^16 R + 2^8 G + B、u = 0.01m。
x < 2^23 なら h = x u、x = 2^23 なら無効値（海など）、x > 2^23 なら h = (x − 2^24) u。
"""

from __future__ import annotations

import math
import warnings
from io import BytesIO

import numpy as np
import numpy.typing as npt

from rehearsal.domain import BBox

TILE_SIZE = 256
NODATA = -9999.0


def lonlat_to_tile(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 2**z
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return min(max(x, 0), n - 1), min(max(y, 0), n - 1)


def tile_to_lonlat(x: float, y: float, z: int) -> tuple[float, float]:
    """タイルの左上（x, y は小数でもよい）の経度・緯度。"""
    n = 2**z
    lon = x / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    return lon, lat


def tiles_for_bbox(bbox: BBox, z: int) -> list[tuple[int, int]]:
    x0, y0 = lonlat_to_tile(bbox.west, bbox.north, z)
    x1, y1 = lonlat_to_tile(bbox.east, bbox.south, z)
    return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


def decode_dem_png(data: bytes) -> npt.NDArray[np.float32]:
    """標高 PNG を標高（m）の配列にする。無効値は NODATA。"""
    from rasterio.errors import NotGeoreferencedWarning
    from rasterio.io import MemoryFile

    with warnings.catch_warnings():  # タイルの PNG は位置を持たない（位置はタイル番号で決まる）
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with MemoryFile(BytesIO(data).read()) as mem, mem.open() as src:
            rgb = src.read([1, 2, 3]).astype(np.int64)
    x = (rgb[0] << 16) + (rgb[1] << 8) + rgb[2]
    h = np.where(x < 2**23, x, x - 2**24).astype(np.float64) * 0.01
    return np.where(x == 2**23, NODATA, h).astype(np.float32)


def encode_dem_png(heights: npt.NDArray[np.float64]) -> bytes:
    """標高の配列を地理院の標高 PNG にする（テストと見本づくり用）。NaN は無効値。"""
    from rasterio.io import MemoryFile

    x = np.where(np.isnan(heights), 2**23, np.round(np.nan_to_num(heights) * 100)).astype(np.int64)
    x = np.where(x < 0, x + 2**24, x)
    rgb = np.stack([(x >> 16) & 255, (x >> 8) & 255, x & 255]).astype(np.uint8)
    from rasterio.errors import NotGeoreferencedWarning

    with warnings.catch_warnings(), MemoryFile() as mem:
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with mem.open(
            driver="PNG", width=rgb.shape[2], height=rgb.shape[1], count=3, dtype="uint8"
        ) as dst:
            dst.write(rgb)
        return bytes(mem.read())


def mosaic_geotiff(tiles: dict[tuple[int, int], npt.NDArray[np.float32]], z: int) -> bytes:
    """タイル（x, y → 256×256 の標高）をつなぎ、Web メルカトル座標の GeoTIFF にする。"""
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin

    xs = [x for x, _ in tiles]
    ys = [y for _, y in tiles]
    x0, y0 = min(xs), min(ys)
    width = (max(xs) - x0 + 1) * TILE_SIZE
    height = (max(ys) - y0 + 1) * TILE_SIZE
    grid = np.full((height, width), NODATA, dtype=np.float32)
    for (x, y), arr in tiles.items():
        r, c = (y - y0) * TILE_SIZE, (x - x0) * TILE_SIZE
        grid[r : r + TILE_SIZE, c : c + TILE_SIZE] = arr
    half = 20037508.342789244
    size = 2 * half / 2**z / TILE_SIZE
    transform = from_origin(-half + x0 * TILE_SIZE * size, half - y0 * TILE_SIZE * size, size, size)
    # OTP が確実に読めるよう、経度・緯度（EPSG:4326）に直して書く
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT

    with MemoryFile() as src_mem:
        with src_mem.open(
            driver="GTiff",
            width=width,
            height=height,
            count=1,
            dtype="float32",
            crs="EPSG:3857",
            transform=transform,
            nodata=NODATA,
        ) as dst:
            dst.write(grid, 1)
        with (
            src_mem.open() as src,
            WarpedVRT(src, crs="EPSG:4326", resampling=Resampling.bilinear) as vrt,
        ):
            data = vrt.read(1)
            profile = {
                "driver": "GTiff",
                "width": vrt.width,
                "height": vrt.height,
                "count": 1,
                "dtype": "float32",
                "crs": "EPSG:4326",
                "transform": vrt.transform,
                "nodata": NODATA,
                "compress": "deflate",
            }
    with MemoryFile() as mem:
        with mem.open(**profile) as out:
            out.write(data, 1)
        return bytes(mem.read())
