"""住所検索（Geocoder）の実装。

住所の文字列と結果の座標はログにもエラーメッセージにも出さない。
"""

from __future__ import annotations

import unicodedata
from functools import cached_property
from typing import Any

import httpx

from rehearsal.adapters.common import (
    SamplePolicy,
    check_sample,
    describe_error,
    parse_bool,
    parse_list,
    read_csv_rows,
)
from rehearsal.domain import BBox, DatasetStatus, GeocodeCandidate
from rehearsal.ports import Storage

DATASET_NAME = "住所検索"

GSI_ADDRESS_SEARCH_URL = "https://msearch.gsi.go.jp/address-search/AddressSearch"
GSI_SOURCE = "国土地理院 住所検索API"

ADDRESS_COLUMNS = [
    "id",
    "label",
    "aliases",
    "lat",
    "lon",
    "scenario",
    "expected",
    "note",
    "is_sample",
]


def _normalize(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


class GeocoderError(RuntimeError):
    """住所検索に失敗した（住所そのものはメッセージに入れない）。"""


class FixtureGeocoder:
    """架空のサンプル住所だけを返す。"""

    implemented = True

    def __init__(self, storage: Storage, key: str) -> None:
        self._storage = storage
        self._key = key

    @cached_property
    def entries(self) -> list[tuple[list[str], GeocodeCandidate, dict[str, str]]]:
        result = []
        for number, row in enumerate(read_csv_rows(self._storage, self._key), start=2):
            try:
                candidate = GeocodeCandidate(
                    label=row["label"],
                    lat=float(row["lat"]),
                    lon=float(row["lon"]),
                    source="SAMPLE",
                    is_sample=bool(parse_bool(row.get("is_sample"), default=False)),
                )
            except (ValueError, KeyError) as e:
                raise describe_error(self._key, number, e) from e
            check_sample(self._key, number, candidate.is_sample, SamplePolicy.ONLY)
            names = [_normalize(n) for n in [row["label"], *parse_list(row.get("aliases"))]]
            result.append((names, candidate, row))
        return result

    def search(self, query: str) -> list[GeocodeCandidate]:
        q = _normalize(query)
        if not q:
            return []
        return [c for names, c, _ in self.entries if any(q in n or n in q for n in names)]

    def describe(self) -> DatasetStatus:
        return DatasetStatus(
            name=DATASET_NAME, count=len(self.entries), note="サンプル住所のみ", is_sample=True
        )


class GsiGeocoder:
    """国土地理院の住所検索API を呼ぶ。bbox を渡すと地域の外の候補を除く。"""

    implemented = True

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        bbox: BBox | None = None,
        timeout_s: float = 10.0,
        max_results: int = 10,
    ) -> None:
        self._client = client or httpx.Client(timeout=timeout_s)
        self._bbox = bbox
        self._max_results = max_results

    def search(self, query: str) -> list[GeocodeCandidate]:
        if not query.strip():
            return []
        try:
            response = self._client.get(GSI_ADDRESS_SEARCH_URL, params={"q": query.strip()})
            response.raise_for_status()
            payload: Any = response.json()
        except httpx.HTTPStatusError as e:
            raise GeocoderError(
                f"住所検索API がエラーを返しました（{e.response.status_code}）"
            ) from e
        except (httpx.HTTPError, ValueError) as e:
            raise GeocoderError(f"住所検索API に接続できませんでした（{type(e).__name__}）") from e
        if not isinstance(payload, list):
            raise GeocoderError("住所検索API の応答の形が想定と違います")

        candidates: list[GeocodeCandidate] = []
        for feature in payload:
            try:
                lon, lat = feature["geometry"]["coordinates"][:2]
                label = str(feature["properties"]["title"])
                candidate = GeocodeCandidate(
                    label=label, lat=float(lat), lon=float(lon), source=GSI_SOURCE, is_sample=False
                )
            except (KeyError, TypeError, ValueError):
                continue  # 形の違う候補は飛ばす
            if self._bbox is None or self._bbox.contains(candidate.lat, candidate.lon):
                candidates.append(candidate)
            if len(candidates) >= self._max_results:
                break
        return candidates

    def describe(self) -> DatasetStatus:
        return DatasetStatus(name=DATASET_NAME, count=None, note=GSI_SOURCE)


class UnavailableGeocoder:
    """使える住所検索が無いとき（DATA_MODE=real で GEOCODER=fixture など）。候補0件を返す。"""

    implemented = True

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def search(self, query: str) -> list[GeocodeCandidate]:
        return []

    def describe(self) -> DatasetStatus:
        return DatasetStatus(name=DATASET_NAME, count=None, note=self.reason)
