"""データの版をまとめる・展開する・切り替える・前の版に戻す。

サーバーには uv も pipeline も入れないので、Python 3.12 の標準ライブラリだけで動くようにしてある。

    # 手元（pipeline と OTP のグラフ作りが済んだあと）
    python scripts/data_release.py pack --region <地域>
    # サーバー（docs/deploy.md）
    python3 scripts/data_release.py install rehearsal-data-….tar.gz --restart
    python3 scripts/data_release.py list
    python3 scripts/data_release.py rollback --restart

展開先は releases/<日付>/、使う版は releases/current（リンク）。
切り替えたら、コンテナを作り直して反映する（--restart）。

版の中身（compose.prod.yml が読む形）：
    manifest.json   一覧とチェックサム・作った日時・コードの版・期限切れで外した時刻表
    storage/<地域>/ API が読む行き先・行政区域・メッシュ・時刻表
    otp/            OTP のグラフと設定
    demo/           見本の住所の、前もって計算した結果（どの版かを release_id に書く）
    public/         画面に配ってよいファイル（メッシュ地図）
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CURRENT = "current"
MANIFEST = "manifest.json"
FORMAT_VERSION = 1
NAME = re.compile(r"\d{4}-\d{2}-\d{2}-\d{4}")
SAMPLE_REGION = "sample"
# 画面のメッシュ地図（VITE_MESH_GEOJSON_URL=/data/mesh/all.geojson）
PUBLIC_MESH = "public/mesh/all.geojson"
# API が読む置き場のファイル（rehearsal/data_files.py。元の大きな道路・標高は入れない）
STORAGE_FILES = (
    "clean/places/places.csv",
    "clean/municipalities/municipalities.geojson",
    "clean/mesh/meshes.csv",
    "clean/gtfs_feeds.json",
)
# あれば入れるもの（鉄道の運賃表は、鉄道の時刻表を手で作った地域だけ）
STORAGE_OPTIONAL_FILES = ("clean/rail_fares.csv",)
STORAGE_GTFS = "clean/gtfs"
# 時刻表の一覧（使うもの・期限切れで外したもの。rehearsal-pipeline validate-gtfs が書く）
STORAGE_FEEDS = "clean/gtfs_feeds.json"
STORAGE_MESH = "build/mesh/all.geojson"
# 見本の住所の結果（rehearsal-pipeline precompute-demos が作る）
STORAGE_DEMOS = "build/precomputed"
DEMO = "demo"
COMPOSE_UP = (
    "docker",
    "compose",
    "-f",
    "compose.prod.yml",
    "up",
    "-d",
    "--no-build",
    "--force-recreate",
    "--wait",
)


class ReleaseError(Exception):
    """人が直せる失敗（足りないファイル・チェックサムの違いなど）。"""


def sha256_of(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


# --- まとめる ---


def collect(root: Path, region: str) -> dict[str, Path]:
    """版に入れるファイル（版の中の道筋 → 手元のファイル）。足りなければ失敗にする。"""
    graphs = root / "infra" / "otp" / "graphs" / region
    storage = root / "var" / "storage" / region
    files = {
        "otp/graph.obj": graphs / "graph.obj",
        "otp/router-config.json": root / "infra" / "otp" / "router-config.json",
    }
    mesh = storage / STORAGE_MESH
    if region == SAMPLE_REGION:
        # 架空町は data/fixtures（API のイメージに入っている）だけで動く
        files[PUBLIC_MESH] = root / "data" / "fixtures" / "mesh_map_sample.geojson"
    else:
        files |= {f"storage/{region}/{key}": storage / key for key in STORAGE_FILES}
        gtfs = sorted((storage / STORAGE_GTFS).glob("*.zip"))
        if not gtfs:
            raise ReleaseError(f"時刻表がありません：{storage / STORAGE_GTFS}（make pipeline）")
        files |= {f"storage/{region}/{STORAGE_GTFS}/{p.name}": p for p in gtfs}
        files |= {
            f"storage/{region}/{key}": storage / key
            for key in STORAGE_OPTIONAL_FILES
            if (storage / key).is_file()
        }
        files[PUBLIC_MESH] = mesh
    missing = [str(p.relative_to(root)) for p in files.values() if not p.is_file()]
    if missing:
        raise ReleaseError(
            "足りないファイルがあります（make pipeline と make otp-build を先に）："
            + "、".join(missing)
        )
    return files


def input_hashes(root: Path, region: str) -> dict[str, str]:
    """計算に使うデータのハッシュ（画面に配るファイルを除く）。見本の結果が古くないかを比べる。"""
    return {
        k: sha256_of(p)
        for k, p in sorted(collect(root, region).items())
        if not k.startswith("public/")
    }


def collect_demos(root: Path, region: str, name: str, inputs: dict[str, str]) -> dict[str, bytes]:
    """見本の住所の結果に、この版の名前を書いたもの。別のデータで計算したものなら失敗にする。"""
    hint = f"（make precompute-demos REGION={region}）"
    found = sorted((root / "var" / "storage" / region / STORAGE_DEMOS).glob("*.json"))
    if not found:
        if region != SAMPLE_REGION:
            raise ReleaseError(f"見本の住所の結果がありません{hint}")
        print(f"注意：見本の住所の結果を入れません{hint}", file=sys.stderr)
    demos = {}
    for path in found:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("inputs") != inputs:
            raise ReleaseError(f"{path.name} は、いまと違うデータで計算したものです{hint}")
        doc["release_id"] = name
        body = json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n"
        demos[f"{DEMO}/{path.name}"] = body.encode()
    return demos


def excluded_feeds(root: Path, region: str) -> list[dict[str, str]]:
    """期限切れで取り込まなかった時刻表（版のメタ情報に残す）。"""
    path = root / "var" / "storage" / region / STORAGE_FEEDS
    if region == SAMPLE_REGION or not path.is_file():
        return []
    feeds = json.loads(path.read_text(encoding="utf-8"))["feeds"]
    return [
        {"id": f["id"], "name": f["name"], "valid_to": f["valid_to"], "reason": "expired"}
        for f in feeds
        if f["status"] == "expired"
    ]


def git_commit(root: Path) -> str:
    """コードの版。変更が残っていれば + を付ける。git が無ければ空。"""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return ""
    return head + ("+" if dirty else "")


def _size(data: Path | bytes) -> int:
    return len(data) if isinstance(data, bytes) else data.stat().st_size


def _digest(data: Path | bytes) -> str:
    return hashlib.sha256(data).hexdigest() if isinstance(data, bytes) else sha256_of(data)


def _add(tar: tarfile.TarFile, name: str, data: Path | bytes, mtime: float) -> None:
    info = tarfile.TarInfo(name)
    info.mode = 0o644  # コンテナの中の、root でない利用者も読める
    info.mtime = mtime
    if isinstance(data, bytes):
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    else:
        info.size = data.stat().st_size
        with data.open("rb") as f:
            tar.addfile(info, f)


def pack(root: Path, region: str, out_dir: Path, now: datetime) -> Path:
    name = now.strftime("%Y-%m-%d-%H%M")
    files: dict[str, Path | bytes] = dict(collect(root, region))
    files |= collect_demos(root, region, name, input_hashes(root, region))
    manifest = {
        "format": FORMAT_VERSION,
        "name": name,
        "region": region,
        "is_sample": region == SAMPLE_REGION,
        "created_at": now.isoformat(timespec="seconds"),
        "git_commit": git_commit(root),
        "excluded_feeds": excluded_feeds(root, region),
        "files": [
            {"path": k, "bytes": _size(p), "sha256": _digest(p)} for k, p in sorted(files.items())
        ],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / f"rehearsal-data-{region}-{name}.tar.gz"
    body = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
    with tarfile.open(archive, "w:gz", compresslevel=6) as tar:
        _add(tar, MANIFEST, body, now.timestamp())
        for key, path in sorted(files.items()):
            _add(tar, key, path, now.timestamp())
    checksum = archive.with_name(archive.name + ".sha256")
    checksum.write_text(f"{sha256_of(archive)}  {archive.name}\n", encoding="utf-8", newline="\n")
    return archive


# --- 展開する ---


def verify(folder: Path) -> str:
    """一覧どおりのファイルが、同じ中身でそろっているか確かめ、版の名前を返す。"""
    try:
        manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
        name, entries = str(manifest["name"]), manifest["files"]
        expected = {e["path"]: e["sha256"] for e in entries}
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ReleaseError(f"{MANIFEST} が読めません（{type(e).__name__}）") from None
    if manifest.get("format") != FORMAT_VERSION or not NAME.fullmatch(name):
        raise ReleaseError(f"{MANIFEST} の形が違います")
    found = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    if found - {MANIFEST} != set(expected):
        raise ReleaseError("一覧とファイルが合いません（足りないか、余分なファイルがある）")
    broken = [k for k, digest in expected.items() if sha256_of(folder / k) != digest]
    if broken:
        raise ReleaseError(f"チェックサムが合いません：{'、'.join(broken)}")
    return name


def install(archive: Path, releases: Path) -> str:
    """アーカイブを確かめて releases/<日付>/ に展開し、current を切り替える。"""
    checksum = archive.with_name(archive.name + ".sha256")
    if not checksum.is_file():
        raise ReleaseError(f"{checksum.name} がありません（アーカイブと一緒に送る）")
    if checksum.read_text(encoding="utf-8").split()[0] != sha256_of(archive):
        raise ReleaseError("アーカイブのチェックサムが合いません（送り直してください）")
    releases.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".tmp-", dir=releases))
    try:
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(work, filter="data")
        name = verify(work)
        # compose が読むフォルダは、中身が無くても作っておく（docker に作らせない）
        for sub in ("storage", "otp", DEMO, "public"):
            (work / sub).mkdir(exist_ok=True)
        for p in (work, *work.rglob("*")):
            p.chmod(0o755 if p.is_dir() else 0o644)
        dest = releases / name
        if dest.exists():
            raise ReleaseError(f"{name} はもうあります（切り替えるなら use {name}）")
        work.rename(dest)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    switch(releases, name)
    return name


# --- 切り替える・戻す ---


def list_releases(releases: Path) -> list[str]:
    """展開してある版（古い順）。"""
    if not releases.is_dir():
        return []
    return sorted(p.name for p in releases.iterdir() if p.is_dir() and NAME.fullmatch(p.name))


def current_release(releases: Path) -> str | None:
    link = releases / CURRENT
    return link.resolve().name if link.exists() else None


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def switch(releases: Path, name: str) -> None:
    if name not in list_releases(releases):
        raise ReleaseError(f"その版はありません：{name}")
    link = releases / CURRENT
    if link.exists() and not _is_link(link):
        raise ReleaseError(f"{link} がリンクではありません。中身を確かめてください")
    if sys.platform == "win32":
        # Windows ではリンクに権限が要るので、権限の要らないジャンクションを使う（手元の確認用）
        import _winapi

        if _is_link(link):
            link.rmdir() if link.is_junction() else link.unlink()
        _winapi.CreateJunction(str((releases / name).resolve()), str(link))
        return
    # 新しいリンクを作ってから置き換える（途中で止まっても current が消えない）
    fresh = releases / f".{CURRENT}-new"
    fresh.unlink(missing_ok=True)
    fresh.symlink_to(name, target_is_directory=True)
    os.replace(fresh, link)


def rollback(releases: Path) -> str:
    """いまの版の1つ前（日付の古い方）に切り替える。"""
    now = current_release(releases)
    older = [n for n in list_releases(releases) if now is not None and n < now]
    if not older:
        raise ReleaseError("戻せる前の版がありません")
    switch(releases, older[-1])
    return older[-1]


def show(releases: Path) -> str:
    now = current_release(releases)
    names = list_releases(releases)
    lines = [f"{'* ' if n == now else '  '}{n}" for n in names]
    return "\n".join(lines) or "展開した版はありません"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="データの版（docs/deploy.md）")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("pack", help="手元の成果物を1つのアーカイブにまとめる")
    p.add_argument("--region", required=True)
    p.add_argument("--out", type=Path, default=ROOT / "var" / "releases-out")
    for name, text in (
        ("install", "アーカイブを展開して切り替える"),
        ("use", "展開してある版に切り替える"),
        ("rollback", "1つ前の版に戻す"),
        ("list", "展開してある版（* が使っている版）"),
    ):
        p = sub.add_parser(name, help=text)
        if name == "install":
            p.add_argument("archive", type=Path)
        if name == "use":
            p.add_argument("name")
        p.add_argument("--releases", type=Path, default=ROOT / "releases")
        if name != "list":
            p.add_argument("--restart", action="store_true", help="切り替えたらコンテナを作り直す")
    args = parser.parse_args(argv)
    try:
        if args.command == "pack":
            archive = pack(ROOT, args.region, args.out, datetime.now().astimezone())
            print(f"作成：{archive}（{archive.stat().st_size / 1e6:.1f}MB）と .sha256")
            return 0
        if args.command == "list":
            print(show(args.releases))
            return 0
        if args.command == "install":
            name = install(args.archive, args.releases)
        elif args.command == "use":
            switch(args.releases, args.name)
            name = args.name
        else:
            name = rollback(args.releases)
    except ReleaseError as e:
        print(f"失敗：{e}", file=sys.stderr)
        return 1
    print(f"使う版：{name}")
    if args.restart:
        return subprocess.run(COMPOSE_UP, cwd=ROOT, check=False).returncode
    print("動いているコンテナに反映するには：" + " ".join(COMPOSE_UP))
    return 0


if __name__ == "__main__":
    sys.exit(main())
