"""GTFS の zip 化と、MobilityData の gtfs-validator による検証。

    uv run rehearsal-pipeline gtfs-zip data/fixtures/gtfs data/work/gtfs_sample.zip
    uv run rehearsal-pipeline validate-gtfs data/work/gtfs_sample.zip

検証ツール（Java の jar）は .cache/gtfs-validator/ に置く。無ければ GitHub のリリースから取り、
sha256 が合うことを確かめてから使う。Java 17 以上が必要。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path

from rehearsal_pipeline.downloads import fetch_verified

VALIDATOR_VERSION = "9.0.1"
VALIDATOR_JAR = f"gtfs-validator-{VALIDATOR_VERSION}-cli.jar"
VALIDATOR_URL = (
    "https://github.com/MobilityData/gtfs-validator/releases/download/"
    f"v{VALIDATOR_VERSION}/{VALIDATOR_JAR}"
)
VALIDATOR_SHA256 = "59616efa88ea0abe83feb00bc961f925e7ac6ea5629bf5e0ca8a1cc6cc4e2ccb"

# zip に入れるのは GTFS の表（.txt）だけ
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def zip_gtfs(src_dir: Path, out_path: Path) -> Path:
    """フォルダの GTFS（*.txt）を zip にする。中身が同じなら毎回同じ zip になる。"""
    files = sorted(src_dir.glob("*.txt"))
    if not files:
        raise FileNotFoundError(f"GTFS の表（*.txt）がありません：{src_dir}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            info = zipfile.ZipInfo(path.name, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, path.read_bytes())
    return out_path


def ensure_validator(cache_dir: Path) -> Path:
    return fetch_verified(
        VALIDATOR_URL,
        cache_dir / VALIDATOR_JAR,
        VALIDATOR_SHA256,
        label=f"gtfs-validator {VALIDATOR_VERSION}",
    )


@dataclass(frozen=True)
class ValidationSummary:
    errors: int
    warnings: int
    infos: int
    error_codes: dict[str, int]
    warning_codes: dict[str, int]
    report_dir: Path


def summarize_report(report_path: Path) -> ValidationSummary:
    report = json.loads(report_path.read_text(encoding="utf-8"))
    counts = {"ERROR": 0, "WARNING": 0, "INFO": 0}
    codes: dict[str, dict[str, int]] = {"ERROR": {}, "WARNING": {}}
    for notice in report.get("notices", []):
        severity = notice.get("severity", "")
        total = int(notice.get("totalNotices", 0))
        counts[severity] = counts.get(severity, 0) + total
        if severity in codes:
            codes[severity][notice.get("code", "?")] = total
    return ValidationSummary(
        errors=counts["ERROR"],
        warnings=counts["WARNING"],
        infos=counts["INFO"],
        error_codes=codes["ERROR"],
        warning_codes=codes["WARNING"],
        report_dir=report_path.parent,
    )


def validate_gtfs(
    feed: Path, out_dir: Path, cache_dir: Path, *, date: str | None = None
) -> ValidationSummary:
    jar = ensure_validator(cache_dir)
    java = shutil.which("java")
    if java is None:
        raise RuntimeError("java が見つかりません。Java 17 以上を入れてください")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    command = [java, "-jar", str(jar), "-i", str(feed), "-o", str(out_dir), "-c", "jp"]
    command += ["--skip_validator_update"]
    if date:
        command += ["-d", date]
    subprocess.run(command, check=True, capture_output=True)
    return summarize_report(out_dir / "report.json")
