"""計算の中心（rehearsal.core）が外部に触れないことを確かめる。

ネットワーク・ファイル・時刻の取得・乱数・環境変数の読み取りにつながる import と呼び出しを禁止する。
"""

from __future__ import annotations

import ast
from pathlib import Path

import rehearsal.core

CORE_DIR = Path(rehearsal.core.__file__).parent

FORBIDDEN_MODULES = {
    "os",
    "sys",
    "io",
    "pathlib",
    "shutil",
    "glob",
    "tempfile",
    "socket",
    "ssl",
    "http",
    "urllib",
    "requests",
    "httpx",
    "aiohttp",
    "boto3",
    "botocore",
    "subprocess",
    "time",
    "random",
    "secrets",
    "logging",
    "sqlite3",
    "fastapi",
    # 並列の問い合わせは包む側（rehearsal.planning）で行う
    "threading",
    "concurrent",
    "asyncio",
    "multiprocessing",
    "rehearsal.settings",
    "rehearsal.adapters",
    "rehearsal.regions",
    "rehearsal.planning",
    "rehearsal.service",
    "rehearsal.rehearsal_config",
}
FORBIDDEN_CALLS = {
    "open",
    "input",
    "print",
    "now",
    "today",
    "utcnow",
    "time_ns",
    "read_text",
    "read_bytes",
    "write_text",
    "write_bytes",
    "getenv",
}


def _violations(source: str) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            names = []
        for name in names:
            if any(name == m or name.startswith(m + ".") for m in FORBIDDEN_MODULES):
                found.append(f"import {name}")
        if isinstance(node, ast.Call):
            func = node.func
            called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if called in FORBIDDEN_CALLS:
                found.append(f"{called}()")
    return found


def test_checker_detects_violations() -> None:
    bad = "import os\nfrom datetime import datetime\nx = datetime.now()\nopen('a')\n"
    assert _violations(bad) == ["import os", "now()", "open()"]
    more = "import requests\nimport boto3\nfrom concurrent.futures import x\np.read_text()\n"
    assert _violations(more) == [
        "import requests",
        "import boto3",
        "import concurrent.futures",
        "read_text()",
    ]


def test_core_is_pure() -> None:
    problems = {
        str(path.relative_to(CORE_DIR)): v
        for path in CORE_DIR.rglob("*.py")
        if (v := _violations(path.read_text(encoding="utf-8")))
    }
    assert problems == {}
