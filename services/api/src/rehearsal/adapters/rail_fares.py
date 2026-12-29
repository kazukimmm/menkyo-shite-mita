"""鉄道の運賃表の読み込み（CSV と、運賃表の無い地域の空の表）。"""

from __future__ import annotations

import csv
import io

from rehearsal.adapters.common import DataFileError, parse_bool
from rehearsal.core.rail_fares import RailFare, RailFareTable
from rehearsal.domain import DatasetStatus
from rehearsal.domain.region import RailFareSource
from rehearsal.ports import Storage

NAME = "鉄道の運賃表"
COLUMNS = {
    "from_station",
    "to_station",
    "operator",
    "fare_adult_yen",
    "limited_express_fee_unreserved_yen",
    "needs_review",
}
# 2つの会社の合算の行で、会社の名前をつなぐ印
OPERATOR_JOIN = "＋"


def parse_rail_fares(text: str, source: RailFareSource, name: str = NAME) -> RailFareTable:
    """from_station・to_station で引ける表にする。書き方の誤りは行の番号を付けて失敗にする。"""
    reader = csv.DictReader(io.StringIO(text.removeprefix("\ufeff")))
    missing = COLUMNS - set(reader.fieldnames or [])
    if missing:
        raise DataFileError(f"{name}：列がありません（{'、'.join(sorted(missing))}）")
    fares: dict[tuple[str, str], RailFare] = {}
    for number, row in enumerate(reader, start=2):
        try:
            agencies = tuple(source.operators[o] for o in row["operator"].split(OPERATOR_JOIN))
        except KeyError as e:
            raise DataFileError(
                f"{name} {number}行目：地域設定に無い会社です（{e.args[0]}）"
            ) from None
        key = (row["from_station"], row["to_station"])
        if key in fares:
            raise DataFileError(f"{name} {number}行目：同じ区間が2回あります")
        try:
            express = row["limited_express_fee_unreserved_yen"]
            fares[key] = RailFare(
                agency_ids=agencies,
                fare_yen=int(row["fare_adult_yen"]),
                express_yen=int(express) if express else None,
                needs_review=parse_bool(row["needs_review"]) or False,
            )
        except ValueError as e:
            raise DataFileError(f"{name} {number}行目：{e}") from None
    return RailFareTable(
        fares=fares,
        junctions=tuple(source.junctions),
        express_route_ids=frozenset(source.limited_express_routes),
    )


class NoRailFares:
    """運賃表の無い地域（架空の町など）。鉄道の運賃は経路計算の答えのまま。"""

    implemented = True

    def table(self) -> RailFareTable | None:
        return None

    def describe(self) -> DatasetStatus:
        return DatasetStatus(name=NAME, count=None, note="この地域には無い")


class CsvRailFares:
    """pipeline が置いた運賃表（rehearsal/data_files.py の RAIL_FARES_KEY）。"""

    implemented = True

    def __init__(self, storage: Storage, key: str, source: RailFareSource) -> None:
        self._storage = storage
        self._key = key
        self._source = source
        self._table: RailFareTable | None = None

    def table(self) -> RailFareTable | None:
        if self._table is None and self._storage.exists(self._key):
            text = self._storage.read_bytes(self._key).decode("utf-8")
            self._table = parse_rail_fares(text, self._source)
        return self._table

    def describe(self) -> DatasetStatus:
        table = self.table()
        if table is None:
            return DatasetStatus(
                name=NAME, count=None, note="まだ無い（pipeline の fetch-gtfs を動かしてください）"
            )
        return DatasetStatus(name=NAME, count=len(table.fares))
