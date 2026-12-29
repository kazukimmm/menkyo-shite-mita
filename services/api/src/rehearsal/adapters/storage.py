"""データ置き場（Storage）の実装。

公開先は1台のサーバーなので、本番も手元のフォルダ（サーバーのディスク）を使う。
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath


class LocalStorage:
    """手元のフォルダ（既定はリポジトリのルート）を置き場にする。"""

    implemented = True

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def _path(self, key: str) -> Path:
        posix = PurePosixPath(key)
        if posix.is_absolute() or ".." in posix.parts:
            raise ValueError(f"置き場の外は指定できません：{key}")
        return self._root.joinpath(*posix.parts)

    def read_bytes(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise FileNotFoundError(f"置き場にファイルがありません：{key}")
        return path.read_bytes()

    def write_bytes(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def list_keys(self, prefix: str) -> list[str]:
        base = self._path(prefix)
        if base.is_file():
            return [prefix]
        if not base.is_dir():
            return []
        return sorted(p.relative_to(self._root).as_posix() for p in base.rglob("*") if p.is_file())
