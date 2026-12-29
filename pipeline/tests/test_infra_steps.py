"""infra の Step Functions が pipeline の全コマンドを順に動かすか。

対象は infra/lib/pipeline-steps.ts。
"""

from __future__ import annotations

import re

from rehearsal.settings import find_repo_root
from rehearsal_pipeline.steps.run import STEP_NAMES


def test_infra_runs_every_step_in_order() -> None:
    source = (find_repo_root() / "infra" / "lib" / "pipeline-steps.ts").read_text(encoding="utf-8")
    body = source[source.index("SINGLE_STEPS") :]
    positions = []
    for name in STEP_NAMES:
        match = re.search(rf'"{re.escape(name)}"|rehearsal-pipeline {re.escape(name)} ', body)
        assert match, f"infra/lib/pipeline-steps.ts に {name} がありません"
        positions.append(match.start())
    assert positions == sorted(positions), "infra の順番が pipeline の STEPS とずれています"
