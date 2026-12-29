"""地域メッシュ（JIS X 0410）の4分の1メッシュ（約250m）の計算（純粋な関数）。

4分の1メッシュは 緯度 7.5秒 × 経度 11.25秒。
1度あたり 緯度 480 個・経度 320 個 に分かれるので、その番号（整数）で計算して誤差を避ける。
コードは 1次(4桁) + 2次(2桁) + 3次(2桁) + 2分の1(1桁) + 4分の1(1桁) = 10桁。
"""

from __future__ import annotations

import math

_LAT_UNITS_PER_DEG = 480  # 7.5秒
_LON_UNITS_PER_DEG = 320  # 11.25秒
_EPS = 1e-9


def _indices(lat: float, lon: float) -> tuple[int, int]:
    i = math.floor(lat * _LAT_UNITS_PER_DEG + _EPS)
    j = math.floor((lon - 100) * _LON_UNITS_PER_DEG + _EPS)
    return i, j


def quarter_mesh_code(lat: float, lon: float) -> str:
    """座標が入る4分の1メッシュのコード（10桁）。"""
    i, j = _indices(lat, lon)
    if not (i >= 0 and 0 <= j < 100 * _LON_UNITS_PER_DEG):
        raise ValueError("日本の地域メッシュの範囲外です")
    p, rem_i = divmod(i, 320)  # 1次（40分）
    q, rem_i = divmod(rem_i, 40)  # 2次（5分）
    r, rem_i = divmod(rem_i, 4)  # 3次（30秒）
    m, n = divmod(rem_i, 2)  # 2分の1・4分の1
    u, rem_j = divmod(j, 320)  # 1次（1度）
    v, rem_j = divmod(rem_j, 40)  # 2次（7分30秒）
    w, rem_j = divmod(rem_j, 4)  # 3次（45秒）
    x, y = divmod(rem_j, 2)
    return f"{p:02d}{u:02d}{q}{v}{r}{w}{1 + m * 2 + x}{1 + n * 2 + y}"


# 家の場所を丸める升目：4分の1メッシュ（約250m）を縦横 10 に分けたもの（約 23m × 29m）
_HOME_SPLIT = 10


def _home_indices(lat: float, lon: float) -> tuple[int, int]:
    return (
        math.floor(lat * _LAT_UNITS_PER_DEG * _HOME_SPLIT + _EPS),
        math.floor((lon - 100) * _LON_UNITS_PER_DEG * _HOME_SPLIT + _EPS),
    )


def home_mesh_center(lat: float, lon: float) -> tuple[float, float]:
    """家の場所を、約 25m の升目の中心に丸める。同じ升目の中なら、どこでも同じ値になる。"""
    i, j = _home_indices(lat, lon)
    return (
        round((i + 0.5) / _HOME_SPLIT / _LAT_UNITS_PER_DEG, 7),
        round(100 + (j + 0.5) / _HOME_SPLIT / _LON_UNITS_PER_DEG, 7),
    )


def home_mesh_code(lat: float, lon: float) -> str:
    """約 25m の升目の番号（4分の1メッシュのコード 10 桁 + 縦 1 桁 + 横 1 桁）。"""
    i, j = _home_indices(lat, lon)
    code = quarter_mesh_code(*home_mesh_center(lat, lon))
    return f"{code}{i % _HOME_SPLIT}{j % _HOME_SPLIT}"


def _parse(code: str) -> tuple[int, int]:
    if len(code) != 10 or not code.isdigit() or code[8] not in "1234" or code[9] not in "1234":
        raise ValueError(f"4分の1メッシュのコードではありません：{code}")
    p, u = int(code[0:2]), int(code[2:4])
    q, v, r, w = (int(c) for c in code[4:8])
    half, quarter = int(code[8]) - 1, int(code[9]) - 1
    m, x = divmod(half, 2)
    n, y = divmod(quarter, 2)
    i = p * 320 + q * 40 + r * 4 + m * 2 + n
    j = u * 320 + v * 40 + w * 4 + x * 2 + y
    return i, j


def quarter_mesh_bounds(code: str) -> tuple[float, float, float, float]:
    """(south, west, north, east)"""
    i, j = _parse(code)
    south = i / _LAT_UNITS_PER_DEG
    west = 100 + j / _LON_UNITS_PER_DEG
    return south, west, south + 1 / _LAT_UNITS_PER_DEG, west + 1 / _LON_UNITS_PER_DEG


def quarter_mesh_center(code: str) -> tuple[float, float]:
    """(lat, lon)"""
    south, west, north, east = quarter_mesh_bounds(code)
    return (south + north) / 2, (west + east) / 2


def quarter_mesh_codes_in(south: float, west: float, north: float, east: float) -> list[str]:
    """中心が四角に入る4分の1メッシュのコード全部（番号の順）。"""
    i0, j0 = _indices(south, west)
    i1, j1 = _indices(north, east)
    codes = []
    for i in range(i0, i1 + 1):
        lat = (i + 0.5) / _LAT_UNITS_PER_DEG
        for j in range(j0, j1 + 1):
            lon = 100 + (j + 0.5) / _LON_UNITS_PER_DEG
            if south <= lat <= north and west <= lon <= east:
                codes.append(quarter_mesh_code(lat, lon))
    return sorted(codes)
