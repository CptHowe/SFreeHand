from __future__ import annotations

import json
from pathlib import Path

from sfreehand.agents import FreeHandAgent
from sfreehand.gates import GateRunner
from sfreehand.models import AgentSpec, Observation, load_scenario
from sfreehand.orchestrator import review_run, run_scenario
from sfreehand.world import load_run

SCENARIO = Path(__file__).resolve().parents[1] / "scenarios" / "ai_se" / "scenario.yaml"


def test_p0_stub_run_and_review(tmp_path):
    run_dir = run_scenario(SCENARIO, agent_kind="stub", run_root=tmp_path)
    world = load_run(run_dir)
    assert world["status"] == "awaiting_human"
    assert (run_dir / "workspace" / "solution.py").is_file()

    manifest = json.loads(
        (run_dir / "ledger" / "manifest.json").read_text(encoding="utf-8")
    )
    artifact_ids = {artifact["id"] for artifact in manifest["artifacts"]}
    assert "S0:domain_map.md" in artifact_ids
    assert "S1:hypothesis.md" in artifact_ids
    assert "S2:solution.py" in artifact_ids
    assert "S2:red_team.md" in artifact_ids

    reviewed = review_run(run_dir, approve=True, note="smoke test")
    assert reviewed["status"] == "completed"

    certificate = json.loads(
        (run_dir / "certificate.json").read_text(encoding="utf-8")
    )
    assert certificate["status"] == "certified"
    assert certificate["artifact_hashes"]


def test_gate_rejects_tampered_bench(tmp_path):
    run_dir = run_scenario(SCENARIO, agent_kind="stub", run_root=tmp_path)
    baseline = run_dir / "workspace" / "bench" / "baseline.py"
    baseline.write_text(
        "def unique_preserve_order(items):\n    return []\n",
        encoding="utf-8",
    )
    benchmark = run_dir / "workspace" / "bench" / "benchmark.py"
    benchmark.write_text("def evaluate(*args, **kwargs):\n    return {'passed': True}\n", encoding="utf-8")

    scenario = load_scenario(SCENARIO)
    verdict = GateRunner().evaluate(
        "S2",
        scenario.gates["S2"],
        run_dir / "workspace",
        run_dir,
        scenario.root / "gates",
    )
    assert verdict.passed is False
    integrity_reasons = [reason for reason in verdict.reasons if "integrity" in reason]
    assert len(integrity_reasons) == 2


def test_freehand_agent_requires_env(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    spec = AgentSpec(
        id="engineer",
        role="engineer",
        goal="build",
        budget=10,
        deliverables={"S2": ["solution.py"]},
    )
    agent = FreeHandAgent(spec, tmp_path, {"api_key_env": "DEEPSEEK_API_KEY"})
    observation = Observation(
        run_id="test",
        stage="S2",
        tick=0,
        agent_id="engineer",
        role="engineer",
        goal="build",
        workspace=tmp_path,
        run_dir=tmp_path,
        budget=10,
        required_artifacts=["solution.py"],
    )
    action = agent.act(observation)
    assert action.kind == "error"
    assert "DEEPSEEK_API_KEY" in action.summary
