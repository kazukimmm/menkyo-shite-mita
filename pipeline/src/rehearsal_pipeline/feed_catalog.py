"""GTFS データリポジトリ（gtfs-data.jp）の公開 API から、県のフィード一覧を取る（list-feeds）。

API の説明：http://docs.gtfs-data.jp/api.v2.html（ベータ公開版 2.0）。
- 一覧：GET {base}/feeds?pref=<都道府県コード>
- バス停：GET {base}/organizations/{組織}/feeds/{フィード}/files/stops.geojson?rid=current
- 本体：GET {base}/organizations/{組織}/feeds/{フィード}/files/feed.zip?rid=current

取得は sources.Fetcher の差し替え口を通す（テストは OfflineFetcher）。
バス停の座標はデモ地域の四角に入るかの判定にだけ使い、レポートやログには件数しか書かない。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlencode

from rehearsal.domain import BBox, GtfsFeed, RegionConfig
from rehearsal_pipeline.sources import Fetcher

SOURCE = "gtfs-data-jp"


@dataclass(frozen=True)
class CatalogFeed:
    organization_id: str
    feed_id: str
    organization_name: str
    feed_name: str
    license: str
    license_url: str
    valid_from: date | None
    valid_to: date | None
    discontinued: bool

    @property
    def key(self) -> str:
        return f"{self.organization_id}/{self.feed_id}"

    def zip_url(self, base_url: str) -> str:
        return f"{self._feed_url(base_url)}/files/feed.zip?rid=current"

    def stops_url(self, base_url: str) -> str:
        return f"{self._feed_url(base_url)}/files/stops.geojson?rid=current"

    def _feed_url(self, base_url: str) -> str:
        return f"{base_url.rstrip('/')}/organizations/{self.organization_id}/feeds/{self.feed_id}"


@dataclass
class FeedRow:
    """一覧の1行：デモ地域にあるバス停の数と、地域設定のどのフィードに当たるか。"""

    feed: CatalogFeed
    demo_stops: dict[str, int] = field(default_factory=dict)  # デモ地域の名前 → バス停の数
    stops_total: int | None = None  # None はバス停を取れなかった
    config_id: str | None = None

    @property
    def runs_in_demo(self) -> bool:
        return any(self.demo_stops.values())


def _date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def feeds_url(base_url: str, pref: int) -> str:
    return f"{base_url.rstrip('/')}/feeds?{urlencode({'pref': pref})}"


def parse_feeds(data: bytes) -> list[CatalogFeed]:
    body = json.loads(data)
    if body.get("code") != 200:
        raise RuntimeError(
            f"一覧を取れませんでした（code {body.get('code')}：{body.get('message')}）"
        )
    feeds = [
        CatalogFeed(
            organization_id=str(f["organization_id"]),
            feed_id=str(f["feed_id"]),
            organization_name=str(f.get("organization_name") or ""),
            feed_name=str(f.get("feed_name") or ""),
            license=str(f.get("feed_license") or ""),
            license_url=str(f.get("feed_license_url") or ""),
            valid_from=_date(f.get("latest_feed_start_date")),
            valid_to=_date(f.get("latest_feed_end_date")),
            discontinued=bool(f.get("feed_is_discontinued")),
        )
        for f in body.get("body") or []
    ]
    return sorted(feeds, key=lambda f: f.key)


def stop_points(data: bytes) -> list[tuple[float, float]]:
    """stops.geojson の点（lat, lon）。"""
    points = []
    for feature in json.loads(data).get("features") or []:
        geometry = feature.get("geometry") or {}
        if geometry.get("type") == "Point":
            lon, lat = geometry["coordinates"][:2]
            points.append((float(lat), float(lon)))
    return points


def count_in_boxes(points: list[tuple[float, float]], boxes: dict[str, BBox]) -> dict[str, int]:
    return {
        name: sum(1 for lat, lon in points if box.contains(lat, lon)) for name, box in boxes.items()
    }


def match_config(feed: CatalogFeed, configured: list[GtfsFeed], base_url: str) -> str | None:
    """地域設定のフィードのうち、URL が同じもの（なければ None＝未登録）。"""
    url = feed.zip_url(base_url).split("?", 1)[0]
    for c in configured:
        if c.url and c.url.split("?", 1)[0] == url:
            return c.id
    return None


def prefecture_code(region: RegionConfig) -> int:
    """県全域コード（例：39000）の先頭2桁＝都道府県コード。"""
    return int(region.prefecture_wide_code[:2])


def list_feeds(
    region: RegionConfig,
    fetcher: Fetcher,
    *,
    base_url: str,
    with_stops: bool = True,
    sleep: object = None,
    interval_s: float = 0.0,
) -> list[FeedRow]:
    """都道府県のフィード一覧。with_stops ならバス停を取り、デモ地域の四角に入る数を数える。"""
    catalog = parse_feeds(fetcher.get(feeds_url(base_url, prefecture_code(region))))
    boxes = {m.name: m.bbox for m in region.demo_municipalities}
    rows = []
    for feed in catalog:
        row = FeedRow(feed=feed, config_id=match_config(feed, region.gtfs_feeds, base_url))
        if with_stops and boxes:
            try:
                points = stop_points(fetcher.get(feed.stops_url(base_url)))
            except (FileNotFoundError, RuntimeError, ValueError, KeyError):
                points = None
            if points is not None:
                row.stops_total = len(points)
                row.demo_stops = count_in_boxes(points, boxes)
            if callable(sleep) and interval_s:
                sleep(interval_s)
        rows.append(row)
    return rows


def render_table(rows: list[FeedRow], demo_names: list[str]) -> str:
    head = [
        "組織/フィード",
        "名前",
        "ライセンス",
        "有効期間",
        *[f"{n}のバス停" for n in demo_names],
        "設定",
    ]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        f = r.feed
        period = f"{f.valid_from or '?'}〜{f.valid_to or '?'}" + (
            "（運行終了）" if f.discontinued else ""
        )
        stops = ["?" if r.stops_total is None else str(r.demo_stops.get(n, 0)) for n in demo_names]
        cells = [
            f.key,
            f"{f.organization_name} {f.feed_name}",
            f.license or "（不明）",
            period,
            *stops,
            r.config_id or "未登録",
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)
