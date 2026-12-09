from __future__ import annotations

import json
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .agents import build_agents
from .competition import run_competition
from .gates import GateRunner
from .models import Action, Verdict, load_scenario
from .world import Ledger, World, load_run, utc_now


def run_scenario(
    scenario_path: Path,
    agent_kind: str = "stub",
    run_root: Path = Path("runs"),
    runtime_override: str | None = None,
) -> Path:
    scenario = load_scenario(Path(scenario_path))
    apply_runtime_override(scenario, runtime_override)
    if scenario.projects:
        return run_competition(scenario, agent_kind, run_root)
    return _run_single(scenario, agent_kind, run_root)


def apply_runtime_override(scenario, runtime_override: str | None) -> None:
    if runtime_override:
        scenario.runtime["mode"] = runtime_override


def _run_single(
    scenario,
    agent_kind: str = "stub",
    run_root: Path = Path("runs"),
) -> Path:
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    run_dir = (Path(run_root) / run_id).resolve()
    workspace = run_dir / "workspace"
    run_dir.mkdir(parents=True, exist_ok=False)
    shutil.copytree(scenario.repo, workspace)

    world = World(run_id, run_dir, workspace, scenario)
    ledger = Ledger(run_dir, workspace)
    gate_runner = GateRunner()
    agents = build_agents(scenario, workspace, agent_kind)
    world.log("run_started", scenario=scenario.name, agent_kind=agent_kind)

    for stage in scenario.stages:
        if stage not in scenario.gates:
            raise KeyError(f"scenario has no gate for stage {stage}")
        gate_spec = scenario.gates[stage]
        world.start_stage(stage)
        stage_passed = False
        last_verdict: Verdict | None = None

        for tick in range(max(1, scenario.max_ticks_per_stage)):
            world.tick = tick
            for agent in agents:
                deliverables = agent.spec.deliverables.get(stage, [])
                if not deliverables:
                    continue
                if all((workspace / rel).is_file() for rel in deliverables):
                    continue
                if not world.can_spend(agent.spec.id):
                    world.log("agent_out_of_budget", agent=agent.spec.id)
                    continue

                observation = world.observe(agent.spec.id, deliverables)
                try:
                    action = agent.act(observation)
                except Exception as exc:
                    action = Action(
                        agent_id=agent.spec.id,
                        kind="error",
                        summary=f"{type(exc).__name__}: {exc}",
                        cost=0,
                    )
                world.apply(action)

                for rel in action.artifacts:
                    try:
                        artifact = ledger.record_artifact(stage, rel, agent.spec.id)
                    except (FileNotFoundError, ValueError) as exc:
                        world.log(
                            "artifact_record_failed",
                            agent=agent.spec.id,
                            path=rel,
                            error=str(exc),
                        )
                        continue
                    world.add_artifact(artifact)

            last_verdict = gate_runner.evaluate(
                stage,
                gate_spec,
                workspace,
                run_dir,
                scenario.root / "gates",
            )
            world.add_verdict(last_verdict)
            _write_gate_verdict(run_dir, stage, last_verdict)
            if last_verdict.passed:
                stage_passed = True
                break

        if not stage_passed:
            world.status = "failed"
            world.log(
                "stage_failed",
                stage=stage,
                reasons=last_verdict.reasons if last_verdict else [],
            )
            ledger.write_manifest(world)
            world.save()
            return run_dir

        if gate_spec.human_check:
            world.status = "awaiting_human"
            world.log("human_review_requested", stage=stage)
            _write_pending_review(run_dir, world, stage, last_verdict)
            ledger.write_manifest(world)
            world.save()
            return run_dir

        world.log("stage_passed", stage=stage)

    world.status = "completed"
    world.log("run_completed")
    ledger.write_manifest(world)
    world.save()
    return run_dir


def review_run(run_dir: Path, approve: bool, note: str = "") -> dict[str, Any]:
    run_dir = Path(run_dir).resolve()
    world_path = run_dir / "world.json"
    world = load_run(run_dir)
    if world.get("status") != "awaiting_human":
        raise ValueError(f"run is not awaiting human review: {world.get('status')}")

    review_dir = run_dir / "review"
    review_dir.mkdir(parents=True, exist_ok=True)
    decision = {
        "run_id": world["run_id"],
        "approved": approve,
        "note": note,
        "reviewed_at": utc_now(),
    }
    (review_dir / "decision.json").write_text(
        json.dumps(decision, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    world["status"] = "completed" if approve else "rejected"
    world["reviewed_at"] = decision["reviewed_at"]
    world_path.write_text(
        json.dumps(world, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with (run_dir / "events.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {"at": utc_now(), "type": "human_review", **decision},
                ensure_ascii=False,
            )
            + "\n"
        )

    manifest_path = run_dir / "ledger" / "manifest.json"
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest_path.is_file()
        else {}
    )
    manifest["status"] = world["status"]
    manifest["human_review"] = decision
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    if approve:
        if world.get("winner") and world.get("market"):
            certificate = {
                "certificate_version": 2,
                "status": "simulated_certified",
                "run_id": world["run_id"],
                "scenario": world["scenario"],
                "domain": world["domain"],
                "winner": world["winner"],
                "novelty": "unverified",
                "market": world["market"],
                "knowledge": world.get("knowledge", []),
                "total_spent_usd": world.get("total_spent_usd", 0.0),
                "artifact_hashes": {
                    artifact["id"]: artifact["sha256"]
                    for artifact in manifest.get("artifacts", [])
                },
                "artifacts": manifest.get("artifacts", []),
                "verdicts": manifest.get("verdicts", []),
                "human_review": decision,
                "issued_at": utc_now(),
            }
        else:
            certificate = {
                "certificate_version": 1,
                "run_id": world["run_id"],
                "scenario": world["scenario"],
                "domain": world["domain"],
                "status": "certified",
                "issued_at": utc_now(),
                "artifact_hashes": {
                    artifact["id"]: artifact["sha256"]
                    for artifact in manifest.get("artifacts", [])
                },
                "artifacts": manifest.get("artifacts", []),
                "verdicts": manifest.get("verdicts", []),
                "human_review": decision,
            }
        (run_dir / "certificate.json").write_text(
            json.dumps(certificate, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return world


def _write_gate_verdict(run_dir: Path, stage: str, verdict: Verdict) -> None:
    path = run_dir / "gates" / f"{stage}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(verdict.__dict__, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _write_pending_review(
    run_dir: Path,
    world: World,
    stage: str,
    verdict: Verdict | None,
) -> None:
    review_dir = run_dir / "review"
    review_dir.mkdir(parents=True, exist_ok=True)
    pending = {
        "run_id": world.run_id,
        "stage": stage,
        "status": "awaiting_human",
        "verdict": verdict.__dict__ if verdict else None,
        "artifacts": [artifact.__dict__ for artifact in world.artifacts],
        "instruction": (
            "Review the evidence bundle, then run: "
            f"sfh review --run {run_dir} --approve|--reject"
        ),
    }
    (review_dir / "pending.json").write_text(
        json.dumps(pending, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
