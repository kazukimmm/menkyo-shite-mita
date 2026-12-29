"""OpenTripPlanner（OTP）のグラフ作りと起動・停止。

    make otp-build-sample          # 架空町のグラフを作る
    make otp-build REGION=kochi    # infra/otp/graphs/kochi に置いたデータでグラフを作る
    make otp-up / make otp-down    # 起動（http://localhost:8080）・停止

動かし方（--runner）は2つ。版はどちらも OTP_VERSION にそろえる。
- docker：docker-compose.yml の otp サービス（イメージ opentripplanner/opentripplanner:<版>）
- java：GitHub のリリースの otp-shaded-<版>.jar を .cache/otp/ に取り、Java 25 以上で動かす
auto（既定）は docker が動いていれば docker、入っていないか止まっていれば java。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx

from rehearsal.adapters.routing.otp import GRAPHQL_PATH, OtpRoutingEngine
from rehearsal.adapters.routing.otp import OTP_VERSION as OTP_VERSION
from rehearsal.domain import RegionConfig
from rehearsal.ports import RoutingUnavailableError
from rehearsal.settings import get_settings
from rehearsal_pipeline.downloads import fetch_verified
from rehearsal_pipeline.gtfs import zip_gtfs

OTP_JAR = f"otp-shaded-{OTP_VERSION}.jar"
OTP_JAR_URL = (
    f"https://github.com/opentripplanner/OpenTripPlanner/releases/download/v{OTP_VERSION}/{OTP_JAR}"
)
# GitHub のリリースに公開されている sha256（v2.10.0）
OTP_JAR_SHA256 = "8acd28081f859cfbb4a18a7979789fc02d472f229ce656167f3da5971eea7990"
DOCKER_IMAGE = f"opentripplanner/opentripplanner:{OTP_VERSION}"

ROUTER_CONFIG = "router-config.json"
CONFIG_FILES = ("build-config.json", ROUTER_CONFIG)
DEM_NAME = "dem.tif"  # infra/otp/build-config.json の dem.source と同じ名前
DEFAULT_PORT = 8080
READY_TIMEOUT_S = 300

Runner = Literal["auto", "docker", "java"]


@dataclass(frozen=True)
class OtpPaths:
    root: Path

    @property
    def infra(self) -> Path:
        return self.root / "infra" / "otp"

    def graph_dir(self, region_id: str) -> Path:
        return self.infra / "graphs" / region_id

    @property
    def jar(self) -> Path:
        return self.root / ".cache" / "otp" / OTP_JAR

    @property
    def work(self) -> Path:
        return self.root / "data" / "work" / "otp"

    @property
    def pid_file(self) -> Path:
        return self.work / "otp.pid"


def java_heap() -> str:
    """java のヒープの上限（OTP_HEAP。目安は docs/perf.md）。"""
    return f"-Xmx{get_settings().otp_heap}"


def docker_running() -> bool:
    """docker のエンジンに繋がるか（コマンドだけあって、エンジンが止まっていることがある）。"""
    docker = shutil.which("docker")
    if not docker:
        return False
    try:
        result = subprocess.run([docker, "info"], capture_output=True, check=False, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def resolve_runner(runner: Runner) -> Literal["docker", "java"]:
    if runner != "auto":
        return runner
    return "docker" if docker_running() else "java"


def write_dem_sources(graph_dir: Path) -> None:
    """build-config.json の dem に、置いてある標高（dem*.tif）を全部並べる。"""
    path = graph_dir / "build-config.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    names = sorted(p.name for p in graph_dir.glob("dem*.tif"))
    base = config["dem"][0]
    config["dem"] = [{**base, "source": name} for name in names]
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8", newline="\n")


def prepare_graph_dir(paths: OtpPaths, region: RegionConfig) -> list[Path]:
    """グラフの置き場に設定ファイルをコピーし、架空町ならサンプルデータも置く。置いたファイルを返す。

    架空の地域（is_sample）は data/fixtures の GTFS・OSM・標高をコピーする。
    それ以外は、置き場にすでに GTFS（名前に gtfs）と OSM があることを確かめる。
    """
    dest = paths.graph_dir(region.id)
    dest.mkdir(parents=True, exist_ok=True)
    written = []
    for name in CONFIG_FILES:
        written.append(Path(shutil.copyfile(paths.infra / name, dest / name)))

    if region.is_sample:
        fixtures = paths.root / "data" / "fixtures"
        written.append(zip_gtfs(fixtures / "gtfs", dest / f"{region.id}-gtfs.zip"))
        # OTP 2 が読むのは PBF だけ（XML の .osm は読まない）
        for osm in sorted((fixtures / "osm").glob("*.osm.pbf")):
            written.append(Path(shutil.copyfile(osm, dest / osm.name)))
        dems = sorted((fixtures / "dem").glob("*.tif"))
        if dems:
            written.append(Path(shutil.copyfile(dems[0], dest / DEM_NAME)))
    else:
        has_gtfs = any("gtfs" in p.name.lower() for p in dest.iterdir())
        has_osm = any(p.name.endswith(".pbf") for p in dest.iterdir())
        if not (has_gtfs and has_osm):
            raise FileNotFoundError(
                f"{dest} に GTFS（名前に gtfs を含む zip）と OSM（.osm.pbf）を置いてください"
                "（置き方は README.md）"
            )
    if region.is_sample and not any(p.name.endswith(".pbf") for p in dest.iterdir()):
        raise FileNotFoundError("data/fixtures/osm/sample.osm.pbf がありません（make fixtures）")
    if not (dest / DEM_NAME).is_file():
        raise FileNotFoundError(
            f"{dest / DEM_NAME} がありません（build-config.json が標高として読む名前）"
        )
    write_dem_sources(dest)
    return written


def ensure_jar(paths: OtpPaths) -> Path:
    return fetch_verified(OTP_JAR_URL, paths.jar, OTP_JAR_SHA256, label=f"OTP {OTP_VERSION}")


# OTP 2.9 以降は Java 25 でビルドされている（class file version 69）
JAVA_MIN_MAJOR = 25
# PATH の java が古いときに探す場所（Windows の主な入れ先）
JAVA_SEARCH_GLOBS = (
    "C:/Program Files/Microsoft/jdk-*/bin/java.exe",
    "C:/Program Files/Eclipse Adoptium/jdk-*/bin/java.exe",
    "C:/Program Files/Java/jdk-*/bin/java.exe",
)


def java_major_version(java: str) -> int | None:
    """java -version の版（主番号）。読めなければ None。"""
    try:
        result = subprocess.run([java, "-version"], capture_output=True, text=True, check=False)
    except OSError:
        return None
    match = re.search(r'version "(\d+)', result.stderr + result.stdout)
    return int(match.group(1)) if match else None


def find_java(min_major: int = JAVA_MIN_MAJOR) -> str:
    """Java（min_major 以上）を探す。PATH を先に見て、無ければ主な入れ先を新しい順に見る。"""
    candidates: list[str] = []
    on_path = shutil.which("java")
    if on_path:
        candidates.append(on_path)
    for pattern in JAVA_SEARCH_GLOBS:
        drive, rest = pattern.split("/", 1)
        found = sorted(Path(drive + "/").glob(rest), reverse=True)
        candidates += [str(p) for p in found]
    for java in candidates:
        major = java_major_version(java)
        if major is not None and major >= min_major:
            return java
    raise RuntimeError(
        f"Java {min_major} 以上が見つかりません（OTP {OTP_VERSION} に必要）。"
        "例：winget install Microsoft.OpenJDK.25、または OTP_RUNNER=docker"
    )


def _compose(paths: OtpPaths, region_id: str, *args: str) -> list[str]:
    docker = shutil.which("docker")
    if not docker:
        raise RuntimeError("docker が見つかりません（--runner java なら Java で動かせます）")
    return [docker, "compose", "--project-directory", str(paths.root), "--profile", "otp", *args]


def _compose_env(region_id: str, port: int) -> dict[str, str]:
    heap = get_settings().otp_heap
    return {**os.environ, "OTP_GRAPH": region_id, "OTP_PORT": str(port), "OTP_HEAP": heap}


def build_graph(paths: OtpPaths, region: RegionConfig, runner: Runner) -> Path:
    """グラフを作り、置き場に graph.obj を保存する。"""
    prepare_graph_dir(paths, region)
    return run_graph_build(paths, region, runner)


def run_graph_build(paths: OtpPaths, region: RegionConfig, runner: Runner) -> Path:
    """置き場（infra/otp/graphs/<地域>）にそろえたデータでグラフを作る。

    pipeline の build-otp-graph からも使う。
    """
    graph_dir = paths.graph_dir(region.id)
    chosen = resolve_runner(runner)
    if chosen == "docker":
        command = _compose(paths, region.id, "run", "--rm", "otp", "--build", "--save")
        subprocess.run(command, check=True, env=_compose_env(region.id, DEFAULT_PORT))
    else:
        jar = ensure_jar(paths)
        command = [find_java(), java_heap(), "-jar", str(jar), "--build", "--save", str(graph_dir)]
        subprocess.run(command, check=True)
    graph = graph_dir / "graph.obj"
    if not graph.is_file():
        raise RuntimeError(f"グラフができませんでした：{graph}")
    return graph


def is_ready(base_url: str) -> bool:
    try:
        with httpx.Client() as client:
            OtpRoutingEngine(base_url, client=client, timeout_s=5).check()
    except RoutingUnavailableError:
        return False
    return True


def wait_until_ready(base_url: str, timeout_s: float = READY_TIMEOUT_S) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if is_ready(base_url):
            return
        time.sleep(2)
    raise TimeoutError(
        f"OTP が {timeout_s:g} 秒以内に起動しませんでした（{base_url}{GRAPHQL_PATH}）"
    )


def start_server(paths: OtpPaths, region: RegionConfig, runner: Runner, port: int) -> str:
    """OTP を裏で起動し、問い合わせに答えるまで待つ。URL を返す。"""
    base_url = f"http://localhost:{port}"
    if is_ready(base_url):
        print(f"OTP はすでに動いています：{base_url}")
        return base_url
    graph_dir = paths.graph_dir(region.id)
    if not (graph_dir / "graph.obj").is_file():
        raise FileNotFoundError(f"グラフがありません。先に make otp-build（{graph_dir}）")
    # 検索の設定は起動のときに読まれるので、グラフを作り直さなくても、いまの設定を使う
    shutil.copyfile(paths.infra / ROUTER_CONFIG, graph_dir / ROUTER_CONFIG)
    chosen = resolve_runner(runner)
    if chosen == "docker":
        command = _compose(paths, region.id, "up", "-d", "otp")
        subprocess.run(command, check=True, env=_compose_env(region.id, port))
    else:
        jar = ensure_jar(paths)
        paths.work.mkdir(parents=True, exist_ok=True)
        log = (paths.work / f"otp-{region.id}.log").open("wb")
        command = [find_java(), java_heap(), "-jar", str(jar), "--load", "--serve"]
        command += ["--port", str(port), str(graph_dir)]
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        process = subprocess.Popen(
            command, stdout=log, stderr=subprocess.STDOUT, creationflags=flags
        )
        paths.pid_file.write_text(json.dumps({"pid": process.pid, "region": region.id}))
        print(f"OTP を起動しました（pid {process.pid}、ログ {log.name}）")
    wait_until_ready(base_url)
    return base_url


def stop_server(paths: OtpPaths, runner: Runner) -> bool:
    """otp-up で起動した OTP を止める。止めたものがあれば True。"""
    if paths.pid_file.is_file():
        pid = int(json.loads(paths.pid_file.read_text())["pid"])
        paths.pid_file.unlink()
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass  # もう動いていない（前の記録が残っていただけ）。docker の方を見る
        else:
            print(f"OTP（pid {pid}）を止めました")
            return True
    if resolve_runner(runner) == "docker":
        subprocess.run(_compose(paths, "sample", "stop", "otp"), check=True)
        return True
    return False
