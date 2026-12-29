"""Docker イメージ・GitHub Actions・CDK のイメージが、版（1.2.3 など）で固定されているか（#43）。"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXACT = re.compile(r"\d+\.\d+\.\d+")


def image_pinned(ref: str) -> bool:
    if "@sha256:" in ref:
        return True
    tag = ref.rsplit("/", 1)[-1].partition(":")[2]
    return tag != "latest" and EXACT.match(tag) is not None


def dockerfile_images() -> list[tuple[str, str]]:
    found = []
    for path in ROOT.glob("**/Dockerfile"):
        if "node_modules" in path.parts or "var" in path.relative_to(ROOT).parts[:1]:
            continue
        stages: set[str] = set()
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", line, re.I)
            if m:
                if m.group(1) not in stages:
                    found.append((str(path.relative_to(ROOT)), m.group(1)))
                if m.group(2):
                    stages.add(m.group(2))
    return found


def test_docker_images_are_pinned() -> None:
    refs = dockerfile_images()
    for compose in [*ROOT.glob("docker-compose*.yml"), *ROOT.glob("compose*.yml")]:
        for m in re.finditer(r"^\s*image:\s*(\S+)", compose.read_text(encoding="utf-8"), re.M):
            refs.append((compose.name, m.group(1)))
    for env in ("dev", "prod"):
        config = json.loads((ROOT / "infra/config" / f"{env}.json").read_text(encoding="utf-8"))
        refs.append((f"{env}.json awsCliImage", config["awsCliImage"]))
        refs.append((f"{env}.json imageTag", f"rehearsal:{config['imageTag']}"))
    assert len(refs) >= 8
    assert [r for r in refs if not image_pinned(r[1])] == []


def test_actions_and_runners_are_pinned() -> None:
    bad = []
    uses = 0
    for wf in (ROOT / ".github/workflows").glob("*.yml"):
        text = wf.read_text(encoding="utf-8")
        for m in re.finditer(r"uses:\s*(\S+)", text):
            uses += 1
            version = m.group(1).partition("@")[2]
            if not re.fullmatch(r"v\d+\.\d+\.\d+|[0-9a-f]{40}", version):
                bad.append((wf.name, m.group(1)))
        bad += [(wf.name, r) for r in re.findall(r"runs-on:\s*(\S+)", text) if "latest" in r]
    assert uses > 0
    assert bad == []


def test_checker_rejects_floating_tags() -> None:
    floating = ("node:22-bookworm-slim", "aws-cli:latest", "busybox", "uv:python3.12-bookworm-slim")
    for ref in floating:
        assert not image_pinned(ref)
    assert image_pinned("node:22.24.0-bookworm-slim")
    assert image_pinned("ghcr.io/astral-sh/uv:0.9.30-python3.12-bookworm-slim")
