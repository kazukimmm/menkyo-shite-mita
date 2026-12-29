"""デモ住所の「車なしの1週間」が、手元と本番で同じか比べる。

    uv run python scripts/compare_results.py --region <地域> --local http://127.0.0.1:8000 --prod https://<ドメイン>/api

違いは「どの項目か」だけを出す（住所・緯度経度・地図の線は出さない）。違いがあれば終了コード 1。
"""

from __future__ import annotations

import argparse
import sys
import time
from typing import Any

import httpx

from rehearsal.domain import SanityPoint
from rehearsal.settings import get_settings
from rehearsal_pipeline.sanity import point_request
from rehearsal_pipeline.stages import make_context

MAX_SHOWN = 8
# 値が座標なので、違っても中身を出さない項目
COORDINATE_KEYS = frozenset({"geometry", "lat", "lon", "elevation", "steep_sections"})


def differences(a: Any, b: Any, path: str = "") -> list[str]:
    """違う項目の道筋（値は、座標でない短いものだけ添える）。"""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for key in sorted(a.keys() | b.keys()):
            here = f"{path}.{key}" if path else key
            if key in COORDINATE_KEYS:
                out += [] if a.get(key) == b.get(key) else [f"{here}（座標）"]
            else:
                out += differences(a.get(key), b.get(key), here)
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}：件数 {len(a)} → {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b, strict=True))
                for d in differences(x, y, f"{path}[{i}]")]  # fmt: skip
    if a == b:
        return []
    if isinstance(a, dict | list) or isinstance(b, dict | list):
        return [path]
    return [f"{path}：{str(a)[:40]} → {str(b)[:40]}"]


def main() -> int:
    parser = argparse.ArgumentParser(description="手元と本番の結果を比べる")
    parser.add_argument("--region", required=True)
    parser.add_argument("--local", required=True)
    parser.add_argument("--prod", required=True)
    args = parser.parse_args()
    ctx = make_context(get_settings(), args.region, scope="demo")
    print("| デモ住所 | 結果 | 手元（秒） | 本番（秒） |\n|---|---|---:|---:|")
    failed = False
    with httpx.Client(timeout=180) as client:
        for home in ctx.region.demo_homes:
            body = point_request(
                ctx, SanityPoint(id=home.id, label=home.label, lat=home.lat, lon=home.lon)
            )
            payload = body.model_dump(mode="json", exclude_none=True)
            replies, seconds = [], []
            for base in (args.local, args.prod):
                start = time.perf_counter()
                res = client.post(f"{base.rstrip('/')}/rehearsal", json=payload)
                seconds.append(time.perf_counter() - start)
                replies.append(
                    res.json() if res.status_code == 200 else {"status": res.status_code}
                )
            diff = differences(replies[0], replies[1])
            ok = not diff and "status" not in replies[0]
            failed |= not ok
            shown = "同じ" if ok else f"違い {len(diff)} か所"
            print(f"| {home.label} | {shown} | {seconds[0]:.1f} | {seconds[1]:.1f} |", flush=True)
            for line in diff[:MAX_SHOWN]:
                print(f"    - {line}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
