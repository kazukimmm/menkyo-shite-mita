"""docs の表が壊れていないか（Markdown の表として最後の行まで表示されるか）を確かめる。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

OPEN_QUESTIONS = Path(__file__).resolve().parents[2] / "docs" / "open-questions.md"
STATES = {"未決", "仮決め", "決定"}
SEPARATOR = re.compile(r"^\|(\s*:?-+:?\s*\|)+$")


def split_cells(line: str) -> list[str]:
    # 「\|」は表の区切りではない
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]


def tables(text: str) -> list[list[str]]:
    """続いている「|」で始まる行のかたまり（1つの表）。"""
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in text.splitlines():
        if line.startswith("|"):
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def check_table(block: list[str]) -> list[str]:
    """表の問題（見出しと区切りの行が無い、列の数が違う、状態の値が違う）。"""
    if len(block) < 2 or not SEPARATOR.match(block[1]):
        return [f"見出しと区切りの行がない表：{block[0][:40]}"]
    header = split_cells(block[0])
    problems = []
    if len(split_cells(block[1])) != len(header):
        problems.append("区切りの行の列の数が見出しと違う")
    # 未決事項の表には状態が要る（測った結果の表には要らない）
    if "事項" in header and "状態" not in header:
        problems.append(f"「状態」の列がない：{header}")
    state = header.index("状態") if "状態" in header else None
    for line in block[2:]:
        cells = split_cells(line)
        if len(cells) != len(header):
            problems.append(f"列の数が {len(cells)}（見出しは {len(header)}）：{line[:40]}")
        elif state is not None and cells[state] not in STATES:
            problems.append(f"状態が {cells[state]!r}：{line[:40]}")
    return problems


def test_open_questions_tables_are_whole() -> None:
    text = OPEN_QUESTIONS.read_text(encoding="utf-8")
    blocks = tables(text)
    assert blocks, "表がない"
    problems = [p for block in blocks for p in check_table(block)]
    assert problems == []


def test_open_questions_numbers_are_in_order_in_one_table() -> None:
    text = OPEN_QUESTIONS.read_text(encoding="utf-8")
    numbered = [b for b in tables(text) if any(re.match(r"^\| \d+ \|", line) for line in b)]
    assert len(numbered) == 1, "番号つきの行が2つ以上の表に分かれている（途中に空行がある）"
    numbers = [int(split_cells(line)[0]) for line in numbered[0][2:]]
    assert numbers == sorted(numbers) and len(numbers) == len(set(numbers))
    assert numbers == list(range(1, len(numbers) + 1))


@pytest.mark.parametrize(
    "broken",
    [
        "| # | 状態 | 事項 |\n|---|---|---|\n| 1 | 未決 | a |\n\n| 2 | 未決 | b |\n",
        "| # | 状態 | 事項 |\n|---|---|---|\n| 1 | 未決 |\n",
        "| # | 状態 | 事項 |\n|---|---|---|\n| 1 | たぶん | a |\n",
        "| # | 事項 |\n|---|---|\n| 1 | a |\n",
    ],
)
def test_checker_finds_broken_tables(broken: str) -> None:
    assert any(check_table(block) for block in tables(broken))
