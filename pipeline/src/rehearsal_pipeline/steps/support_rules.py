"""load-support-rules：返納支援の一覧（CSV）を検証し、支援ルールの置き場に入れる。

列の形は data/manual/README.md の形か、書き起こし（support_rules_README.md）の形。
置き場には data/manual/README.md の形に直して書く。

検証：必須の列、値の種類（はい／いいえ・数・日付・決まった言葉）、市町村コードの形（5桁）、
出典（source_url）と時点（as_of）があるか、support_id の重複、架空（is_sample）の印。
入力ミスは行番号つきで全部集めてから出す（1つ目で止めない）。
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from rehearsal.adapters.common import parse_bool, parse_list
from rehearsal.adapters.support_rules import (
    DELIVERED_COLUMNS,
    SUPPORT_RULE_COLUMNS,
    is_delivered_format,
    normalize_row,
    row_to_rule,
)
from rehearsal_pipeline.stages import PipelineContext, Report

SUPPORT_RULES_KEY = "build/support_rules/support_rules.csv"
REQUIRED_VALUES = ("municipality_code", "support_id", "provider", "modes", "source_url", "as_of")
BOOL_COLUMNS = (
    "needs_review",
    "residence_required",
    "needs_driving_history_certificate",
    "is_sample",
)
NUMBER_COLUMNS = ("value_min", "value_max", "min_age")
CODE = re.compile(r"^\d{5}$")


class SupportRulesInvalidError(ValueError):
    def __init__(self, source: str, problems: list[str]) -> None:
        self.problems = problems
        lines = "\n".join(f"  - {p}" for p in problems)
        super().__init__(f"{source} に入力ミスが {len(problems)} 件あります：\n{lines}")


def _pydantic_problems(error: ValidationError) -> list[str]:
    out = []
    for e in error.errors():
        loc = ".".join(str(p) for p in e["loc"]) or "行"
        out.append(f"{loc}：{e['msg']}")
    return out


def validate_rows(text: str, *, expect_sample: bool) -> tuple[list[dict[str, str]], list[str]]:
    """CSV を検証する。戻り値は (正しい行, 入力ミスの一覧)。行番号はファイルの行番号（1 から）。"""
    problems: list[str] = []
    lines = text.splitlines()
    body = [(i, line) for i, line in enumerate(lines, start=1) if not line.lstrip().startswith("#")]
    if not body:
        return [], ["見出しの行（列名）がありません"]
    header_line, header = body[0]
    columns = next(csv.reader([header]))
    # 列の形は2つ：data/manual/README.md の形と、書き起こし（support_rules_README.md）の形
    expected = DELIVERED_COLUMNS if is_delivered_format(columns) else SUPPORT_RULE_COLUMNS
    missing = [c for c in expected if c not in columns]
    unknown = [c for c in columns if c not in expected]
    if missing:
        problems.append(f"{header_line} 行目：必須の列がありません：{', '.join(missing)}")
    if unknown:
        problems.append(f"{header_line} 行目：知らない列があります：{', '.join(unknown)}")
    if missing:
        return [], problems
    good: list[dict[str, str]] = []
    seen: dict[str, int] = {}
    reader = csv.DictReader(io.StringIO("\n".join(line for _, line in body)))
    for (number, _), raw in zip(body[1:], reader, strict=True):
        if not any((v or "").strip() for v in raw.values()):
            continue
        row = normalize_row(raw)
        row_problems: list[str] = []
        for column in REQUIRED_VALUES:
            if not (row.get(column) or "").strip():
                row_problems.append(f"{column} が空です")
        code = (row.get("municipality_code") or "").strip()
        for area in parse_list(row.get("applies_in_municipalities")):
            if not CODE.match(area):
                row_problems.append(
                    "applies_in_municipalities は5桁の市町村コードを | で区切ってください："
                    f"{area!r}"
                )
        if code and not CODE.match(code):
            row_problems.append(
                f"municipality_code は5桁の数字（例 39201）にしてください：{code!r}"
            )
        as_of = (row.get("as_of") or "").strip()
        if as_of:
            try:
                date.fromisoformat(as_of)
            except ValueError:
                row_problems.append(f"as_of は 2026-12-01 の形にしてください：{as_of!r}")
        source = (row.get("source_url") or "").strip()
        if source and not (source.startswith(("http://", "https://")) or source == "SAMPLE"):
            row_problems.append(
                f"source_url は http(s):// で始まる出典の URL にしてください：{source!r}"
            )
        for column in BOOL_COLUMNS:
            value = (row.get(column) or "").strip()
            if value:
                try:
                    parse_bool(value)
                except ValueError:
                    row_problems.append(f"{column} は true / false にしてください：{value!r}")
        for column in NUMBER_COLUMNS:
            value = (row.get(column) or "").strip()
            if value:
                try:
                    float(value)
                except ValueError:
                    row_problems.append(f"{column} は数にしてください：{value!r}")
        support_id = (row.get("support_id") or "").strip()
        if support_id in seen:
            row_problems.append(
                f"support_id {support_id!r} が {seen[support_id]} 行目と重複しています"
            )
        elif support_id:
            seen[support_id] = number
        if not row_problems:
            try:
                rule = row_to_rule(row)
            except ValidationError as e:
                row_problems += _pydantic_problems(e)
            except ValueError as e:
                row_problems.append(str(e))
            else:
                if rule.is_sample != expect_sample:
                    row_problems.append(
                        "is_sample=true（架空）の行は架空の地域だけで使えます"
                        if rule.is_sample
                        else "架空の地域では is_sample=true の印が要ります"
                    )
        problems += [f"{number} 行目：{p}" for p in row_problems]
        if not row_problems:
            good.append({c: (row.get(c) or "").strip() for c in SUPPORT_RULE_COLUMNS})
    return good, problems


def support_rules_path(ctx: PipelineContext) -> Path:
    """人が作る支援の一覧。架空の地域はサンプル。"""
    if ctx.region.is_sample:
        return ctx.repo_path("data", "fixtures", "support_rules_sample.csv")
    return ctx.repo_path("data", "manual", "support_rules.csv")


def load_support_rules(
    ctx: PipelineContext, report: Report, *, csv_path: Path | None = None
) -> None:
    region = ctx.region
    path = csv_path or support_rules_path(ctx)
    source = ctx.rel(path)
    report.read(source)
    if not path.is_file():
        report.skip(
            "返納支援ルール",
            f"{source} がありません",
            f"{source} を作り、data/manual/README.md の列で支援を入力する",
        )
        return
    rows, problems = validate_rows(
        path.read_text(encoding="utf-8-sig"), expect_sample=region.is_sample
    )
    report.count("rows_ok", len(rows))
    report.count("problems", len(problems))
    if problems:
        for p in problems:
            report.warnings.append(p)
        raise SupportRulesInvalidError(source, problems)
    if not rows:
        report.skip(
            "返納支援ルール",
            f"{source} が0件（列名だけ）",
            f"{source} に市町村・県の返納支援（出典 URL と時点つき）を入力する",
        )
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=SUPPORT_RULE_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(sorted(rows, key=lambda r: (r["municipality_code"], r["support_id"])))
    ctx.store.write_text(SUPPORT_RULES_KEY, buf.getvalue())
    report.wrote(SUPPORT_RULES_KEY)
    report.count("municipalities", len({r["municipality_code"] for r in rows}))
    report.count(
        "needs_review", sum(1 for r in rows if parse_bool(r["needs_review"], default=True))
    )
