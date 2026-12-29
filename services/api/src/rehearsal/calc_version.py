"""計算の版：計算に関わるコードと設定が同じなら同じになる短い印。

残しておいた結果や、前もって計算した結果を、計算の中身が変わったあとに使わないために使う。
改行の違い（Windows と Linux）では変わらない。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
# 計算の結果か、応答の形に関わるもの
CODE = (
    "core/**/*.py",
    "domain/**/*.py",
    "adapters/**/*.py",
    "api/convert.py",
    "api/schemas.py",
    "data_files.py",
    "planning.py",
    "service.py",
)
# data/manual の中で GitHub に入れないもの（鉄道の時刻表・運賃）は、サーバーに無いので数えない
# （その中身はデータの版に入り、版ごとのハッシュで比べている）
CONFIG = (
    "config/rehearsal.yaml",
    "config/holidays.yaml",
    "config/regions/*.yaml",
    "data/manual/support_rules*",
    "data/manual/places_override.csv",
)
# 架空町の見本（データの版ではなく、アプリのイメージに入っている）
SAMPLES = ("data/fixtures/*_sample.*",)


def _files(root: Path, patterns: tuple[str, ...]) -> list[tuple[str, Path]]:
    found = {p.relative_to(root).as_posix(): p for g in patterns for p in root.glob(g)}
    return sorted((name, p) for name, p in found.items() if p.is_file())


def calc_version(repo_root: Path, package: Path = PACKAGE) -> str:
    digest = hashlib.sha256()
    for name, path in [*_files(package, CODE), *_files(repo_root, CONFIG + SAMPLES)]:
        digest.update(f"{name}\n".encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]
