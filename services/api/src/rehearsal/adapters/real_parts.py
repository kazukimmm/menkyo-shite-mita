"""DATA_MODE=real のときに使う部品の一覧と、骨組みのまま（未実装）の部品を調べる。

どの読み込み口も ``implemented``（実装済みか）の印を持つ。/health と健康診断が使う。
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil

import rehearsal.adapters
from rehearsal.adapters.factory import Adapters, build_adapters
from rehearsal.domain import RealPart
from rehearsal.ports import Describable
from rehearsal.settings import Settings

STORAGE_PART = "データ置き場"


def adapter_classes() -> list[type]:
    """rehearsal.adapters にある、実装済みの印（implemented）を持つクラス全部。"""
    found: dict[str, type] = {}
    prefix = rehearsal.adapters.__name__ + "."
    for info in pkgutil.walk_packages(rehearsal.adapters.__path__, prefix):
        module = importlib.import_module(info.name)
        for name, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__.startswith(prefix) and isinstance(
                inspect.getattr_static(cls, "implemented", None), bool
            ):
                found[name] = cls
    return [found[name] for name in sorted(found)]


def unimplemented_adapters(classes: list[type] | None = None) -> list[str]:
    """骨組みのままの部品（クラス名）。設定で選んでいなくても出す。"""
    checked = adapter_classes() if classes is None else classes
    return [c.__name__ for c in checked if not c.__dict__.get("implemented", True)]


def real_mode_adapters(settings: Settings, current: Adapters) -> Adapters:
    """DATA_MODE=real にしたときに使う読み込み口。いま real ならそのまま返す。

    経路計算は、もう繋ぎ方の決まっている今のものを使う（OTP に繋ぎ直さない）。
    """
    if settings.data_mode == "real":
        return current
    region_id = None if current.region.is_sample else current.region.id
    real = settings.model_copy(
        update={"data_mode": "real", "region": region_id, "routing_engine": "fake"}
    )
    adapters = build_adapters(real, storage=current.storage)
    return Adapters(**{**adapters.__dict__, "routing": current.routing})


def _part(name: str, source: Describable) -> RealPart:
    adapter = type(source).__name__
    if not source.implemented:
        return RealPart(
            name=name, adapter=adapter, implemented=False, has_data=False, note="骨組みのまま"
        )
    try:
        status = source.describe()
    except Exception as e:  # データが無い・壊れている。/health は落とさない
        return RealPart(name=name, adapter=adapter, implemented=True, has_data=False, note=str(e))
    has_data = None if status.count is None else status.count > 0
    return RealPart(
        name=name, adapter=adapter, implemented=True, has_data=has_data, note=status.note
    )


def real_parts(adapters: Adapters) -> list[RealPart]:
    """adapters（real_mode_adapters の結果）の部品ごとの「実装済みか」と「データがあるか」。"""
    sources: list[tuple[str, Describable]] = adapters.sources()
    return [
        *(_part(name, source) for name, source in sources),
        RealPart(
            name=STORAGE_PART,
            adapter=type(adapters.storage).__name__,
            implemented=adapters.storage.implemented,
            has_data=None,
            note=None,
        ),
    ]
