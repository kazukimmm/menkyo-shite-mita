"""運賃の補助テーブル（data/manual/fares/<フィードID>.csv）。

運賃ファイル（fare_attributes.txt / fare_rules.txt、または Fares v2）の無いフィードに、
人が公式サイトなどで調べた運賃を足す。validate-gtfs が clean に置くときに、
GTFS の運賃ファイルとして書き足す（OTP がそのまま読める）。
元のフィードに運賃があるときは使わない（元のフィードを優先する）。

列（書き方は data/manual/fares/README.md）：
- kind：flat（均一運賃）/ section（区間ごとの運賃）
- route_id：空ならフィードのすべての路線。入れればその路線だけ
- from_stop_id・to_stop_id：section のときの乗る停留所・降りる停留所（逆向きにも同じ運賃を使う）
- fare_yen：大人の普通運賃（円）
- source_url・as_of：出典と時点（必ず入れる）
- note：メモ

補助テーブルで足した運賃の fare_id は「manual_」で始める（健康診断が見分ける）。
運賃が分からない区間には何も足さない（0 円にしない。結果では「運賃不明」になる）。
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

FARES_DIR = ("data", "manual", "fares")
MANUAL_PREFIX = "manual_"
COLUMNS = (
    "kind",
    "route_id",
    "from_stop_id",
    "to_stop_id",
    "fare_yen",
    "source_url",
    "as_of",
    "note",
)
FARE_FILES = ("fare_attributes.txt", "fare_rules.txt", "fare_products.txt", "fare_leg_rules.txt")


class FareTableError(ValueError):
    """補助テーブルの書き方の誤り（どの行か・何が違うかを出す）。"""


@dataclass(frozen=True)
class FareRow:
    kind: Literal["flat", "section"]
    route_id: str
    from_stop_id: str
    to_stop_id: str
    fare_yen: int
    source_url: str
    as_of: date
    note: str = ""


def table_path(repo_root: Path, feed_id: str) -> Path:
    return repo_root.joinpath(*FARES_DIR, f"{feed_id}.csv")


def parse_fare_table(text: str, *, name: str = "fares.csv") -> list[FareRow]:
    """補助テーブルを読む。「#」で始まる行は説明として飛ばす。見出しだけなら空のリスト。"""
    lines = [line for line in text.splitlines() if line.strip() and not line.startswith("#")]
    if not lines:
        return []
    reader = csv.DictReader(lines)
    missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise FareTableError(f"{name}：列がありません：{', '.join(missing)}")
    rows = []
    for n, raw in enumerate(reader, start=2):
        r = {k: (v or "").strip() for k, v in raw.items() if k}
        where = f"{name} の {n} 行目"
        kind = r["kind"]
        if kind not in ("flat", "section"):
            raise FareTableError(f"{where}：kind は flat か section（{kind!r}）")
        if kind == "section" and not (r["from_stop_id"] and r["to_stop_id"]):
            raise FareTableError(f"{where}：section には from_stop_id と to_stop_id が要ります")
        if kind == "flat" and (r["from_stop_id"] or r["to_stop_id"]):
            raise FareTableError(f"{where}：flat に停留所は書きません")
        try:
            fare = int(r["fare_yen"])
        except ValueError as e:
            raise FareTableError(f"{where}：fare_yen は整数（円）：{r['fare_yen']!r}") from e
        if fare < 0:
            raise FareTableError(f"{where}：fare_yen は 0 以上")
        if not r["source_url"].startswith(("http://", "https://")):
            raise FareTableError(f"{where}：source_url（出典の URL）を入れてください")
        try:
            as_of = date.fromisoformat(r["as_of"])
        except ValueError as e:
            raise FareTableError(f"{where}：as_of は YYYY-MM-DD：{r['as_of']!r}") from e
        rows.append(
            FareRow(
                kind=kind,  # type: ignore[arg-type]
                route_id=r["route_id"],
                from_stop_id=r["from_stop_id"],
                to_stop_id=r["to_stop_id"],
                fare_yen=fare,
                source_url=r["source_url"],
                as_of=as_of,
                note=r.get("note", ""),
            )
        )
    return rows


def _read(z: zipfile.ZipFile, name: str) -> list[dict[str, str]]:
    if name not in z.namelist():
        return []
    return list(csv.DictReader(io.StringIO(z.read(name).decode("utf-8-sig"))))


