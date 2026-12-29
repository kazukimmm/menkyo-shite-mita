"""計算結果の置き場（同じ入力の結果を、しばらく使い回す）。

どれを使うかは設定（RESULT_CACHE）で決める。
キーは、家の場所を丸めた升目の番号・条件・データの版から作るハッシュ。住所や緯度経度は使わない。
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
import threading
import time
import zlib
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from rehearsal.adapters.factory import Adapters
from rehearsal.api.schemas import RehearsalResponse
from rehearsal.calc_version import calc_version
from rehearsal.core.mesh import home_mesh_code
from rehearsal.domain.rehearsal import RehearsalRequest
from rehearsal.settings import Settings

logger = logging.getLogger("rehearsal.api")

# 仮: 置いておく件数の上限（メモリを使いすぎないため。docs/open-questions.md #30）
DEFAULT_MAX_ENTRIES = 256


class ResultCache(Protocol):
    @property
    def name(self) -> str: ...

    def get(self, key: str) -> RehearsalResponse | None: ...

    def put(self, key: str, value: RehearsalResponse) -> None: ...


def cache_key(request: RehearsalRequest, *, scope: str = "") -> str:
    """家の升目の番号と条件（と、地域・データの版などの範囲）から作るキー。"""
    conditions = request.model_dump(mode="json", exclude={"home"})
    # 選んだ順番だけが違う入力は、同じ条件とみなす
    conditions["family_pickup_days"] = sorted(set(conditions["family_pickup_days"]))
    for errand in conditions["errands"]:
        if errand["weekdays"]:
            errand["weekdays"] = sorted(set(errand["weekdays"]))
    material = {
        "scope": scope,
        "home_mesh": home_mesh_code(request.home.lat, request.home.lon),
        "conditions": conditions,
    }
    payload = json.dumps(material, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(payload).hexdigest()


def base_scope(adapters: Adapters, settings: Settings) -> str:
    """計算の中身を決めるもの：地域・使う部品・計算の版（データの版を除く）。"""
    parts = ",".join(f"{n}={c.active}" for n, c in sorted(adapters.components(settings).items()))
    return f"{adapters.region.id}|{parts}|{calc_version(settings.repo_root)}"


def full_scope(base: str, release_id: str | None) -> str:
    return f"{base}|{release_id or '-'}"


class NoResultCache:
    """置かない（毎回計算する）。"""

    name = "none"

    def get(self, key: str) -> RehearsalResponse | None:
        return None

    def put(self, key: str, value: RehearsalResponse) -> None:
        return None


class MemoryResultCache:
    """API のメモリに置く。ttl_seconds を過ぎたものと、古いものから捨てる。"""

    name = "memory"

    def __init__(
        self,
        ttl_seconds: float,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._max = max_entries
        self._clock = clock
        self._items: OrderedDict[str, tuple[float, RehearsalResponse]] = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._items)

    def get(self, key: str) -> RehearsalResponse | None:
        now = self._clock()
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            expires, value = item
            if expires <= now:
                del self._items[key]
                return None
            self._items.move_to_end(key)
            return value

    def put(self, key: str, value: RehearsalResponse) -> None:
        now = self._clock()
        with self._lock:
            self._items[key] = (now + self._ttl, value)
            self._items.move_to_end(key)
            for k in [k for k, (expires, _) in self._items.items() if expires <= now]:
                del self._items[k]
            while len(self._items) > self._max:
                self._items.popitem(last=False)


class DiskResultCache:
    """ディスクに置く。合計が max_bytes を超えたら、長く使っていないものから消す。

    ファイル名はキー（ハッシュ）。読めないファイルは消して、無かったことにする。
    書けないとき（ディスクがいっぱいなど）も、計算の結果は返せるように警告だけを出す。
    """

    name = "disk"
    SUFFIX = ".json.gz"

    def __init__(self, folder: Path, max_bytes: int) -> None:
        self._folder = folder
        self._max = max_bytes
        self._lock = threading.Lock()
        # 古い順（キー → 大きさ）
        self._sizes: OrderedDict[str, int] = OrderedDict()
        folder.mkdir(parents=True, exist_ok=True)
        for half_written in folder.glob("*.tmp"):
            half_written.unlink(missing_ok=True)
        stats = [(p, p.stat()) for p in folder.glob(f"*{self.SUFFIX}")]
        for path, stat in sorted(stats, key=lambda x: x[1].st_mtime):
            self._sizes[path.name.removesuffix(self.SUFFIX)] = stat.st_size
        self._total = sum(self._sizes.values())
        with self._lock:
            self._trim()

    def __len__(self) -> int:
        return len(self._sizes)

    @property
    def total_bytes(self) -> int:
        return self._total

    def _path(self, key: str) -> Path:
        return self._folder / f"{key}{self.SUFFIX}"

    def _drop(self, key: str) -> None:
        self._total -= self._sizes.pop(key, 0)
        self._path(key).unlink(missing_ok=True)

    def _trim(self) -> None:
        while self._total > self._max and self._sizes:
            self._drop(next(iter(self._sizes)))

    def get(self, key: str) -> RehearsalResponse | None:
        with self._lock:
            if key not in self._sizes:
                return None
            path = self._path(key)
            try:
                data = path.read_bytes()
                os.utime(path)  # 使った順を、再起動しても覚えておく
            except OSError:
                self._drop(key)
                return None
            self._sizes.move_to_end(key)
        try:
            return RehearsalResponse.model_validate_json(gzip.decompress(data))
        except (OSError, EOFError, zlib.error, ValueError):
            logger.warning("result cache: broken file removed")
            with self._lock:
                self._drop(key)
            return None

    def put(self, key: str, value: RehearsalResponse) -> None:
        data = gzip.compress(value.model_dump_json().encode(), compresslevel=5)
        path = self._path(key)
        with self._lock:
            half_written = path.with_suffix(".tmp")
            try:
                half_written.write_bytes(data)
                os.replace(half_written, path)
            except OSError as e:
                logger.warning("result cache: cannot write (%s)", type(e).__name__)
                return
            self._total += len(data) - self._sizes.pop(key, 0)
            self._sizes[key] = len(data)
            self._trim()


def build_result_cache(settings: Settings, release_id: str | None = None) -> ResultCache:
    """disk は、データの版が分かるときだけ使う（分からないと、古い結果を出しかねない）。"""
    if settings.result_cache == "disk":
        if release_id is not None:
            folder = settings.repo_root / settings.result_cache_dir
            try:
                return DiskResultCache(folder, settings.result_cache_max_mb * 1024 * 1024)
            except OSError as e:
                logger.warning(
                    "RESULT_CACHE=disk ですが置き場に書けません（%s）。メモリに置きます",
                    type(e).__name__,
                )
        else:
            logger.warning("RESULT_CACHE=disk ですがデータの版が分からないため、メモリに置きます")
    if settings.result_cache != "none" and settings.result_cache_ttl_seconds > 0:
        return MemoryResultCache(settings.result_cache_ttl_seconds)
    return NoResultCache()
