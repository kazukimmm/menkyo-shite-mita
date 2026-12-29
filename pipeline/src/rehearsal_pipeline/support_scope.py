"""返納支援の「使える地域」と「対象の事業者」の候補を作り、確かめる支援を絞り込む。

どれも候補を見せるだけで、data/manual/support_rules.csv は書き換えない（人が確かめてから入れる）。

- 使える地域：一覧に書かれた地域（area_label）の市町村名を市町村コードに直す
- 対象の事業者：実施主体と路線・サービス名を、取り込んだ GTFS の agency.txt と照合する
- 要確認の絞り込み：needs_review=true のうち、デモ地域の結果に影響するものだけを選ぶ
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from rehearsal.adapters.common import DataNotReadyError
from rehearsal.adapters.support_rules import row_to_rule
from rehearsal.data_files import CLEAN_GTFS, MUNICIPALITIES_KEY
from rehearsal.domain import SupportRule, TransportMode
from rehearsal.domain.support import TRANSIT_SUPPORT_MODES
from rehearsal_pipeline.stages import PipelineContext
from rehearsal_pipeline.steps.support_rules import support_rules_path

UNCERTAIN = "要確認"
AND_OTHERS = "ほか"
COMPANY = re.compile(r"株式会社|有限会社|公益財団法人|[（(][株有][)）]|\s")
# GTFS の route_type → 支援の乗り物
ROUTE_MODES: dict[str, TransportMode] = {
    "0": TransportMode.TRAM,
    "1": TransportMode.TRAIN,
    "2": TransportMode.TRAIN,
    "3": TransportMode.BUS,
    "4": TransportMode.FERRY,
}
ROUTE_BUS = "路線バス"


@dataclass(frozen=True)
class AreaMatch:
    codes: tuple[str, ...]  # 名前が見つかった市町村（並びは一覧に書かれた順）
    reason: str  # 決まらない理由。決まったら空

    @property
    def decided(self) -> bool:
        return not self.reason


def match_area(label: str, names: Mapping[str, str]) -> AreaMatch:
    """一覧に書かれた地域を市町村コードに直す。names は 市町村名 → コード。

    「要確認」「ほか」が付くもの、市町村名が無いもの（警察署の管内・駅の区間）は決めない。
    """
    # 長い名前から探す（「中土佐町」の中の「土佐町」を拾わない）
    pattern = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    found = re.findall(pattern, label) if pattern else []
    codes = tuple(dict.fromkeys(names[n] for n in found))
    if not codes:
        return AreaMatch((), "市町村名が書かれていない")
    if UNCERTAIN in label:
        return AreaMatch(codes, "一覧の地域が要確認")
    if AND_OTHERS in label:
        return AreaMatch(codes, "「ほか」の範囲が分からない")
    return AreaMatch(codes, "")


@dataclass(frozen=True)
class Agency:
    agency_id: str
    name: str
    modes: frozenset[TransportMode]
    municipalities: frozenset[str]  # 停留所のある市町村


@dataclass(frozen=True)
class AgencyCandidate:
    agency: Agency
    reason: str


def _core_name(name: str) -> str:
    return COMPANY.sub("", name)


def match_agencies(rule: SupportRule, agencies: Sequence[Agency]) -> list[AgencyCandidate]:
    """実施主体・路線名と agency_name を照合する（乗り物が合うものだけ）。"""
    modes = TRANSIT_SUPPORT_MODES & set(rule.modes)
    providers = [_core_name(p) for p in re.split(r"[／・]", rule.provider) if _core_name(p)]
    services = _core_name("".join(rule.service_names))
    out = []
    for agency in agencies:
        name = _core_name(agency.name)
        if not name or not modes & agency.modes:
            continue
        if any(name in p for p in providers):
            out.append(AgencyCandidate(agency, "実施主体の名前が同じ"))
        elif name in services:
            out.append(AgencyCandidate(agency, "路線・サービス名に事業者名がある"))
        elif ROUTE_BUS in services and rule.municipality_code in agency.municipalities:
            out.append(AgencyCandidate(agency, "「路線バス」が対象で、その市町村に停留所がある"))
    return out


def _rows(z: zipfile.ZipFile, name: str) -> list[dict[str, str]]:
    if name not in z.namelist():
        return []
    return list(csv.DictReader(io.StringIO(z.read(name).decode("utf-8-sig"))))


def read_agencies(
    data: bytes, resolve: Callable[[float, float], str | None] | None = None
) -> list[Agency]:
    """GTFS の zip から事業者を読む。resolve(lat, lon) は市町村コードを返す関数。"""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        rows = _rows(z, "agency.txt")
        routes = _rows(z, "routes.txt")
        stops = _rows(z, "stops.txt")
    codes: set[str] = set()
    if resolve is not None:
        for s in stops:
            code = resolve(float(s["stop_lat"]), float(s["stop_lon"]))
            if code:
                codes.add(code)
    out = []
    for a in rows:
        agency_id = a.get("agency_id", "").strip()
        used = {
            ROUTE_MODES[r["route_type"]]
            for r in routes
            if r.get("route_type") in ROUTE_MODES
            and (r.get("agency_id", "").strip() == agency_id or len(rows) == 1)
        }
        if used:
            out.append(Agency(agency_id, a["agency_name"], frozenset(used), frozenset(codes)))
    return out


@dataclass(frozen=True)
class ReviewItem:
    rule: SupportRule
    effect: str  # デモ地域の結果にどう影響するか


def review_items(
    rules: Sequence[SupportRule],
    *,
    demo_codes: Collection[str],
    prefecture_wide_code: str,
    names: Mapping[str, str],
    demo_agency_ids: Collection[str],
) -> list[ReviewItem]:
    """要確認の支援のうち、デモ地域に住む人の結果に影響するものだけ。"""
    demo = set(demo_codes)
    out = []
    for rule in rules:
        if not rule.needs_review:
            continue
        if rule.municipality_code in demo:
            out.append(ReviewItem(rule, "デモ地域に住む人の支援"))
            continue
        if rule.municipality_code != prefecture_wide_code:
            continue
        area = match_area(rule.area_label, names)
        codes = set(rule.applies_in_municipalities) | set(area.codes)
        transit = bool(TRANSIT_SUPPORT_MODES & set(rule.modes))
        if codes & demo:
            out.append(ReviewItem(rule, "デモ地域で使える"))
        elif set(rule.agency_ids) & set(demo_agency_ids):
            out.append(ReviewItem(rule, "デモ地域を走る事業者が対象"))
        elif transit and not rule.agency_ids and UNCERTAIN in rule.provider:
            out.append(
                ReviewItem(rule, "事業者が決まると、デモ地域を走るバス・電車に効くかもしれない")
            )
        elif not codes or (not area.decided and AND_OTHERS in rule.area_label):
            out.append(ReviewItem(rule, "使える範囲が決まると、デモ地域が入るかもしれない"))
    return out


# --- 地域のデータを読んで、一覧（Markdown）にする ---


def load_rules(ctx: PipelineContext) -> list[SupportRule]:
    text = support_rules_path(ctx).read_text(encoding="utf-8-sig")
    lines = [line for line in text.splitlines() if not line.startswith("#")]
    return [row_to_rule(row) for row in csv.DictReader(io.StringIO("\n".join(lines)))]


def municipality_names(ctx: PipelineContext) -> dict[str, str]:
    """市町村名 → コード。行政区域が未取り込みなら例外。"""
    if not ctx.store.exists(MUNICIPALITIES_KEY):
        raise DataNotReadyError(
            "行政区域がありません。先に fetch-municipalities を動かしてください"
        )
    features = json.loads(ctx.store.read_bytes(MUNICIPALITIES_KEY))["features"]
    return {f["properties"]["name"]: f["properties"]["code"] for f in features}


def load_agencies(ctx: PipelineContext) -> list[Agency]:
    resolve = ctx.adapters().municipalities.resolve
    out = []
    for key in sorted(ctx.store.list_keys(CLEAN_GTFS)):
        if key.endswith(".zip"):
            out += read_agencies(ctx.store.read_bytes(key), resolve)
    return out


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    def line(cells: Sequence[str]) -> str:
        return "| " + " | ".join(c.replace("|", "／").replace("\n", " ") for c in cells) + " |"

    return "\n".join([line(header), "|" + "---|" * len(header), *(line(r) for r in rows)])


def render_scope(ctx: PipelineContext) -> str:
    """使える地域と対象の事業者の候補。いまの値と並べて見せる（書き込まない）。"""
    names = municipality_names(ctx)
    agencies = load_agencies(ctx)
    area_rows, agency_rows = [], []
    for rule in load_rules(ctx):
        area = match_area(rule.area_label, names)
        area_rows.append(
            [
                rule.support_id,
                rule.area_label,
                "、".join(area.codes) if area.decided else f"空のまま（{area.reason}）",
                "、".join(rule.applies_in_municipalities) or "（空）",
            ]
        )
        if not TRANSIT_SUPPORT_MODES & set(rule.modes):
            continue
        found = match_agencies(rule, agencies)
        agency_rows.append(
            [
                rule.support_id,
                rule.provider,
                "、".join(f"{c.agency.agency_id}（{c.agency.name}：{c.reason}）" for c in found)
                or "見つからない",
                "、".join(rule.agency_ids) or "（空）",
            ]
        )
    return "\n\n".join(
        [
            f"# 返納支援の使える範囲の候補（{ctx.region.id}）",
            "候補を見せるだけで、支援の一覧は書き換えない。人が確かめてから入れる。",
            "## 使える地域（applies_in_municipalities）",
            _table(["支援", "一覧の地域", "候補", "いまの値"], area_rows),
            "## 対象の事業者（gtfs_agency_ids）",
            _table(["支援", "実施主体", "候補", "いまの値"], agency_rows),
        ]
    )


def render_review(ctx: PipelineContext) -> str:
    """要確認の支援のうち、デモ地域の結果に影響するものだけ。確かめることと原本の URL を付ける。"""
    names = municipality_names(ctx)
    rules = load_rules(ctx)
    demo = [m.code for m in ctx.region.demo_municipalities]
    items = review_items(
        rules,
        demo_codes=demo,
        prefecture_wide_code=ctx.region.prefecture_wide_code,
        names=names,
        demo_agency_ids={a.agency_id for a in load_agencies(ctx)},
    )
    by_code = {code: name for name, code in names.items()}
    total = sum(r.needs_review for r in rules)
    head = (
        f"# 確かめる支援（{ctx.region.id}：{'・'.join(by_code.get(c, c) for c in demo)}）\n\n"
        f"要確認 {total} 件のうち、デモ地域の結果に影響するもの：{len(items)} 件"
    )
    if not items:
        return head
    rows = [
        [
            i.rule.support_id,
            f"{i.rule.provider}（{i.rule.area_label}）",
            i.rule.review_note or "（書かれていない）",
            i.effect,
            i.rule.source_url,
        ]
        for i in items
    ]
    return "\n\n".join(
        [
            head,
            _table(["支援", "実施主体（地域）", "確かめること", "結果への影響", "原本"], rows),
            "確かめたら data/manual/support_rules.csv を直し、needs_review を false にする。",
        ]
    )
