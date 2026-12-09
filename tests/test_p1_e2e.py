from __future__ import annotations

import json
from pathlib import Path

import yaml

from sfreehand.orchestrator import review_run, run_scenario

SCENARIO = (
    Path(__file__).resolve().parents[1]
    / "scenarios"
    / "ai_se_p1"
    / "scenario.yaml"
)


def _load_world(run_dir: Path) -> dict:
    return json.loads((run_dir / "world.json").read_text(encoding="utf-8"))


def test_p1_stub_end_to_end(tmp_path: Path) -> None:
    run_dir = run_scenario(SCENARIO, "stub", tmp_path / "runs")
    world = _load_world(run_dir)

    assert world["status"] == "awaiting_human"
    assert world["winner"] == "A"

    projects = world["market"]["projects"]
    assert projects["A"]["alive"] is True
    assert projects["B"]["alive"] is False
    assert "gate failed" in (projects["B"]["killed_reason"] or "")

    assert world["total_spent_usd"] <= world["total_budget_usd"] <= 50
    assert len(world["knowledge"]) >= 4
    assert len(world["market"]["history"]) == 3
    assert len(projects["A"]["funding_history"]) == 3
    assert projects["A"]["market_cap"] > projects["B"]["market_cap"]

    review_run(run_dir, approve=True, note="stub acceptance")
    certificate = json.loads(
        (run_dir / "certificate.json").read_text(encoding="utf-8")
    )
    assert certificate["status"] == "simulated_certified"
    assert certificate["novelty"] == "unverified"
    assert certificate["winner"] == "A"
    assert certificate["artifact_hashes"]


def test_p1_budget_cap_exhausts_run(tmp_path: Path) -> None:
    data = yaml.safe_load(SCENARIO.read_text(encoding="utf-8"))
    data["total_budget_usd"] = 0.05
    data["repo"] = str((SCENARIO.parent / "repo").resolve())

    scenario_path = tmp_path / "low_budget.yaml"
    scenario_path.write_text(
        yaml.safe_dump(data, sort_keys=False),
        encoding="utf-8",
    )

    run_dir = run_scenario(scenario_path, "stub", tmp_path / "runs")
    world = _load_world(run_dir)

    assert world["status"] == "budget_exhausted"
    assert world["total_spent_usd"] <= 0.05
    assert not (run_dir / "certificate.json").is_file()
