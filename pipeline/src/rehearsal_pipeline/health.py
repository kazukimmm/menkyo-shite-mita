"""データの健康診断（make data-report REGION=...）。

pipeline の成果物（置き場の raw / clean / build と build/reports）を読んで、
docs/data-report-<地域>.md に表で書く。データが無い項目は「未取得」と書き、
最後に「次に人がやること」を並べる。

- GTFS：フィードごとの出どころ・ライセンス・運賃ファイル・路線数・便数・有効期間・検証エラー数
- 基準週：全フィードの有効期間が重なる週（月〜日）があるか
- 24時を過ぎる便：フィードごと・デモ地域ごとの数（#48 の見直しの目安）
- 公開期間中の有効期間：公開を止めない最後の日まで、全フィードの有効期間が続くか
- 運賃の無いフィード：運賃ファイルが無く、補助テーブル（data/manual/fares）で補うもの
- 行き先：市町村ごとのスーパー・薬局・医療機関・役所の件数
- 返納支援：市町村ごとの件数と、GTFS の agency_id と紐づかないルール
- OTP：代表地点から実際に問い合わせ、徒歩区間に標高が入るか・運賃が出るか
- メッシュ：計算済みの割合と、失敗したメッシュ数
- 本物のデータで使う部品：DATA_MODE=real で使う部品が実装済みか・データがあるか
- 未実装のコード：骨組みのままの部品（人がデータを入れても直らないので「やること」とは分ける）

住所や緯度経度は書かない（CLAUDE.md ルール7）。日時も書かない（何度作っても同じ中身にする）。
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from rehearsal.adapters.common import DataNotReadyError, parse_bool
from rehearsal.adapters.factory import build_storage
from rehearsal.adapters.real_parts import (
    STORAGE_PART,
    real_mode_adapters,
    real_parts,
    unimplemented_adapters,
)
from rehearsal.core.geo import haversine_m
from rehearsal.data_files import (
    CLEAN_GTFS,
    FEED_STATUS_KEY,
    PLACES_KEY,
    RAIL_FARES_KEY,
    read_feed_status,
)
from rehearsal.domain import BBox
from rehearsal.domain.dataset import FeedStatus
from rehearsal.domain.routing import TRANSIT_MODES, LegMode, Location, TimeMode, WalkOptions
from rehearsal.domain.support import TRANSIT_SUPPORT_MODES
from rehearsal.ports import RoutingEngine, RoutingUnavailableError
from rehearsal.rehearsal_config import load_rehearsal_settings
from rehearsal_pipeline.fares import MANUAL_PREFIX, parse_fare_table, table_path
from rehearsal_pipeline.stages import PipelineContext, load_report
from rehearsal_pipeline.steps.gtfs import RAW_GTFS
from rehearsal_pipeline.steps.mesh import CELLS_DIR, FAILED_FILE, fingerprint
from rehearsal_pipeline.steps.run import STEP_NAMES
from rehearsal_pipeline.steps.support_rules import SUPPORT_RULES_KEY

MISSING = "未取得"
# 節の順番（見出しの先頭の言葉）。最後に「次に人がやること」が付く
SECTION_ORDER = (
    "GTFS",
    "基準週",
    "24時を過ぎる便",
    "公開期間中の有効期間",
    "運賃の無いフィード",
    "行き先",
    "返納支援",
    "OTP",
    "メッシュ",
    "本物のデータで使う部品",
    "未実装のコード",
)
TODO_SECTION = "次に人がやること"
PLACE_COLUMNS = (
    ("supermarket", "スーパー"),
    ("pharmacy", "薬局"),
    ("hospital", "病院"),
    ("clinic", "診療所"),
    ("city_office", "役所"),
    ("community_center", "公民館など"),
    ("senior_center", "老人福祉センター"),
)
# 0 件なら「手入力が必要」とするもの
MUST_HAVE = ("supermarket", "pharmacy")
# 代表地点ごとに、近いスーパーと、いちばん遠い行き先（バスに乗る経路になりやすい）に問い合わせる
PROBE_NEAREST = "supermarket"
PROBE_POINTS = 3
# 支援ルールの乗り物のうち、GTFS の事業者で絞れるもの（タクシー・デマンドは除く）
SUPPORT_TRANSIT_MODES = frozenset(m.value for m in TRANSIT_SUPPORT_MODES)
# 1週間の移動費に効く種類の支援
COST_SUPPORT_TYPES = frozenset(
    {"percent_off", "half_fare", "full_exemption", "special_fare", "annual_voucher"}
)


# --- GTFS ---


@dataclass
class FeedInfo:
    feed_id: str
    name: str
    state: str  # 未取得 / 検証で除外 / 使用中
    fares: str | None = None
    has_fares: bool = False
    routes: int | None = None
    trips: int | None = None
    start: date | None = None
    end: date | None = None
    errors: int | None = None
    agencies: set[str] = field(default_factory=set)
    # 24時を過ぎる時刻（arrival_time か departure_time が 24:00:00 以上）を含む便の数
    after_midnight: int | None = None
    # デモ地域ごと：24時を過ぎる時刻の停留所がその地域の四角に入る便の数
    after_midnight_by_area: dict[str, int] = field(default_factory=dict)
    # そのうち 24時を過ぎてその地域で乗れる（pickup_type が 1 以外の）便。降りるだけの便は入らない
    after_midnight_boardable_by_area: dict[str, int] = field(default_factory=dict)
    fares_from_table: bool = False
    source: str = ""
    license: str = ""


def _seconds(value: str) -> int | None:
    """GTFS の時刻（HH:MM:SS。24 時を超えてよい）を秒に。空や不正なら None。"""
    parts = value.strip().split(":")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None
    h, m, sec = (int(p) for p in parts)
    return h * 3600 + m * 60 + sec


MIDNIGHT = 24 * 3600


def _rows(z: zipfile.ZipFile, name: str) -> list[dict[str, str]]:
    if name not in z.namelist():
        return []
    text = z.read(name).decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def _date(value: str) -> date | None:
    try:
        return datetime.strptime(value.strip(), "%Y%m%d").date()
    except ValueError:
        return None


def inspect_feed(info: FeedInfo, data: bytes, areas: dict[str, BBox] | None = None) -> None:
    """GTFS の zip を読み、運賃ファイル・路線数・便数・有効期間・事業者・24時を過ぎる便を埋める。"""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        attributes = _rows(z, "fare_attributes.txt")
        if attributes and all(a.get("fare_id", "").startswith(MANUAL_PREFIX) for a in attributes):
            info.fares, info.has_fares = "補助テーブル（data/manual/fares）", True
            info.fares_from_table = True
        elif attributes and _rows(z, "fare_rules.txt"):
            info.fares, info.has_fares = "あり（fare_attributes / fare_rules）", True
        elif _rows(z, "fare_products.txt") and _rows(z, "fare_leg_rules.txt"):
            info.fares, info.has_fares = "あり（Fares v2）", True
        else:
            info.fares = "なし（補助テーブルが必要）"
        info.routes = len(_rows(z, "routes.txt"))
        info.trips = len(_rows(z, "trips.txt"))
        days: list[date] = []
        for row in _rows(z, "calendar.txt"):
            days += [
                d for d in (_date(row.get("start_date", "")), _date(row.get("end_date", ""))) if d
            ]
        for row in _rows(z, "calendar_dates.txt"):
            d = _date(row.get("date", ""))
            if d and row.get("exception_type", "").strip() == "1":
                days.append(d)
        if days:
            info.start, info.end = min(days), max(days)
        info.agencies = {r.get("agency_id", "").strip() for r in _rows(z, "agency.txt")} - {""}
        _count_after_midnight(info, z, areas or {})


def _count_after_midnight(info: FeedInfo, z: zipfile.ZipFile, areas: dict[str, BBox]) -> None:
    stops: dict[str, tuple[float, float]] = {}
    for row in _rows(z, "stops.txt"):
        try:
            stops[row["stop_id"]] = (float(row["stop_lat"]), float(row["stop_lon"]))
        except (KeyError, ValueError):
            continue
    late: set[str] = set()
    by_area: dict[str, set[str]] = {name: set() for name in areas}
    boardable: dict[str, set[str]] = {name: set() for name in areas}
    for row in _rows(z, "stop_times.txt"):
        times = [_seconds(row.get(k, "")) for k in ("arrival_time", "departure_time")]
        if not any(t is not None and t >= MIDNIGHT for t in times):
            continue
        trip = row.get("trip_id", "")
        late.add(trip)
        point = stops.get(row.get("stop_id", ""))
        if point is None:
            continue
        can_board = (row.get("pickup_type") or "0").strip() != "1"
        for name, box in areas.items():
            if box.contains(*point):
                by_area[name].add(trip)
                if can_board:
                    boardable[name].add(trip)
    info.after_midnight = len(late)
    info.after_midnight_by_area = {name: len(trips) for name, trips in by_area.items()}
    info.after_midnight_boardable_by_area = {name: len(t) for name, t in boardable.items()}


def common_week(feeds: list[FeedInfo]) -> tuple[date, date] | None:
    """全フィードの有効期間が重なる中で、最初のまるごとの週（月〜日）。無ければ None。"""
    periods = [(f.start, f.end) for f in feeds if f.start and f.end]
    if not periods or len(periods) != len(feeds):
        return None
    start = max(p[0] for p in periods)
    end = min(p[1] for p in periods)
    monday = start + timedelta(days=(7 - start.weekday()) % 7)
    sunday = monday + timedelta(days=6)
    return (monday, sunday) if sunday <= end else None


# --- 表 ---


@dataclass
class Table:
    headers: list[str]
    rows: list[list[str]]

    def render(self) -> str:
        if not self.rows:
            return ""
        lines = ["| " + " | ".join(self.headers) + " |", "|" + "---|" * len(self.headers)]
        lines += [
            "| " + " | ".join(cell.replace("|", "／") for cell in row) + " |" for row in self.rows
        ]
        return "\n".join(lines)


@dataclass
class Section:
    title: str
    table: Table | None = None
    notes: list[str] = field(default_factory=list)

    def render(self) -> str:
        parts = [f"## {self.title}"]
        if self.table and self.table.rows:
            parts.append(self.table.render())
        parts += self.notes
        return "\n\n".join(parts)


@dataclass
class HealthReport:
    region_id: str
    region_name: str
    is_sample: bool
    routing: str
    scope: str = "地域全体"
    sections: list[Section] = field(default_factory=list)
    todos: list[str] = field(default_factory=list)
    # 同じ作業を2回出さないための目印（pipeline のスキップと各節が同じことを言うとき）
    topics: set[str] = field(default_factory=set)

    def todo(self, text: str, topic: str | None = None) -> None:
        if topic is not None:
            if topic in self.topics:
                return
            self.topics.add(topic)
        if text not in self.todos:
            self.todos.append(text)

    def render(self) -> str:
        head = [
            f"# データの健康診断：{self.region_name}",
            f"`make data-report REGION={self.region_id}` が pipeline の成果物から作ったもの"
            "（手で直さない）。"
            f"データが無い項目は「{MISSING}」。経路計算：{self.routing}。"
            f"範囲：{self.scope}。",
        ]
        if self.is_sample:
            head.append("架空 SAMPLE：架空町のサンプルデータの診断です。")
        body = [s.render() for s in self.sections]
        todos = "\n".join(f"- {t}" for t in self.todos) if self.todos else "- なし"
        return "\n\n".join([*head, *body, f"## {TODO_SECTION}\n\n{todos}"]) + "\n"


# --- 置き場の読み取り ---


def _csv_rows(ctx: PipelineContext, key: str) -> list[dict[str, str]] | None:
    if not ctx.store.exists(key):
        return None
    text = ctx.store.read_bytes(key).decode("utf-8-sig")
    lines = [line for line in text.splitlines() if not line.startswith("#")]
    return list(csv.DictReader(lines))


def _feeds(ctx: PipelineContext) -> list[FeedInfo]:
    raw = {k.rsplit("/", 1)[-1].removesuffix(".zip"): k for k in ctx.store.list_keys(RAW_GTFS)}
    clean = {k.rsplit("/", 1)[-1].removesuffix(".zip"): k for k in ctx.store.list_keys(CLEAN_GTFS)}
    expired: set[str] = set()
    if ctx.store.exists(FEED_STATUS_KEY):
        status = read_feed_status(ctx.store.read_bytes(FEED_STATUS_KEY))
        expired = {f.id for f in status.feeds if f.status is FeedStatus.EXPIRED}
    validation = load_report(ctx, "validate-gtfs") or {}
    counts = validation.get("counts", {})
    feeds = []
    for feed in ctx.region.gtfs_feeds:
        key = clean.get(feed.id) or raw.get(feed.id)
        if feed.id in clean:
            state = "使用中"
        elif feed.id in expired:
            state = "対象外（期限切れ）"
        else:
            state = "検証で除外" if feed.id in raw else MISSING
        info = FeedInfo(feed.id, feed.name, state, source=feed.source, license=feed.license)
        if key and key.endswith(".zip"):
            inspect_feed(info, ctx.store.read_bytes(key), demo_areas(ctx))
        if f"errors:{feed.id}" in counts:
            info.errors = int(counts[f"errors:{feed.id}"])
        feeds.append(info)
    return feeds


def demo_areas(ctx: PipelineContext) -> dict[str, BBox]:
    """デモ地域の名前 → 四角（行政区域が入るまでは設定に手で書いた四角）。"""
    return {m.name: m.bbox for m in ctx.whole_region.demo_municipalities}


def _text(value: object | None) -> str:
    return MISSING if value is None else str(value)


def gtfs_section(report: HealthReport, feeds: list[FeedInfo]) -> list[FeedInfo]:
    table = Table(
        [
            "フィード",
            "出どころ",
            "ライセンス",
            "状態",
            "運賃ファイル",
            "路線数",
            "便数",
            "有効期間",
            "検証エラー",
        ],
        [],
    )
    for f in feeds:
        period = f"{f.start} 〜 {f.end}" if f.start and f.end else MISSING
        table.rows.append(
            [
                f.name,
                f.source or "（不明）",
                f.license or "（未記入）",
                f.state,
                _text(f.fares),
                _text(f.routes),
                _text(f.trips),
                period,
                _text(f.errors),
            ]
        )
        if f.state == MISSING:
            report.todo(
                f"GTFS「{f.name}」を取得する"
                "（地域設定の gtfs_feeds に url と license を入れて make pipeline）",
                topic=f"gtfs:{f.feed_id}",
            )
        if f.errors:
            report.todo(
                f"GTFS「{f.name}」の検証エラー {f.errors} 件を確かめる"
                "（build/reports/validate-gtfs.json）"
            )
    report.sections.append(Section("GTFS（時刻表）", table))
    return [f for f in feeds if f.state == "使用中"]


def base_week_section(report: HealthReport, used: list[FeedInfo]) -> None:
    if not used:
        report.sections.append(Section("基準週", notes=[f"{MISSING}（使える GTFS がありません）"]))
        return
    week = common_week(used)
    if week:
        note = f"あり：{week[0]}（月）〜 {week[1]}（日）から、全フィードの有効期間が重なっています"
    else:
        note = "なし：全フィードの有効期間が重なるまるごとの週がありません"
        report.todo(
            "GTFS の有効期間が重なる週が無い：古いフィードを取り直すか、基準週を設定で決める"
        )
    report.sections.append(Section("基準週", notes=[note]))


def after_midnight_section(
    report: HealthReport, used: list[FeedInfo], areas: dict[str, BBox]
) -> None:
    title = "24時を過ぎる便（#48）"
    if not used:
        report.sections.append(Section(title, notes=[f"{MISSING}（使える GTFS がありません）"]))
        return
    names = list(areas)
    table = Table(
        [
            "フィード",
            "24時を過ぎる便",
            *[f"うち{n}（乗れる便）" for n in names],
        ],
        [],
    )
    for f in used:
        table.rows.append(
            [
                f.name,
                _text(f.after_midnight),
                *[
                    f"{_text(f.after_midnight_by_area.get(n))}"
                    f"（{_text(f.after_midnight_boardable_by_area.get(n))}）"
                    for n in names
                ],
            ]
        )
    total = sum(f.after_midnight or 0 for f in used)
    in_demo = sum(sum(f.after_midnight_by_area.values()) for f in used)
    boardable = sum(sum(f.after_midnight_boardable_by_area.values()) for f in used)
    notes = [
        f"合計 {total} 便。arrival_time か departure_time が 24:00:00 以上の時刻を含む便を数えた。"
        "デモ地域の列は、24 時を過ぎた時刻の停留所がその地域の四角に入る便。"
        "（　）はそのうち、24 時を過ぎてその地域で乗れる便（pickup_type が 1 以外）。"
    ]
    if names and in_demo:
        notes.append(
            f"**デモ地域に {in_demo} 便あります**（そのうち乗れる便 {boardable}）。"
            "#48（前の日の深夜便の扱い）は乗れる便があれば見直す"
        )
        if boardable:
            report.todo(
                f"デモ地域に 24 時を過ぎて乗れる便が {boardable} 便ある："
                "docs/open-questions.md の #48（前の日の深夜便）を見直す"
            )
        else:
            notes.append("デモ地域では降りるだけの便なので、今の見方（#48）のままでよい")
    elif names:
        notes.append("デモ地域には 0 便：#48 は今の仮の見方のままでよい")
    report.sections.append(Section(title, table, notes))


def validity_section(report: HealthReport, used: list[FeedInfo], until: date) -> None:
    title = "公開期間中の有効期間"
    if not used:
        report.sections.append(Section(title, notes=[f"{MISSING}（使える GTFS がありません）"]))
        return
    table = Table(["フィード", "有効期間の終わり", f"{until} まで"], [])
    short = []
    for f in used:
        ok = f.end is not None and f.end >= until
        if not ok:
            short.append(f)
        table.rows.append([f.name, _text(f.end), "続く" if ok else "**切れる**"])
    if short:
        note = f"公開期間（{until} まで）の途中で切れるフィード：{len(short)} 件"
        for f in short:
            report.todo(
                f"GTFS「{f.name}」の有効期間が {_text(f.end)} で切れる"
                f"（公開は {until} まで）：新しい版が出たら make pipeline で取り直す"
            )
    else:
        note = f"全フィードが {until} まで有効です"
    report.sections.append(Section(title, table, [note]))


def fareless_section(report: HealthReport, ctx: PipelineContext, used: list[FeedInfo]) -> None:
    title = "運賃の無いフィード"
    table = Table(["フィード", "補助テーブル", "出典"], [])
    handmade = {g.id for g in ctx.region.gtfs_feeds if g.source == "manual"}
    for f in used:
        if f.has_fares and not f.fares_from_table:
            continue
        # 手で作った鉄道の時刻表の運賃は、駅と駅の運賃表（rail_fares）から引く
        rail = ctx.region.rail_fares
        if rail is not None and f.feed_id in handmade:
            state = f"鉄道の運賃表（{rail.path}）" if ctx.store.exists(RAIL_FARES_KEY) else "なし"
            table.rows.append([f.name, state, "各社の公式サイトの運賃表"])
            continue
        path = table_path(ctx.repo_root, f.feed_id)
        rel = ctx.rel(path)
        rows = parse_fare_table(path.read_text(encoding="utf-8"), name=rel) if path.exists() else []
        if f.fares_from_table:
            state = f"{rel}（{len(rows)} 行）"
            sources = "、".join(sorted({r.source_url for r in rows})) or "（なし）"
        else:
            state = f"{rel}（空）" if path.exists() else "なし"
            sources = "—"
            report.todo(
                f"GTFS「{f.name}」に運賃が無い：公式サイトで運賃を調べ、{rel} に"
                "出典の URL と時点つきで入れる（分かるまで、この路線の区間は「運賃不明」になる）"
            )
        table.rows.append([f.name, state, sources])
    notes = (
        ["運賃ファイルの無いフィードはありません"]
        if not table.rows
        else ["補助テーブルが空・無いフィードの区間は、結果で「運賃不明」になる（0 円にしない）"]
    )
    report.sections.append(Section(title, table, notes))


def _municipality_name(ctx: PipelineContext, code: str) -> str:
    if code == ctx.region.prefecture_wide_code:
        return f"県全域（{code}）"
    try:
        found = ctx.adapters().municipalities.get(code)
    except DataNotReadyError:
        return code
    return f"{found.name}（{code}）" if found else code


def places_section(report: HealthReport, ctx: PipelineContext, codes: set[str]) -> None:
    rows = _csv_rows(ctx, PLACES_KEY)
    if not rows:
        report.sections.append(Section("行き先", notes=[MISSING]))
        report.todo("行き先を作る（make pipeline の extract-places）")
        return
    counts: Counter[tuple[str, str]] = Counter(
        (r["municipality_code"], r["category"]) for r in rows
    )
    all_codes = sorted(codes | {r["municipality_code"] for r in rows})
    table = Table(["市町村", *[label for _, label in PLACE_COLUMNS], "判定"], [])
    for code in all_codes:
        values = [counts[(code, cat)] for cat, _ in PLACE_COLUMNS]
        lacking = [
            label for cat, label in PLACE_COLUMNS if cat in MUST_HAVE and counts[(code, cat)] == 0
        ]
        verdict = f"{'・'.join(lacking)}の手入力が必要" if lacking else "OK"
        name = _municipality_name(ctx, code)
        table.rows.append([name, *[str(v) for v in values], verdict])
        if lacking:
            report.todo(
                f"{name}の{'・'.join(lacking)}を data/manual/places_override.csv に手入力する"
            )
    notes = []
    medical = load_report(ctx, "extract-places") or {}
    for skip in medical.get("skipped", []):
        notes.append(f"スキップ：{skip['item']}（{skip['reason']}）")
    report.sections.append(Section("行き先", table, notes))


def support_section(report: HealthReport, ctx: PipelineContext, used: list[FeedInfo]) -> set[str]:
    rows = _csv_rows(ctx, SUPPORT_RULES_KEY)
    if rows is None or not rows:
        report.sections.append(Section("返納支援", notes=[f"{MISSING}（登録 0 件）"]))
        report.todo(
            "返納支援を data/manual/support_rules.csv に入力する"
            "（出典の URL と時点つき）→ make pipeline",
            topic="support",
        )
        return set()
    counts = Counter(r["municipality_code"] for r in rows)
    table = Table(
        ["市町村", "登録件数"],
        [[_municipality_name(ctx, c), str(counts[c])] for c in sorted(counts)],
    )
    agencies = set().union(*(f.agencies for f in used)) if used else set()
    notes = []
    review = [r["support_id"] for r in rows if parse_bool(r.get("needs_review"), default=True)]
    if review:
        notes.append(f"要確認（needs_review）：{len(review)} / {len(rows)} 件")
        report.todo(
            f"返納支援ルールの要確認 {len(review)} 件を原本で確かめ、needs_review を false にする"
            "（data/manual/support_rules.csv の review_note）",
            topic="support-review",
        )
    # 事業者か使える地域が空のものは、費用に入らない（core の rule_covers_leg）
    in_cost = [r for r in rows if r.get("type") in COST_SUPPORT_TYPES]

    def lacking(modes: frozenset[str], column: str) -> list[str]:
        return [
            r["support_id"]
            for r in in_cost
            if set(r.get("modes", "").split("|")) & modes and not (r.get(column) or "").strip()
        ]

    no_agency = lacking(SUPPORT_TRANSIT_MODES, "agency_ids")
    if no_agency:
        notes.append(
            "対象の事業者（agency_ids）が空の支援（バス・電車の費用に入れない）："
            + "、".join(no_agency)
        )
        report.todo(
            f"支援 {len(no_agency)} 件の対象の事業者を、GTFS の agency_id で"
            " data/manual/support_rules.csv の gtfs_agency_ids に入れる"
            "（候補は make support-scope。時刻表が無い事業者は空のままでよい）",
            topic="support-agency",
        )
    no_area = lacking(frozenset({"taxi"}), "applies_in_municipalities")
    if no_area:
        notes.append(
            "使える地域（applies_in_municipalities）が空の支援（タクシーの費用に入れない）："
            + "、".join(no_area)
        )
        report.todo(
            f"支援 {len(no_area)} 件の使える地域を原本で確かめ、"
            "data/manual/support_rules.csv の applies_in_municipalities に入れる",
            topic="support-area",
        )
    if not used:
        notes.append(f"GTFS の agency_id との照合：{MISSING}（使える GTFS がありません）")
    else:
        unmatched = Table(["支援", "市町村", "紐づかない agency_id"], [])
        for r in rows:
            ids = {a.strip() for a in r.get("agency_ids", "").split("|") if a.strip()}
            missing = sorted(ids - agencies)
            if missing:
                unmatched.rows.append(
                    [
                        r["support_id"],
                        _municipality_name(ctx, r["municipality_code"]),
                        "、".join(missing),
                    ]
                )
        if unmatched.rows:
            notes.append("GTFS の agency_id と紐づかない支援ルール：\n\n" + unmatched.render())
            report.todo("支援ルールの agency_ids を GTFS の agency.txt の agency_id に合わせる")
        else:
            notes.append("GTFS の agency_id と紐づかない支援ルール：なし")
    report.sections.append(Section("返納支援", table, notes))
    return set(counts)


def probe_targets(rows: list[dict[str, str]], lat: float, lon: float) -> list[dict[str, str]]:
    """問い合わせる行き先：近いスーパーと、いちばん遠い行き先（同じなら1つ）。"""

    def dist(r: dict[str, str]) -> float:
        return haversine_m(lat, lon, float(r["lat"]), float(r["lon"]))

    targets: list[dict[str, str]] = []
    supermarkets = [r for r in rows if r["category"] == PROBE_NEAREST]
    if supermarkets:
        targets.append(min(supermarkets, key=dist))
    if rows:
        far = max(rows, key=dist)
        if far not in targets:
            targets.append(far)
    return targets


def otp_section(report: HealthReport, ctx: PipelineContext, routing: RoutingEngine) -> None:
    title = "OTP（徒歩区間の標高・運賃）"
    if routing.name != "otp":
        report.sections.append(
            Section(
                title,
                notes=[f"未確認（経路計算が {routing.name}。本物の OTP に問い合わせていない）"],
            )
        )
        report.todo(
            "OTP を起動し（make otp-up REGION=…）、ROUTING_ENGINE=otp と OTP_URL を入れて"
            " make data-report をやり直す"
        )
        return
    try:
        routing.check()
    except RoutingUnavailableError:
        report.sections.append(Section(title, notes=["未確認（OTP に繋がりません）"]))
        report.todo("OTP を起動してから make data-report をやり直す")
        return
    points = ctx.region.sanity_points[:PROBE_POINTS]
    places = _csv_rows(ctx, PLACES_KEY) or []
    if not points or not places:
        missing = "代表地点（sanity_points）" if not points else "行き先"
        report.sections.append(Section(title, notes=[f"未確認（{missing}がありません）"]))
        return
    settings = load_rehearsal_settings(ctx.settings.config_dir)
    monday = settings.base_week_start - timedelta(days=settings.base_week_start.weekday())
    when = datetime.combine(monday, time(9, 0), tzinfo=ZoneInfo(ctx.region.timezone))
    # 計算の本体が経路を探すときと同じ「歩ける距離」で問い合わせる
    walk = WalkOptions(speed_mps=settings.walk_speed_mps, max_distance_m=settings.query_max_walk_m)
    table = Table(["地点", "行き先", "経路", "徒歩区間に標高", "運賃が出た区間"], [])
    walk_total = walk_with = fare_total = fare_with = 0
    for point in points:
        for place in probe_targets(places, point.lat, point.lon):
            try:
                itineraries = routing.plan_transit(
                    Location(lat=point.lat, lon=point.lon),
                    Location(lat=float(place["lat"]), lon=float(place["lon"])),
                    TimeMode.DEPART,
                    when,
                    walk,
                )
            except RoutingUnavailableError as e:
                table.rows.append(
                    [point.label, place["name"], f"失敗（{type(e).__name__}）", "-", "-"]
                )
                continue
            legs = [leg for it in itineraries for leg in it.legs]
            walks = [leg for leg in legs if leg.mode == LegMode.WALK]
            transit = [leg for leg in legs if leg.mode in TRANSIT_MODES]
            w = sum(1 for leg in walks if leg.elevation_profile)
            f = sum(1 for leg in transit if leg.fare_yen is not None)
            walk_total, walk_with = walk_total + len(walks), walk_with + w
            fare_total, fare_with = fare_total + len(transit), fare_with + f
            table.rows.append(
                [
                    point.label,
                    place["name"],
                    f"{len(itineraries)} 件",
                    f"{w} / {len(walks)}",
                    f"{f} / {len(transit)}",
                ]
            )
    notes = []
    if walk_total and walk_with == 0:
        notes.append("徒歩区間に標高が入っていません")
        report.todo(
            "OTP のグラフに標高が入っていない："
            "build-dem の結果と infra/otp/build-config.json の dem を確かめる"
        )
    if table.rows and fare_total == 0:
        notes.append("運賃は未確認（公共交通の区間を含む経路が出ませんでした）")
        report.todo("OTP の運賃を確かめる：バスに乗る経路になる代表地点を sanity_points に足す")
    if fare_total and fare_with == 0:
        notes.append("運賃が結果に出ていません")
        report.todo(
            "OTP の結果に運賃が出ない：GTFS の運賃ファイルと build-config.json の fares を確かめる"
        )
    if not table.rows:
        notes.append("未確認（代表地点の近くに行き先がありません）")
    report.sections.append(Section(title, table, notes))


def mesh_section(report: HealthReport, ctx: PipelineContext) -> set[str]:
    title = "メッシュ（250m）の一括計算"
    try:
        cells = ctx.adapters().meshes.list_cells()
    except DataNotReadyError:
        report.sections.append(Section(title, notes=[MISSING]))
        report.todo(
            "メッシュを作る（make pipeline の fetch-mesh-population）", topic="mesh-population"
        )
        return set()
    mark = fingerprint(ctx)
    colors: Counter[str] = Counter()
    for cell in cells:
        key = f"{CELLS_DIR}/{cell.mesh_code}.json"
        if ctx.store.exists(key):
            saved = json.loads(ctx.store.read_bytes(key))
            if saved.get("fingerprint") == mark:
                colors[saved["summary"]["status"]] += 1
    done = colors.total()
    failed = json.loads(ctx.store.read_bytes(FAILED_FILE)) if ctx.store.exists(FAILED_FILE) else []
    ratio = f"{done / len(cells):.0%}" if cells else "-"
    unknown = sum(c.pop_75plus is None for c in cells)
    table = Table(
        ["メッシュ数", "計算済み", "割合", "失敗", "75歳以上の人口が不明"],
        [[str(len(cells)), str(done), ratio, str(len(failed)), str(unknown)]],
    )
    if cells and done < len(cells):
        report.todo(
            f"メッシュの計算が {done} / {len(cells)}：make pipeline（compute-mesh）を続きから動かす"
        )
    if failed:
        report.todo(f"計算に失敗したメッシュ {len(failed)} 件を確かめる（build/mesh/failed.json）")
    notes = []
    if done:
        words = [f"{label} {colors[c]}（{colors[c] / done:.0%}）" for c, label in MESH_COLORS]
        notes.append(f"色の内訳：{'、'.join(words)}")
        extreme = extreme_color(colors, ctx.config.mesh.extreme_ratio)
        if extreme:
            notes.append(f"**結果が極端です**：ほとんどが{extreme}")
            report.todo(f"メッシュの結果がほとんど{extreme}：経路・行き先・時刻表を確かめる")
        else:
            notes.append("極端な偏り（ほとんどが同じ色）：なし")
    report.sections.append(Section(title, table, notes))
    return {c.municipality_code for c in cells}


MESH_COLORS = (("GREEN", "緑"), ("YELLOW", "黄"), ("RED", "赤"))


def extreme_color(colors: Counter[str], ratio: float) -> str | None:
    """1つの色が ratio 以上を占めるなら、その色の名前。"""
    total = colors.total()
    return next((label for c, label in MESH_COLORS if total and colors[c] / total >= ratio), None)


def skip_topic(item: str) -> str | None:
    """pipeline のスキップ項目が、どの節の作業と同じかの目印。"""
    if m := re.fullmatch(r"GTFS：.*（(?P<id>[^（）]+)）", item):
        return f"gtfs:{m['id']}"
    if item.startswith("返納支援"):
        return "support"
    if item.startswith("メッシュ（250m）"):
        return "mesh-population"
    return None


def skipped_todos(report: HealthReport, ctx: PipelineContext) -> None:
    """pipeline のレポートの「スキップした項目」も、人がやることに入れる。"""
    ran = False
    for name in STEP_NAMES:
        saved = load_report(ctx, name)
        if saved is None:
            continue
        ran = True
        for skip in saved.get("skipped", []):
            report.todo(f"{skip['item']}：{skip['how_to_fill']}", topic=skip_topic(skip["item"]))
    if not ran:
        report.todos.insert(0, f"pipeline を動かす（make pipeline REGION={ctx.region.id}）")


def real_parts_section(report: HealthReport, ctx: PipelineContext) -> None:
    """DATA_MODE=real で使う部品の一覧と、骨組みのままのコード。"""
    adapters = ctx.adapters()
    parts = real_parts(real_mode_adapters(ctx.settings, adapters))
    storage = build_storage(ctx.settings)
    data_words = {True: "あり", False: "なし", None: "—"}
    # 架空の地域の報告には、本物のデータの有無は書かない（本物の地域の報告で見る）
    table = Table(
        ["部品", "実装", "状態", "データ"],
        [
            [
                p.name,
                # pipeline は置き場を重ねて使うので、API が使う実装の名前を出す
                type(storage).__name__ if p.name == STORAGE_PART else p.adapter,
                "実装済み" if p.implemented else "**骨組み**",
                "対象外" if ctx.region.is_sample else data_words[p.has_data],
            ]
            for p in parts
        ],
    )
    notes = ["DATA_MODE=real のときに使う部品。「—」は件数では分からないもの（外の API・置き場）"]
    if ctx.region.is_sample:
        notes.append("データの有無は、本物の地域の健康診断で見る")
    report.sections.append(Section("本物のデータで使う部品（DATA_MODE=real）", table, notes))
    stubs = unimplemented_adapters()
    report.sections.append(
        Section(
            "未実装のコード",
            notes=["\n".join(f"- {name}（骨組みのまま）" for name in stubs) if stubs else "なし"],
        )
    )


def scope_label(ctx: PipelineContext) -> str:
    names = [m.name for m in ctx.whole_region.demo_municipalities]
    if ctx.scope == "demo" and names:
        margin = ctx.whole_region.demo_margin_km
        return f"デモ地域（{'・'.join(names)}。境界に {margin:g}km の余白）"
    return "地域全体"


def build_report(ctx: PipelineContext, *, routing: RoutingEngine | None = None) -> HealthReport:
    engine = routing or ctx.adapters().routing
    report = HealthReport(
        ctx.region.id, ctx.region.name, ctx.region.is_sample, engine.name, scope_label(ctx)
    )
    # pipeline のスキップ（埋め方が具体的）を先に入れ、同じ作業を節が繰り返さないようにする
    skipped_todos(report, ctx)
    used = gtfs_section(report, _feeds(ctx))
    base_week_section(report, used)
    after_midnight_section(report, used, demo_areas(ctx))
    validity_section(report, used, ctx.config.publication.until)
    fareless_section(report, ctx, used)
    mesh_codes = mesh_section(report, ctx)
    support_codes = support_section(report, ctx, used)
    places_section(report, ctx, (mesh_codes | support_codes) - {ctx.region.prefecture_wide_code})
    otp_section(report, ctx, engine)
    real_parts_section(report, ctx)
    # 表の順番：GTFS → 基準週 → 行き先 → 返納支援 → OTP → メッシュ → 部品
    report.sections.sort(
        key=lambda s: next(i for i, p in enumerate(SECTION_ORDER) if s.title.startswith(p))
    )
    if not ctx.region.sanity_points:
        report.todo(
            f"代表地点を config/regions/{ctx.region.id}.yaml の sanity_points に入れる"
            "（make sanity と OTP の確認に使う）"
        )
    return report


def report_path(region_id: str) -> str:
    return f"docs/data-report-{region_id}.md"


def report_file_name(region_id: str) -> str:
    return f"data-report-{region_id}.md"


def missing_sections(text: str) -> list[str]:
    """レポートに無い必須の節（見出しの先頭の言葉）。

    CI では中身でなく、節がそろっているかだけを見る。
    """
    headings = [line[3:] for line in text.splitlines() if line.startswith("## ")]
    return [
        name
        for name in (*SECTION_ORDER, TODO_SECTION)
        if not any(h.startswith(name) for h in headings)
    ]
