"""固まったコンテナ（unhealthy）を再起動する見張り役（compose.prod.yml の healer）。

Docker は、落ちたコンテナは自動で戻すが、動いたまま固まったコンテナは戻さない。
ここでは Docker に状態を聞き、unhealthy が続いたら再起動する。標準ライブラリだけで動く。

- 見るのは、同じ compose の中で rehearsal.heal=true の印が付いたコンテナだけ
- otp が使えないと api も unhealthy になるので、otp が元気なときだけ api を再起動する
- docker stop・docker kill で人が止めたコンテナは起こさない（止めた人の意思とみなす）
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import time
import urllib.parse
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

SOCKET = "/var/run/docker.sock"
ALIVE_FILE = Path("/tmp/alive")
INTERVAL_S = 10.0
# Docker は、ヘルスチェックが retries 回続けて失敗すると unhealthy にする。
# それを見張りが何回続けて見たら直すか
UNHEALTHY_TIMES = 3
STOP_TIMEOUT_S = 10
# 先に直すもの（値のほうが元気でなければ、キーは触らない）
WAITS_FOR = {"api": "otp"}


@dataclass(frozen=True)
class Container:
    id: str
    service: str
    healthy: bool
    unhealthy: bool


@dataclass
class Watcher:
    """unhealthy が続いた回数を数え、再起動するものを決める（Docker には触らない）。"""

    times: int = UNHEALTHY_TIMES
    counts: dict[str, int] = field(default_factory=dict)

    def to_restart(self, containers: Iterable[Container]) -> list[Container]:
        found = list(containers)
        healthy = {c.service: c.healthy for c in found}
        out = []
        counts: dict[str, int] = {}
        for c in found:
            if not c.unhealthy:
                continue
            blocker = WAITS_FOR.get(c.service)
            if blocker is not None and not healthy.get(blocker, False):
                continue  # 数えない。otp が戻れば、api もひとりでに戻ることが多い
            counts[c.id] = self.counts.get(c.id, 0) + 1
            if counts[c.id] >= self.times:
                out.append(c)
                counts[c.id] = 0
        self.counts = counts
        return out


def parse(items: Iterable[Mapping[str, object]]) -> list[Container]:
    """Docker の一覧（GET /containers/json）から要るところだけ取り出す。"""
    out = []
    for item in items:
        labels = item.get("Labels")
        service = labels.get("com.docker.compose.service") if isinstance(labels, dict) else None
        status = str(item.get("Status", ""))
        out.append(
            Container(
                id=str(item["Id"]),
                service=str(service),
                healthy="(healthy)" in status,
                unhealthy="(unhealthy)" in status,
            )
        )
    return out


class DockerConnection(http.client.HTTPConnection):
    """Docker のソケットにつなぐ HTTP。"""

    def connect(self) -> None:
        self.sock = socket.socket(getattr(socket, "AF_UNIX"), socket.SOCK_STREAM)  # noqa: B009
        self.sock.settimeout(self.timeout)
        self.sock.connect(SOCKET)


def call(method: str, path: str) -> bytes:
    conn = DockerConnection("docker", timeout=60)
    try:
        conn.request(method, path)
        res = conn.getresponse()
        body = res.read()
        if res.status >= 400:
            raise OSError(f"Docker の応答 {res.status}")
        return body
    finally:
        conn.close()


def list_path(project: str) -> str:
    labels = ["rehearsal.heal=true", f"com.docker.compose.project={project}"]
    return "/containers/json?" + urllib.parse.urlencode({"filters": json.dumps({"label": labels})})


def main() -> None:
    project = os.environ["PROJECT"]
    watcher = Watcher()
    while True:
        try:
            for c in watcher.to_restart(parse(json.loads(call("GET", list_path(project))))):
                print(f"{c.service} が固まっているので再起動します", flush=True)
                call("POST", f"/containers/{c.id}/restart?t={STOP_TIMEOUT_S}")
                print(f"{c.service} を再起動しました", flush=True)
            ALIVE_FILE.touch()
        except (OSError, ValueError, http.client.HTTPException) as e:
            print(f"見張りに失敗しました（{type(e).__name__}）", flush=True)
        time.sleep(INTERVAL_S)


if __name__ == "__main__":
    main()
