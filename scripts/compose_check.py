"""本番の構成（compose.prod.yml）を架空町（SAMPLE）で動かして確かめる。make e2e-compose が呼ぶ。

    prepare  架空町のデータの版を2つ作って展開する（前の版に戻す確認のため2つ）
    check    回数制限のすり抜け・自動の復帰・前の版への戻し・ログ・メモリを確かめ、表を書く

標準ライブラリだけで動く。結果は var/compose-check.md。1つでも失敗すれば終了コード 1。
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

import data_release as dr

ROOT = dr.ROOT
RELEASES = ROOT / "var" / "e2e-releases"
OUT = ROOT / "var" / "e2e-out"
REPORT = ROOT / "var" / "compose-check.md"
ENV_FILE = "deploy/e2e.env"
COMPOSE = (
    *("docker", "compose", "--env-file", ENV_FILE),
    *("-p", "rehearsal-e2e", "-f", "compose.prod.yml"),
)
BUSYBOX = "busybox:1.37.0-musl"
SERVICES = ("proxy", "api", "otp")
LIMIT = 300  # compose.prod.yml の既定
KILL_WAIT_S = 15.0
RECOVER_TIMEOUT_S = 180.0
# ログに出てはいけない目印（架空の値）
SECRET_ADDRESS = "ログに出ない町1-2-3"
SECRET_LAT = "12.345678"


def run(*cmd: str, check: bool = True) -> str:
    done = subprocess.run(
        cmd, cwd=ROOT, check=False, capture_output=True, text=True, encoding="utf-8"
    )
    if check and done.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:6])}… が失敗しました：{done.stderr.strip()[-800:]}")
    return done.stdout.strip()


def get(url: str, headers: dict[str, str] | None = None) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(
            urllib.request.Request(url, headers=headers or {}), timeout=30
        ) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except OSError:
        return 0, b""


def container(service: str) -> str:
    return run(*COMPOSE, "ps", "-a", "-q", service)


def inspect(service: str, template: str) -> str:
    return run("docker", "inspect", "-f", template, container(service))


# --- 準備 ---


def prepare() -> None:
    """2つの版を、時刻を1分ずらして作る。前に作った確認用の版は消す。"""
    if dr._is_link(RELEASES / dr.CURRENT):
        link = RELEASES / dr.CURRENT
        link.rmdir() if link.is_junction() else link.unlink()
    for folder in (RELEASES, OUT):
        shutil.rmtree(folder, ignore_errors=True)
    now = datetime.now().astimezone()
    for at in (now - timedelta(minutes=1), now):
        name = dr.install(dr.pack(ROOT, dr.SAMPLE_REGION, OUT, at), RELEASES)
        print(f"展開：{name}")


# --- 確認 ---


def healthy(base: str) -> bool:
    status, body = get(f"{base}/api/health")
    return status == 200 and json.loads(body)["status"] == "ok"


def wait_healthy(base: str) -> float:
    start = time.monotonic()
    while time.monotonic() - start < RECOVER_TIMEOUT_S:
        if healthy(base):
            return time.monotonic() - start
        time.sleep(0.2)
    raise RuntimeError("時間内に戻りませんでした")


def memory_rows() -> list[str]:
    rows = []
    for service in (*SERVICES, "healer"):
        cid = container(service)
        shell = ["/usr/local/bin/busybox"] if service == "otp" else []
        values = {}
        for name in ("current", "peak", "max"):
            path = f"/sys/fs/cgroup/memory.{name}"
            text = run("docker", "exec", cid, *shell, "cat", path, check=False)
            values[name] = f"{int(text) / 2**20:,.0f}MB" if text.isdigit() else "－"
        rows.append(f"| {service} | {values['max']} | {values['current']} | {values['peak']} |")
    return rows


def signal(name: str, *services: str) -> None:
    """コンテナの中のプロセスに、外からシグナルを送る。

    KILL はメモリ不足や異常終了と同じ落ち方、STOP は動いたまま固まった状態になる。
    """
    pids = [inspect(s, "{{.State.Pid}}") for s in services]
    run("docker", "run", "--rm", "--privileged", "--pid=host", BUSYBOX, "kill", f"-{name}", *pids)


def docker_kill(service: str) -> str:
    """docker kill のあと、自動で戻るか。戻らなければ docker start で戻す。"""
    run("docker", "kill", container(service))
    start = time.monotonic()
    while time.monotonic() - start < KILL_WAIT_S:
        if inspect(service, "{{.State.Running}}") == "true":
            return f"戻った（{time.monotonic() - start:.1f} 秒）"
        time.sleep(0.5)
    run("docker", "start", container(service))
    return f"{KILL_WAIT_S:.0f} 秒待っても戻らない（人が止めた扱い）→ docker start で戻した"


def recovery_rows(base: str) -> list[str]:
    rows = []
    for service in SERVICES:
        by_hand = docker_kill(service)
        wait_healthy(base)
        time.sleep(11)  # Docker は 10 秒以上動いたコンテナの再起動を、待ち時間なしで始める
        before = int(inspect(service, "{{.RestartCount}}"))
        signal("KILL", service)
        time.sleep(0.3)
        seconds = wait_healthy(base) + 0.3
        if int(inspect(service, "{{.RestartCount}}")) <= before:
            raise RuntimeError(f"{service} が再起動していません")
        rows.append(f"| {service} | {seconds:.1f} 秒 | {by_hand} |")
    time.sleep(11)
    signal("KILL", "otp", "api")
    time.sleep(0.3)
    rows.append(f"| otp と api を同時に | {wait_healthy(base) + 0.3:.1f} 秒 | － |")
    return rows


def freeze(base: str) -> float:
    """api を動いたまま固め、見張り役（healer）が再起動して元に戻るまでの秒数。"""
    # Docker が一度「健康」と判定するまでは起動中の扱いで、固まっても数えない（start_period）
    start = time.monotonic()
    while inspect("api", "{{.State.Health.Status}}") != "healthy":
        if time.monotonic() - start > RECOVER_TIMEOUT_S:
            raise RuntimeError("api が健康と判定されません")
        time.sleep(1)
    before = inspect("api", "{{.State.StartedAt}}")
    signal("STOP", "api")
    seconds = wait_healthy(base)
    if inspect("api", "{{.State.StartedAt}}") == before:
        raise RuntimeError("固まった api が再起動されていません")
    return seconds


def spoof_statuses(base: str) -> tuple[int, int]:
    """1回ごとに違う偽の X-Forwarded-For を付けて上限より多く呼ぶ。（通った数, 429 の数）"""
    ok = blocked = 0
    for i in range(LIMIT + 50):
        fake = f"203.0.{i // 250}.{i % 250 + 1}"
        headers = {"X-Forwarded-For": fake, "X-Real-IP": fake, "Forwarded": f"for={fake}"}
        status, _ = get(f"{base}/api/support?municipality_code=00000", headers)
        ok += status == 200
        blocked += status == 429
    return ok, blocked


def secret_home(base: str) -> tuple[float, float]:
    _, body = get(f"{base}/api/geocode?q={urllib.parse.quote('坂上')}")
    found = json.loads(body)["candidates"][0]
    return found["lat"] + 0.0001, found["lon"] + 0.0001


def post_job(base: str, lat: float, lon: float) -> tuple[int, bytes]:
    body = {
        "home": {"lat": lat, "lon": lon},
        "errands": [{"category": "hospital", "times_per_week": 1}],
        "walk": {"max_meters": 777},
        "age_group": "75_84",
    }
    request = urllib.request.Request(
        f"{base}/api/rehearsal/jobs",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


def leaked(base: str) -> list[str]:
    """住所・緯度経度を付けて呼び（api が止まっているときも）、全部のログに出ていないか見る。"""
    quoted = urllib.parse.quote(SECRET_ADDRESS)
    urls = [
        f"{base}/api/geocode?q={quoted}",
        f"{base}/api/places?lat={SECRET_LAT}&lon={SECRET_LAT}",
    ]
    for url in urls:
        get(url)
    # 自由入力（受付）。見本の家から約 10m ずらした、この確認だけの場所
    lat, lon = secret_home(base)
    status, _ = post_job(base, lat, lon)
    if status != 202:
        raise RuntimeError(f"計算を受け付けません（{status}）")
    time.sleep(5)
    run(*COMPOSE, "stop", "api")
    if get(urls[0])[0] < 500:
        raise RuntimeError("api が止まっているのにエラーになりません")
    run(*COMPOSE, "start", "api")
    wait_healthy(base)
    logs = {s: run(*COMPOSE, "logs", "--no-color", s) for s in SERVICES}
    if not logs["proxy"]:
        raise RuntimeError("proxy のログが読めません")
    # 応答の丸めた場所（小数4桁まで同じになりうる）も、まとめて見つける
    marks = (
        f"{lat:.4f}",
        f"{lon:.4f}",
        SECRET_ADDRESS,
        quoted,
        SECRET_LAT,
        "坂上",
        urllib.parse.quote("坂上"),
    )
    return [f"{s}：{m}" for s, text in logs.items() for m in marks if m in text]


def published() -> list[str]:
    return [s for s in SERVICES if "HostPort" in inspect(s, "{{json .NetworkSettings.Ports}}")]


def rollback(base: str) -> tuple[str, str, float]:
    before = dr.current_release(RELEASES) or ""
    start = time.monotonic()
    after = dr.rollback(RELEASES)
    run(*COMPOSE, "up", "-d", "--no-build", "--force-recreate", "--wait")
    wait_healthy(base)
    seconds = time.monotonic() - start
    source = inspect("otp", "{{range .Mounts}}{{.Source}} {{end}}")
    print(f"otp が読んでいる場所：{source}")
    dr.switch(RELEASES, before)
    run(*COMPOSE, "up", "-d", "--no-build", "--force-recreate", "--wait")
    return before, after, seconds


def check(base: str) -> int:
    failures = []
    lines = ["# 本番の構成の確認（架空町 SAMPLE）", ""]
    lines += ["## メモリ（通しテストと負荷試験のあと）", ""]
    lines += ["| サービス | 上限 | いま | 最大 |", "|---|---:|---:|---:|", *memory_rows(), ""]

    ports = published()
    lines += [f"外にポートを開けているサービス：{'、'.join(ports)}", ""]
    if ports != ["proxy"]:
        failures.append("proxy 以外がポートを開けている")

    ok, blocked = spoof_statuses(base)
    lines += ["## 偽の X-Forwarded-For", "", f"通った {ok} 回、429 で断った {blocked} 回", ""]
    if ok > LIMIT or blocked < 50:
        failures.append("偽の X-Forwarded-For で回数制限をすり抜けた")
    if not healthy(base):
        failures.append("回数制限にかかると /health も止まる")

    lines += ["## 自動の復帰（画面から見て、全部が使えるまで）", ""]
    lines += ["| 落としたもの | 異常終了（kill -9） | docker kill |", "|---|---:|---|"]
    lines += [*recovery_rows(base), ""]

    lines += [f"固まった api（kill -STOP）を見張り役が再起動：{freeze(base):.0f} 秒", ""]

    before, after, seconds = rollback(base)
    lines += ["## 前の版に戻す", "", f"{before} → {after}：{seconds:.1f} 秒", ""]

    leaks = leaked(base)
    lines += ["## ログ", "", "住所・緯度経度は出ていない" if not leaks else f"出ている：{leaks}"]
    if leaks:
        failures.append("ログに住所・緯度経度が出ている")

    lines += ["", f"結果：{'合格' if not failures else '失敗 ' + '、'.join(failures)}"]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="本番の構成の確認")
    parser.add_argument("step", choices=("prepare", "check"))
    parser.add_argument("--base-url", default="http://127.0.0.1:8088")
    args = parser.parse_args()
    if args.step == "prepare":
        prepare()
        return 0
    return check(args.base_url)


if __name__ == "__main__":
    sys.exit(main())
