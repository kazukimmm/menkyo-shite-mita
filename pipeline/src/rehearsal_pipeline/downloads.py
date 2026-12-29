"""検証ツールなどの取得（sha256 が合うことを確かめてから使う）。"""

from __future__ import annotations

import hashlib
import shutil
import urllib.request
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch_verified(url: str, dest: Path, sha256: str, *, label: str) -> Path:
    """dest が無ければ url から取り、sha256 が合うことを確かめる。合わなければ例外。"""
    if not dest.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        print(f"{label} を取得します：{url}")
        tmp = dest.with_suffix(dest.suffix + ".part")
        with urllib.request.urlopen(url, timeout=600) as res, tmp.open("wb") as f:
            shutil.copyfileobj(res, f)
        tmp.replace(dest)
    actual = sha256_file(dest)
    if actual != sha256:
        raise RuntimeError(
            f"{dest} の sha256 が想定と違います（{actual}）。ファイルを消して取り直してください"
        )
    return dest