def has_fares(data: bytes) -> bool:
    """GTFS に運賃ファイル（v1 か v2）があるか。"""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        v1 = _read(z, "fare_attributes.txt") and _read(z, "fare_rules.txt")
        v2 = _read(z, "fare_products.txt") and _read(z, "fare_leg_rules.txt")
        return bool(v1 or v2)


def _csv(header: list[str], rows: list[dict[str, str]]) -> str:
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=header, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return out.getvalue()


@dataclass(frozen=True)
class Applied:
    data: bytes
    rules: int  # 書いた fare_rules の行数
    unknown_routes: list[str]  # 補助テーブルにあるが GTFS に無い路線
    unknown_stops: list[str]  # 補助テーブルにあるが GTFS に無い停留所


def apply_fare_table(data: bytes, rows: list[FareRow]) -> Applied:
    """GTFS の zip に、補助テーブルの運賃を fare_attributes / fare_rules として書き足す。

    均一運賃は路線ごとに1行。区間運賃は停留所に区間用の zone_id を付け、両向きに1行ずつ書く。
    事業者が複数あるフィードでは、路線の事業者ごとに運賃（fare_id）を分ける。
    """
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = {n: z.read(n) for n in z.namelist()}
        routes = _read(z, "routes.txt")
        stops = _read(z, "stops.txt")
        agencies = [a.get("agency_id", "").strip() for a in _read(z, "agency.txt")]
    route_agency = {r["route_id"]: (r.get("agency_id") or "").strip() for r in routes}
    many_agencies = len({a for a in agencies if a}) > 1
    stop_ids = {s["stop_id"] for s in stops}
    unknown_routes = sorted({r.route_id for r in rows if r.route_id} - set(route_agency))
    unknown_stops = sorted(
        {s for r in rows if r.kind == "section" for s in (r.from_stop_id, r.to_stop_id)} - stop_ids
    )

    attributes: dict[str, dict[str, str]] = {}
    rules: list[dict[str, str]] = []
    zones: set[str] = set()

    def fare_id(price: int, agency: str) -> str:
        fid = f"{MANUAL_PREFIX}{price}" + (f"_{agency}" if many_agencies and agency else "")
        attributes.setdefault(
            fid,
            {
                "fare_id": fid,
                "price": str(price),
                "currency_type": "JPY",
                "payment_method": "0",
                "transfers": "0",
                "agency_id": agency if many_agencies else "",
            },
        )
        return fid

    seen: set[tuple[str, str, str, str]] = set()
    for row in rows:
        targets = [row.route_id] if row.route_id else sorted(route_agency)
        for route_id in targets:
            if route_id not in route_agency:
                continue
            fid = fare_id(row.fare_yen, route_agency[route_id])
            if row.kind == "flat":
                pairs = [("", "")]
            else:
                if row.from_stop_id not in stop_ids or row.to_stop_id not in stop_ids:
                    continue
                a, b = MANUAL_PREFIX + row.from_stop_id, MANUAL_PREFIX + row.to_stop_id
                zones.update((row.from_stop_id, row.to_stop_id))
                pairs = [(a, b), (b, a)]
            for origin, dest in pairs:
                key = (fid, route_id, origin, dest)
                if key in seen:
                    continue
                seen.add(key)
                rules.append(
                    {
                        "fare_id": fid,
                        "route_id": route_id,
                        "origin_id": origin,
                        "destination_id": dest,
                    }
                )

    if zones:
        header = list(stops[0].keys()) if stops else ["stop_id"]
        if "zone_id" not in header:
            header.append("zone_id")
        for s in stops:
            if s["stop_id"] in zones:
                s["zone_id"] = MANUAL_PREFIX + s["stop_id"]
            s.setdefault("zone_id", "")
        files["stops.txt"] = _csv(header, stops).encode("utf-8")
    for name in FARE_FILES:
        files.pop(name, None)
    if rules:
        files["fare_attributes.txt"] = _csv(
            ["fare_id", "price", "currency_type", "payment_method", "transfers", "agency_id"],
            list(attributes.values()),
        ).encode("utf-8")
        files["fare_rules.txt"] = _csv(
            ["fare_id", "route_id", "origin_id", "destination_id"], rules
        ).encode("utf-8")

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, files[name])
    return Applied(out.getvalue(), len(rules), unknown_routes, unknown_stops)


def table_sources(rows: list[FareRow]) -> list[str]:
    """出典（URL と時点）を重ねずに並べる。"""
    seen = defaultdict(set)
    for r in rows:
        seen[r.source_url].add(r.as_of.isoformat())
    return [f"{url}（{'、'.join(sorted(days))}時点）" for url, days in sorted(seen.items())]
