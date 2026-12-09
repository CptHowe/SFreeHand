from __future__ import annotations

import json
from pathlib import Path

from sfreehand.orchestrator import review_run, run_scenario

SCENARIO = (
    Path(__file__).resolve().parents[1]
    / "scenarios"
    / "ai_se"
    / "scenario.yaml"
)


def test_p0_stub_smoke(tmp_path: Path) -> None:
    run_dir = run_scenario(SCENARIO, "stub", tmp_path / "runs")
    world = json.loads((run_dir / "world.json").read_text(encoding="utf-8"))

    assert world["status"] == "awaiting_human"
    paths = {artifact["path"] for artifact in world["artifacts"]}
    assert {"solution.py", "poc.md", "evidence.json", "red_team.md"} <= paths
    assert (run_dir / "review" / "pending.json").is_file()

    review_run(run_dir, approve=True, note="p0 smoke")

    certificate = json.loads(
        (run_dir / "certificate.json").read_text(encoding="utf-8")
    )
    assert certificate["certificate_version"] == 1
    assert certificate["status"] == "certified"
    assert "S2:solution.py" in certificate["artifact_hashes"]
