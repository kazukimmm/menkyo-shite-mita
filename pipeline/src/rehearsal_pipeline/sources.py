"""pipeline が外とつながる部分の差し替え口（取得・検証・グラフ作り）。

それぞれ本物と偽物（または手元のファイルを使うもの）を用意し、
どれを使うかは steps/run.py の default_sources だけで決める（テストは偽物を渡す）。
テストは偽物を渡して、ネットワークも Java も使わずに動かす。
鍵（ODPT_API_KEY・REINFOLIB_API_KEY）は URL や見出しに付けるが、ログ・レポートには出さない。
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any, Protocol

import httpx
from shapely.geometry.base import BaseGeometry

from rehearsal.domain import BBox, RegionConfig
from rehearsal_pipeline.gtfs import ValidationSummary

# --- 取得（HTTP） ---


class Fetcher(Protocol):
    def get(
        self,
        url: str,
        *,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> bytes:
        """url の中身。見つからなければ FileNotFoundError、ほかの失敗は RuntimeError。"""
        ...


class HttpFetcher:
    def __init__(self, timeout_s: float = 600.0) -> None:
        self._timeout = timeout_s

    def get(
        self,
        url: str,
        *,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> bytes:
        with httpx.Client(timeout=self._timeout, follow_redirects=True) as client:
            res = client.get(url, params=params, headers=headers)
        if res.status_code == 404:
            raise FileNotFoundError(f"見つかりません（404）：{_safe_url(url)}")
        if res.status_code >= 400:
            raise RuntimeError(f"取得できませんでした（HTTP {res.status_code}）：{_safe_url(url)}")
        return res.content


class OfflineFetcher:
    """ネットワークを使わない偽物。登録した URL だけを返す（テスト用）。"""

    def __init__(self, responses: dict[str, bytes] | None = None) -> None:
        self.responses = dict(responses or {})
        self.requested: list[str] = []

    def get(
        self,
        url: str,
        *,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> bytes:
        self.requested.append(url)
        if url in self.responses:
            return self.responses[url]
        raise FileNotFoundError(f"オフラインのため取得できません：{url}")


def _safe_url(url: str) -> str:
    """鍵が混ざらないよう、? より後ろを落とした URL。"""
    return url.split("?", 1)[0]


# --- GTFS の検証 ---


class GtfsValidator(Protocol):
    name: str

    def validate(self, feed_zip: bytes, work_dir: Path) -> ValidationSummary: ...


REQUIRED_GTFS_FILES = ("agency.txt", "stops.txt", "routes.txt", "trips.txt", "stop_times.txt")


class BasicGtfsValidator:
    """Java を使わない簡単な検証（必須の表がそろい、列名があるか）。

    gtfs-validator が使えないとき用。
    """

    name = "basic"

    def validate(self, feed_zip: bytes, work_dir: Path) -> ValidationSummary:
        errors: dict[str, int] = {}
        try:
            with zipfile.ZipFile(BytesIO(feed_zip)) as zf:
                names = set(zf.namelist())
                for required in REQUIRED_GTFS_FILES:
                    if required not in names:
                        errors["missing_required_file"] = errors.get("missing_required_file", 0) + 1
                if "calendar.txt" not in names and "calendar_dates.txt" not in names:
                    errors["missing_calendar_and_calendar_date_files"] = 1
                for name in sorted(names & set(REQUIRED_GTFS_FILES)):
                    header = zf.read(name).decode("utf-8-sig").splitlines()[:1]
                    if not header or not header[0].strip():
                        errors["empty_file"] = errors.get("empty_file", 0) + 1
        except zipfile.BadZipFile:
            errors["invalid_zip"] = 1
        return ValidationSummary(
            errors=sum(errors.values()),
            warnings=0,
            infos=0,
            error_codes=errors,
            warning_codes={},
            report_dir=work_dir,
        )


class MobilityDataValidator:
    """MobilityData の gtfs-validator（Java）。jar は .cache/gtfs-validator に取る。"""

    name = "gtfs-validator"

    def __init__(self, cache_dir: Path, *, date: str | None) -> None:
        self._cache_dir = cache_dir
        self._date = date

    def validate(self, feed_zip: bytes, work_dir: Path) -> ValidationSummary:
        from rehearsal_pipeline.gtfs import validate_gtfs

        work_dir.mkdir(parents=True, exist_ok=True)
        feed = work_dir / "feed.zip"
        feed.write_bytes(feed_zip)
        return validate_gtfs(feed, work_dir / "report", self._cache_dir, date=self._date)


# --- 標高タイル ---


class TileSource(Protocol):
    def tile(self, z: int, x: int, y: int) -> bytes | None:
        """地理院の標高タイル（PNG）。海などタイルが無ければ None。"""
        ...


class CachedHttpTileSource:
    """地理院タイルを取り、置き場の raw/dem/tiles にためる（2回目からは取らない）。

    取るたびに間を空ける。
    """

    def __init__(
        self,
        url_template: str,
        cache: TileCache,
        fetcher: Fetcher,
        *,
        interval_s: float,
        sleep: Callable[[float], None],
    ) -> None:
        self._url = url_template
        self._cache = cache
        self._fetcher = fetcher
        self._interval = interval_s
        self._sleep = sleep
        self.downloaded = 0
        self.from_cache = 0

    def tile(self, z: int, x: int, y: int) -> bytes | None:
        key = f"raw/dem/tiles/{z}/{x}/{y}"
        if self._cache.exists(key + ".png"):
            self.from_cache += 1
            return self._cache.read_bytes(key + ".png")
        if self._cache.exists(key + ".missing"):
            self.from_cache += 1
            return None
        if self.downloaded:
            self._sleep(self._interval)
        self.downloaded += 1
        try:
            data = self._fetcher.get(self._url.format(z=z, x=x, y=y))
        except FileNotFoundError:
            self._cache.write_bytes(key + ".missing", b"")
            return None
        self._cache.write_bytes(key + ".png", data)
        return data


class TileCache(Protocol):
    def exists(self, key: str) -> bool: ...
    def read_bytes(self, key: str) -> bytes: ...
    def write_bytes(self, key: str, data: bytes) -> None: ...


@dataclass
class DictTileSource:
    """手元で作ったタイル（テスト用）。"""

    tiles: dict[tuple[int, int, int], bytes] = field(default_factory=dict)

    def tile(self, z: int, x: int, y: int) -> bytes | None:
        return self.tiles.get((z, x, y))


# --- 医療機関・役所（不動産情報ライブラリ API） ---


@dataclass(frozen=True)
class ExternalPlace:
    source_id: str
    category: str
    name: str
    lat: float
    lon: float


class MedicalFacilitySource(Protocol):
    name: str

    def facilities(self, region: RegionConfig) -> list[ExternalPlace]: ...


# 混んでいるとき（HTTP 429 など）に待つ秒数。だんだん長くする
RETRY_WAITS_S = (10.0, 30.0, 60.0)


class ReinfolibTiles:
    """不動産情報ライブラリ API を、タイル（z/x/y）ごとに GeoJSON で取る。

    鍵は見出しに付けるだけで、ログ・レポート・保存するファイルには出さない。
    """

    def __init__(
        self,
        api_key: str,
        url: str,
        zoom: int,
        fetcher: Fetcher,
        *,
        interval_s: float,
        max_tiles: int,
        sleep: Callable[[float], None],
        cache: TileCache | None = None,
    ) -> None:
        self._key = api_key
        self._url = url
        self._cache = cache
        self._zoom = zoom
        self._fetcher = fetcher
        self._interval = interval_s
        self._max_tiles = max_tiles
        self._sleep = sleep

    def features(self, boxes: list[BBox]) -> Iterator[dict[str, Any]]:
        from rehearsal_pipeline.tiles import tiles_for_bbox

        tiles = sorted({t for box in boxes for t in tiles_for_bbox(box, self._zoom)})
        if len(tiles) > self._max_tiles:
            raise RuntimeError(f"不動産情報ライブラリのタイルが多すぎます（{len(tiles)} 枚）")
        requested = False
        for x, y in tiles:
            name = self._url.rsplit("/", 1)[-1]
            key = f"raw/reinfolib/{name}/{self._zoom}-{x}-{y}.json"
            if self._cache is not None and self._cache.exists(key):
                yield from json.loads(self._cache.read_bytes(key))
                continue
            if requested:
                self._sleep(self._interval)
            requested = True
            features = self._tile(x, y)
            if self._cache is not None:
                text = json.dumps(features, ensure_ascii=False)
                self._cache.write_bytes(key, text.encode("utf-8"))
            yield from features

    def _tile(self, x: int, y: int) -> list[dict[str, Any]]:
        """1枚ぶん。混んでいるとエラーや GeoJSON でない応答が返るので、待って取り直す。"""
        for wait in (*RETRY_WAITS_S, None):
            try:
                data = self._fetcher.get(
                    self._url,
                    params={
                        "response_format": "geojson",
                        "z": str(self._zoom),
                        "x": str(x),
                        "y": str(y),
                    },
                    headers={"Ocp-Apim-Subscription-Key": self._key},
                )
            except FileNotFoundError:  # データの無いタイル（海など）
                return []
            except (RuntimeError, httpx.HTTPError):
                if wait is None:
                    raise
                self._sleep(wait)
                continue
            body = json.loads(data)
            if isinstance(body, dict) and isinstance(body.get("features"), list):
                features: list[dict[str, Any]] = body["features"]
                return features
            if wait is not None:
                self._sleep(wait)
        # 0件とみなすと、データの抜けに気づけない
        raise RuntimeError("不動産情報ライブラリの応答が GeoJSON ではありません")


class ReinfolibMedicalSource:
    """不動産情報ライブラリ API（医療機関 XKT010）。"""

    name = "不動産情報ライブラリ（医療機関）"

    def __init__(self, tiles: ReinfolibTiles) -> None:
        self._tiles = tiles

    def facilities(self, region: RegionConfig) -> list[ExternalPlace]:
        out: dict[str, ExternalPlace] = {}
        for place in parse_reinfolib_medical(self._tiles.features(region.area_boxes())):
            if region.covers(place.lat, place.lon):
                out[place.source_id] = place
        return [out[k] for k in sorted(out)]


# 医療機関分類（P04_001_name_ja）から行き先の種類へ。歯科診療所は「通院」の候補に入れない
REINFOLIB_KIND = {"病院": "hospital", "診療所": "clinic"}


def parse_reinfolib_medical(features: Iterable[dict[str, Any]]) -> list[ExternalPlace]:
    places = []
    for feature in features:
        props = feature.get("properties") or {}
        geometry = feature.get("geometry") or {}
        kind = REINFOLIB_KIND.get(str(props.get("P04_001_name_ja", "")))
        coords = geometry.get("coordinates") or []
        name = str(props.get("P04_002_ja") or "").strip()
        if kind is None or geometry.get("type") != "Point" or len(coords) < 2 or not name:
            continue
        key = hashlib.sha1(f"{name}|{coords[0]}|{coords[1]}".encode()).hexdigest()[:12]
        places.append(
            ExternalPlace(f"reinfolib-{key}", kind, name, float(coords[1]), float(coords[0]))
        )
    return places


# --- 250m メッシュの将来推計人口（不動産情報ライブラリ API） ---


class MeshPopulationSource(Protocol):
    name: str

    def populations(self, area: BaseGeometry, municipality_code: str) -> dict[str, float | None]:
        """市町村のメッシュ番号ごとの75歳以上人口。値の無いメッシュは None（不明）。"""
        ...


class ReinfolibPopulationSource:
    """不動産情報ライブラリ API（将来推計人口 250m メッシュ XKT013）。"""

    name = "不動産情報ライブラリ（将来推計人口 250m メッシュ）"

    def __init__(self, tiles: ReinfolibTiles, year: int) -> None:
        self._tiles = tiles
        self._year = year

    def populations(self, area: BaseGeometry, municipality_code: str) -> dict[str, float | None]:
        west, south, east, north = area.bounds
        box = BBox(west=west, south=south, east=east, north=north)
        return parse_reinfolib_population(
            self._tiles.features([box]), municipality_code, self._year
        )


HIDDEN_MARK = "*"


def parse_reinfolib_population(
    features: Iterable[dict[str, Any]], municipality_code: str, year: int
) -> dict[str, float | None]:
    """XKT013 の応答から、その市町村の75歳以上人口（PTD_<年>）を読む。

    HITOKU<年> が「*」のメッシュは秘匿されていて、値は 0 と入っているが、人数は別のメッシュ
    （GASSAN<年>）に足されている。0 人ではないので「不明」にする。
    「@」は合算を受けた側で、値はそのまま使う（市町村の合計は変わらない）。
    """
    found: dict[str, float | None] = {}
    for feature in features:
        props = feature.get("properties") or {}
        mesh = str(props.get("MESH_ID") or "")
        if str(props.get("SHICODE") or "") != municipality_code or len(mesh) != 10:
            continue
        value = props.get(f"PTD_{year}")
        hidden = str(props.get(f"HITOKU{year}") or "").strip() == HIDDEN_MARK
        found[mesh] = None if value is None or hidden else float(value)
    return found


# --- OTP のグラフ ---


class GraphBuilder(Protocol):
    def build(self, region: RegionConfig, graph_dir: Path) -> Path:
        """graph_dir に置いたデータでグラフを作り、graph.obj の場所を返す。"""
        ...


class OtpGraphBuilder:
    """OpenTripPlanner でグラフを作る（make otp-build と同じ手順）。"""

    def __init__(self, repo_root: Path, runner: str) -> None:
        self._root = repo_root
        self._runner = runner

    def build(self, region: RegionConfig, graph_dir: Path) -> Path:
        from rehearsal_pipeline import otp

        return otp.run_graph_build(otp.OtpPaths(self._root), region, self._runner)  # type: ignore[arg-type]
