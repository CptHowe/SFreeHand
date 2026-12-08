from __future__ import annotations

import json
from pathlib import Path

from sfreehand.competition import run_competition
from sfreehand.models import load_scenario
from sfreehand.orchestrator import review_run, run_scenario
from sfreehand.world import load_run

SCENARIO = Path(__file__).resolve().parents[1] / "scenarios" / "ai_se_p1" / "scenario.yaml"


def test_p1_stub_competition_and_certificate(tmp_path):
    run_dir = run_scenario(SCENARIO, agent_kind="stub", run_root=tmp_path)
    world = load_run(run_dir)
    assert world["status"] == "awaiting_human"
    assert world["winner"] == "A"
    assert world["market"]["projects"]["A"]["alive"] is True
    assert world["market"]["projects"]["B"]["alive"] is False
    assert "gate failed" in world["market"]["projects"]["B"]["killed_reason"]
    assert world["total_spent_usd"] <= 50
    assert len(world["knowledge"]) >= 4
    assert len(world["market"]["history"]) == 3
    assert (run_dir / "public" / "A" / "S2.json").is_file()
    assert (run_dir / "public" / "B" / "S2.json").is_file()
    assert (run_dir / "knowledge" / "A" / "S2.json").is_file()
    assert (run_dir / "capital" / "capital_analyst" / "research_note.md").is_file()

    reviewed = review_run(run_dir, approve=True, note="p1 test")
    assert reviewed["status"] == "completed"
    certificate = json.loads((run_dir / "certificate.json").read_text(encoding="utf-8"))
    assert certificate["status"] == "simulated_certified"
    assert certificate["winner"] == "A"
    assert certificate["novelty"] == "unverified"
    assert certificate["market"]["projects"]["B"]["alive"] is False
    assert certificate["knowledge"]


def test_p1_budget_exhaustion(tmp_path):
    scenario = load_scenario(SCENARIO)
    scenario.total_budget_usd = 0.2
    run_dir = run_competition(scenario, agent_kind="stub", run_root=tmp_path)
    world = load_run(run_dir)
    assert world["status"] == "budget_exhausted"
    assert world["winner"] is None
    assert world["total_spent_usd"] <= 0.3
