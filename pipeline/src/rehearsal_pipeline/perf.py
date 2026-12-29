"""API の簡単な負荷試験：同時 N 件の「車なしの1週間」を投げ、応答時間を docs/perf.md に記録する。

送る住所は地域設定のデモ住所（demo_homes）と代表地点（sanity_points）。結果の保存（キャッシュ）に当たらないよう、
1件ごとに歩ける距離を変える。記録には地点の名前と時間だけを書き、緯度経度は書かない。
"""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from rehearsal.domain import SanityPoint
from rehearsal_pipeline.sanity import point_request
from rehearsal_pipeline.stages import PipelineContext

PERF_DOC = "docs/perf.md"
# 1件ごとに変える「歩ける距離」（画面の選択肢と同じ）
WALK_CHOICES = (300, 500, 800, 1000, 1500)

# (URL の道, 送る JSON) -> HTTP の状態コード
Post = Callable[[str, dict[str, Any]], int]


@dataclass
class Sample:
    label: str
    status: int | str
    seconds: float


@dataclass
class PerfResult:
    region: str
    base_url: str
    concurrency: int
    limit_seconds: float
    routing: str
    samples: list[Sample] = field(default_factory=list)
    wall_seconds: float = 0.0
    skipped: str | None = None

    @property
    def ok(self) -> bool:
        return (
            self.skipped is None
            and bool(self.samples)
            and all(s.status == 200 for s in self.samples)
            and self.wall_seconds <= self.limit_seconds
        )

    def times(self) -> list[float]:
        return [s.seconds for s in self.samples]


def perf_points(ctx: PipelineContext) -> list[SanityPoint]:
    """デモ住所、代表地点の順。同じ場所は1回だけ。"""
    homes = [
        SanityPoint(id=h.id, label=h.label, lat=h.lat, lon=h.lon) for h in ctx.region.demo_homes
    ]
    unique = {(p.lat, p.lon): p for p in reversed([*homes, *ctx.region.sanity_points])}
    return list(reversed(unique.values()))


def bodies(ctx: PipelineContext, n: int, nonce: int = 0) -> list[tuple[str, dict[str, Any]]]:
    """送る中身を n 件。デモ住所と代表地点を順に使い、歩ける距離を1件ごとに変える。

    nonce（m）を足すと、前に測ったときや見本の住所の、残っている結果に当たらない。
    """
    points = perf_points(ctx)
    out: list[tuple[str, dict[str, Any]]] = []
    for i in range(n):
        point = points[i % len(points)]
        body = point_request(ctx, point).model_dump(mode="json", exclude_none=True)
        body["walk"]["max_meters"] = WALK_CHOICES[i % len(WALK_CHOICES)] + nonce
        out.append((f"{point.label}・{body['walk']['max_meters']}m", body))
    return out


def run_perf(
    ctx: PipelineContext,
    post: Post,
    *,
    base_url: str,
    concurrency: int = 5,
    limit_seconds: float = 120.0,
    nonce: int = 0,
    routing: str = "不明",
    clock: Callable[[], float] = time.perf_counter,
) -> PerfResult:
    result = PerfResult(ctx.region.id, base_url, concurrency, limit_seconds, routing)
    if not perf_points(ctx):
        result.skipped = (
            "デモ住所も代表地点も未設定です"
            f"（config/regions/{ctx.region.id}.yaml の demo_homes・sanity_points）"
        )
        return result

    def one(item: tuple[str, dict[str, Any]]) -> Sample:
        label, body = item
        start = clock()
        try:
            status: int | str = post("/rehearsal", body)
        except Exception as e:  # 失敗も1件として記録する（中身は出さない）
            status = type(e).__name__
        return Sample(label, status, clock() - start)

    start = clock()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        result.samples = list(pool.map(one, bodies(ctx, concurrency, nonce)))
    result.wall_seconds = clock() - start
    return result


def render(result: PerfResult, *, when: str, note: str = "") -> str:
    lines = [
        f"## 応答時間（{result.region}）",
        "",
        f"`make perf REGION={result.region}` が書いたもの（この節は手で直さない）。"
        "同時に投げた「車なしの1週間」の応答時間。",
        "",
        "| 項目 | 値 |",
        "|---|---|",
        f"| 測った日時 | {when} |",
        f"| 地域 | {result.region} |",
        f"| API | {result.base_url} |",
        f"| 経路計算 | {result.routing} |",
        f"| 同時に投げた数 | {result.concurrency} |",
        f"| 目安 | 全部が {result.limit_seconds:g} 秒以内に返る |",
    ]
    if result.skipped:
        lines += ["", f"未実施：{result.skipped}"]
        return "\n".join(lines) + "\n"
    times = result.times()
    lines += [
        f"| 全部が返るまで | {result.wall_seconds:.1f} 秒 |",
        f"| 1件の中央値 | {statistics.median(times):.1f} 秒 |",
        f"| 1件の最大 | {max(times):.1f} 秒 |",
        f"| 判定 | {'OK' if result.ok else '目安を超えた'} |",
        "",
        "| 送った住所（デモ住所・代表地点）・歩ける距離 | 状態 | 秒 |",
        "|---|---|---|",
    ]
    lines += [f"| {s.label} | {s.status} | {s.seconds:.1f} |" for s in result.samples]
    if note:
        lines += ["", note]
    return "\n".join(lines) + "\n"


def update_doc(doc: str, region_id: str, section: str) -> str:
    """docs/perf.md のうち、この地域の応答時間の節だけを差し替える（ほかの節は残す）。"""
    start, end = f"<!-- perf:{region_id} ここから -->", f"<!-- perf:{region_id} ここまで -->"
    block = f"{start}\n{section.strip()}\n{end}"
    if start in doc and end in doc:
        before, rest = doc.split(start, 1)
        return before + block + rest.split(end, 1)[1]
    return f"{doc.rstrip()}\n\n{block}\n"
