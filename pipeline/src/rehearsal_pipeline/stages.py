"""pipeline の土台：データ置き場（raw / clean / build の3段）・実行の記録（レポート）・実行の文脈。

置き場は Storage の差し替え口を使う（./var/storage）。
地域ごとに <地域>/raw・<地域>/clean・<地域>/build に分ける。
レポートは <地域>/build/reports/<コマンド名>.json。時刻は入れない（何度動かしても同じ中身にする）。
住所や緯度経度はレポートにもログにも書かない（件数・メッシュ番号・ファイル名だけ）。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from rehearsal.adapters.factory import Adapters, build_adapters, build_pipeline_storage
from rehearsal.adapters.storage import LocalStorage
from rehearsal.data_files import region_key
from rehearsal.domain import RegionConfig, Scope
from rehearsal.ports import Storage
from rehearsal.regions import load_region
from rehearsal.settings import Settings
from rehearsal_pipeline.config import PipelineConfig, load_pipeline_config

logger = logging.getLogger("rehearsal_pipeline")

Stage = Literal["raw", "clean", "build"]
REPORTS_DIR = "build/reports"


class OverlayStorage:
    """計算の部品（API と同じ読み込み口）に渡す置き場。

    var/storage/<地域>/ の下は pipeline の置き場（テストでは一時フォルダ）、
    それ以外（data/・config/）はリポジトリから読む。
    """

    implemented = True

    def __init__(self, repo: Storage, store: RegionStorage) -> None:
        self._repo = repo
        self._store = store
        self._prefix = region_key(store.region_id, "")

    def _pipeline_key(self, key: str) -> str | None:
        return key.removeprefix(self._prefix) if key.startswith(self._prefix) else None

    def read_bytes(self, key: str) -> bytes:
        inner = self._pipeline_key(key)
        return self._repo.read_bytes(key) if inner is None else self._store.read_bytes(inner)

    def write_bytes(self, key: str, data: bytes) -> None:
        inner = self._pipeline_key(key)
        if inner is None:
            self._repo.write_bytes(key, data)
        else:
            self._store.write_bytes(inner, data)

    def exists(self, key: str) -> bool:
        inner = self._pipeline_key(key)
        return self._repo.exists(key) if inner is None else self._store.exists(inner)

    def list_keys(self, prefix: str) -> list[str]:
        inner = self._pipeline_key(prefix)
        if inner is None:
            return self._repo.list_keys(prefix)
        return [self._prefix + k for k in self._store.list_keys(inner)]

    def delete(self, key: str) -> None:
        inner = self._pipeline_key(key)
        if inner is None:
            self._repo.delete(key)
        else:
            self._store.delete(inner)


class RegionStorage:
    """地域の置き場（<地域>/ の下）。key は raw/... clean/... build/... の形。"""

    def __init__(self, storage: Storage, region_id: str) -> None:
        self._storage = storage
        self.region_id = region_id

    def _key(self, key: str) -> str:
        stage = key.split("/", 1)[0]
        if stage not in ("raw", "clean", "build"):
            raise ValueError(f"置き場の段は raw / clean / build のどれか：{key}")
        return f"{self.region_id}/{key}"

    def read_bytes(self, key: str) -> bytes:
        return self._storage.read_bytes(self._key(key))

    def write_bytes(self, key: str, data: bytes) -> None:
        self._storage.write_bytes(self._key(key), data)

    def write_text(self, key: str, text: str) -> None:
        self.write_bytes(key, text.encode("utf-8"))

    def exists(self, key: str) -> bool:
        return self._storage.exists(self._key(key))

    def delete(self, key: str) -> None:
        self._storage.delete(self._key(key))

    def list_keys(self, prefix: str) -> list[str]:
        start = len(self.region_id) + 1
        return [k[start:] for k in self._storage.list_keys(self._key(prefix))]


@dataclass(frozen=True)
class Skip:
    """未設定などで飛ばした項目。人間があとで埋める空欄。"""

    item: str
    reason: str
    how_to_fill: str


@dataclass
class Report:
    command: str
    region: str
    reads: list[str] = field(default_factory=list)
    writes: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    skipped: list[Skip] = field(default_factory=list)
    status: Literal["ok", "failed"] = "ok"
    error: str | None = None

    def read(self, name: str) -> None:
        if name not in self.reads:
            self.reads.append(name)

    def wrote(self, name: str) -> None:
        if name not in self.writes:
            self.writes.append(name)

    def count(self, name: str, value: int) -> None:
        self.counts[name] = value

    def warn(self, message: str) -> None:
        logger.warning("%s: %s", self.command, message)
        self.warnings.append(message)

    def skip(self, item: str, reason: str, how_to_fill: str) -> None:
        logger.warning("%s: スキップ：%s（%s）", self.command, item, reason)
        self.skipped.append(Skip(item, reason, how_to_fill))

    def to_dict(self) -> dict[str, Any]:
        return {
            "command": self.command,
            "region": self.region,
            "status": self.status,
            "error": self.error,
            "reads": self.reads,
            "writes": self.writes,
            "counts": self.counts,
            "warnings": self.warnings,
            "skipped": [s.__dict__ for s in self.skipped],
        }


@dataclass
class PipelineContext:
    """1回の実行で使うもの。外とつながる部分（取得・検証・グラフ作り）は差し替えられる。"""

    settings: Settings
    region: RegionConfig
    store: RegionStorage
    config: PipelineConfig
    repo_root: Path
    sleep: Callable[[float], None]
    # OTP のグラフの置き場（地域ごとのフォルダの親）。
    # 空なら infra/otp/graphs。テストでは一時フォルダ
    graphs_dir: Path | None = None
    # 扱う範囲。region は scope に絞ったもの（範囲とフィード）、full_region は地域全体
    scope: Scope = "all"
    full_region: RegionConfig | None = None

    @property
    def whole_region(self) -> RegionConfig:
        return self.full_region or self.region

    def adapters(self, settings: Settings | None = None) -> Adapters:
        """計算に使う読み込み口（API と同じもの）。成果物はこの実行の置き場から読む。"""
        storage = OverlayStorage(LocalStorage(self.repo_root), self.store)
        return build_adapters(settings or self.settings, self.region, storage=storage)

    def repo_path(self, *parts: str) -> Path:
        return self.repo_root.joinpath(*parts)

    def rel(self, path: Path) -> str:
        """レポートに書くリポジトリからの道筋（絶対パスは書かない）。"""
        try:
            return path.resolve().relative_to(self.repo_root.resolve()).as_posix()
        except ValueError:
            return path.name


def region_settings(settings: Settings, region: RegionConfig) -> Settings:
    """地域に合わせた設定。架空の地域は偽物とサンプル、それ以外は本物のデータ（DATA_MODE=real）。"""
    return settings.model_copy(
        update={"region": region.id, "data_mode": "fixture" if region.is_sample else "real"}
    )


def make_context(
    settings: Settings,
    region_id: str,
    *,
    storage: Storage | None = None,
    sleep: Callable[[float], None] | None = None,
    graphs_dir: Path | None = None,
    scope: Scope = "demo",
) -> PipelineContext:
    """scope="demo"（既定）はデモ地域と余白だけ、"all" は地域全体を扱う。"""
    import time

    full = load_region(settings.regions_dir, region_id)
    region = full.scoped(scope)
    return PipelineContext(
        settings=region_settings(settings, region),
        region=region,
        scope=scope,
        full_region=full,
        store=RegionStorage(storage or build_pipeline_storage(settings), region.id),
        config=load_pipeline_config(settings.config_dir),
        repo_root=settings.repo_root,
        sleep=sleep or time.sleep,
        graphs_dir=graphs_dir,
    )


def save_report(ctx: PipelineContext, report: Report) -> str:
    key = f"{REPORTS_DIR}/{report.command}.json"
    text = json.dumps(report.to_dict(), ensure_ascii=False, indent=1) + "\n"
    ctx.store.write_text(key, text)
    return key


def load_report(ctx: PipelineContext, command: str) -> dict[str, Any] | None:
    key = f"{REPORTS_DIR}/{command}.json"
    if not ctx.store.exists(key):
        return None
    data: dict[str, Any] = json.loads(ctx.store.read_bytes(key))
    return data


StepFn = Callable[[PipelineContext, Report], None]


def run_step(ctx: PipelineContext, command: str, step: StepFn) -> Report:
    """コマンドを1つ動かし、成功しても失敗してもレポートを書く。失敗は例外を投げ直す。"""
    report = Report(command=command, region=ctx.region.id)
    try:
        step(ctx, report)
    except Exception as e:
        report.status = "failed"
        report.error = f"{type(e).__name__}: {e}"
        save_report(ctx, report)
        raise
    save_report(ctx, report)
    return report
