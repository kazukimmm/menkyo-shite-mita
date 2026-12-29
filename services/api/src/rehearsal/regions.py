"""地域設定（config/regions/<地域>.yaml）の読み込み。

地域固有の値はここで読んだ ``RegionConfig`` から使う。コードに直接書かない。
"""

from __future__ import annotations

from pathlib import Path

import yaml

from rehearsal.domain.region import RegionConfig

__all__ = [
    "RegionConfig",
    "list_region_ids",
    "load_region",
    "load_region_for_settings",
    "resolve_region_id",
]


def resolve_region_id(region: str | None, data_mode: str, config_dir: Path) -> str:
    """REGION が空欄なら config/defaults.yaml の既定（DATA_MODE ごと）を使う。"""
    if region:
        return region
    with (config_dir / "defaults.yaml").open(encoding="utf-8") as f:
        defaults = yaml.safe_load(f)
    return str(defaults["default_region"][data_mode])


def load_region_for_settings(region: str | None, data_mode: str, config_dir: Path) -> RegionConfig:
    """設定から地域を決めて読む。DATA_MODE=real で架空の地域を選んだらエラーにする。"""
    region_id = resolve_region_id(region, data_mode, config_dir)
    loaded = load_region(config_dir / "regions", region_id)
    if data_mode == "real" and loaded.is_sample:
        raise ValueError(
            f"DATA_MODE=real では架空の地域（REGION={region_id}）を使えません。"
            "REGION を本物の地域にしてください"
        )
    return loaded


def list_region_ids(regions_dir: Path) -> list[str]:
    return sorted(p.stem for p in regions_dir.glob("*.yaml"))


def load_region(regions_dir: Path, region_id: str) -> RegionConfig:
    """地域設定を読む。無い地域を指定したら、使える地域の一覧つきでエラーにする。"""
    path = regions_dir / f"{region_id}.yaml"
    if not path.is_file():
        available = ", ".join(list_region_ids(regions_dir)) or "（なし）"
        raise FileNotFoundError(
            f"地域設定が見つかりません：REGION={region_id}（使える地域：{available}）"
        )
    with path.open(encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    region = RegionConfig.model_validate(raw)
    if region.id != region_id:
        raise ValueError(f"{path.name} の id が {region.id} です。ファイル名と合わせてください")
    return region
