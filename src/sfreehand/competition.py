from __future__ import annotations

import difflib
import json
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .agents import build_p1_agent
from .gates import GateRunner
from .market import Market, build_market
from .models import Action, AgentSpec, Scenario, Verdict
from .world import Ledger, World, utc_now


def run_competition(
    scenario: Scenario,
    agent_kind: str = "stub",
    run_root: Path = Path("runs"),
) -> Path:
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    run_dir = (Path(run_root) / run_id).resolve()
    run_dir.mkdir(parents=True, exist_ok=False)

    world = World(run_id, run_dir, run_dir, scenario)
    ledger = Ledger(run_dir, run_dir)
    gate_runner = GateRunner()
    public_dir = run_dir / "public"
    public_dir.mkdir()
    knowledge_dir = run_dir / "knowledge"
    knowledge_dir.mkdir()

    project_dirs: dict[str, Path] = {}
    for project in scenario.projects:
        project_dir = run_dir / "projects" / project.id
        shutil.copytree(scenario.repo, project_dir)
        (project_dir / "project.json").write_text(
            json.dumps(
                {
                    "id": project.id,
                    "name": project.name,
                    "risk_profile": project.risk_profile,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        project_dirs[project.id] = project_dir
        world.projects[project.id] = {
            "name": project.name,
            "risk_profile": project.risk_profile,
        }

    market = build_market(scenario.projects, scenario.market)
    world.market = market.as_dict()
    _write_market_public(public_dir, market)
    world.log(
        "competition_started",
        scenario=scenario.name,
        agent_kind=agent_kind,
        projects=[project.id for project in scenario.projects],
        total_budget_usd=scenario.total_budget_usd,
    )

    budget_exhausted = False
    for stage in scenario.stages:
        if stage not in scenario.gates:
            raise KeyError(f"scenario has no gate for stage {stage}")
        gate_spec = scenario.gates[stage]
        world.start_stage(stage)
        gate_passed: dict[str, bool] = {}

        # Phase 1: builders and sellers for every alive project.
        for project in scenario.projects:
            project_dir = project_dirs[project.id]
            if not market.projects[project.id].alive:
                continue
            for spec in _project_agents(scenario, project.id, stage, judger=False):
                action = _run_agent(
                    spec,
                    scenario,
                    world,
                    ledger,
                    stage,
                    project_dir,
                    None,
                    project_id=project.id,
                    instructions=_load_lessons(knowledge_dir, project.id),
                    agent_kind=agent_kind,
                )
                if action is None:
                    if world.total_budget_exhausted():
                        budget_exhausted = True
                        break
                    continue
                if world.total_budget_exhausted():
                    budget_exhausted = True
                    break
            if budget_exhausted:
                break
        if budget_exhausted:
            break

        # Phase 2: pre-gate filings, then cross-project judgers.
        if stage == "S2":
            for project in scenario.projects:
                if market.projects[project.id].alive:
                    _write_pre_gate_filing(
                        public_dir,
                        project_dirs[project.id],
                        project.id,
                        stage,
                        market,
                        scenario.repo,
                    )
            for project in scenario.projects:
                if not market.projects[project.id].alive:
                    continue
                for spec in _project_agents(scenario, project.id, stage, judger=True):
                    target = spec.judges_project
                    if not target or not market.projects.get(target, None):
                        continue
                    if not market.projects[target].alive:
                        continue
                    action = _run_agent(
                        spec,
                        scenario,
                        world,
                        ledger,
                        stage,
                        project_dirs[project.id],
                        public_dir,
                        project_id=project.id,
                        instructions=_load_lessons(knowledge_dir, project.id),
                        target_project=target,
                        agent_kind=agent_kind,
                    )
                    if action is None:
                        if world.total_budget_exhausted():
                            budget_exhausted = True
                            break
                        continue
                    _copy_judgement(
                        project_dirs[project.id],
                        project_dirs[target],
                        scenario,
                        world,
                        ledger,
                        stage,
                        spec,
                        target,
                    )
                    if world.total_budget_exhausted():
                        budget_exhausted = True
                        break
                if budget_exhausted:
                    break
            if budget_exhausted:
                break

        # Phase 3: gates, public filings, knowledge.
        for project in scenario.projects:
            if not market.projects[project.id].alive:
                continue
            project_dir = project_dirs[project.id]
            verdict = gate_runner.evaluate(
                stage,
                gate_spec,
                project_dir,
                run_dir,
                scenario.root / "gates",
                extra={
                    "project": project.id,
                    "risk_profile": project.risk_profile,
                },
            )
            verdict.project = project.id
            world.add_verdict(verdict)
            _write_gate_verdict(run_dir, project.id, stage, verdict)
            market.projects[project.id].gate_scores.append(_gate_score(verdict))
            customer = _customer_score(project_dir)
            judgement = _judgement(project_dir)
            _write_public_filing(
                public_dir,
                project_dir,
                project.id,
                stage,
                verdict,
                customer,
                judgement,
                market,
                scenario.repo,
            )
            _write_knowledge(
                knowledge_dir,
                world,
                project.id,
                stage,
                verdict,
                customer,
                judgement,
            )
            gate_passed[project.id] = verdict.passed

        # Phase 4: market tick with capital agents.
        market.begin_tick()
        _write_market_public(public_dir, market)
        capital_orders = _run_capital_agents(
            scenario,
            world,
            ledger,
            stage,
            public_dir,
            agent_kind,
        )
        if world.total_budget_exhausted():
            budget_exhausted = True
            break
        errors = market.add_orders(capital_orders)
        if errors:
            world.log("market_order_errors", count=len(errors), errors=errors[:10])
        trades = market.clear()

        # Phase 5: funding rounds, only for projects that passed this gate.
        for project in scenario.projects:
            if gate_passed.get(project.id, False):
                amount = _funding_amount(scenario, stage)
                if amount > 0:
                    result = market.fund(project.id, stage, amount)
                    world.log("funding_round", **result)

        # Phase 6: burn, kill, snapshot.
        market.settle_tick(stage, gate_passed)
        world.market = market.as_dict()
        _write_market_public(public_dir, market)
        world.save()
        world.log(
            "market_tick",
            stage=stage,
            trades=len(trades),
            prices={
                project_id: round(project.price, 4)
                for project_id, project in market.projects.items()
            },
        )

    if budget_exhausted:
        world.status = "budget_exhausted"
        world.market = market.as_dict()
        world.log(
            "budget_exhausted",
            spent=round(world.total_spent_usd, 4),
            cap=world.total_budget_usd,
        )
        ledger.write_manifest(world)
        world.save()
        return run_dir

    winner = market.winner()
    world.winner = winner
    world.market = market.as_dict()
    if winner is None:
        world.status = "failed"
        world.log("competition_failed", reason="no surviving project")
    else:
        world.status = "awaiting_human"
        _write_pending_review(run_dir, world, winner)
        world.log("winner_selected", winner=winner)
    ledger.write_manifest(world)
    world.save()
    return run_dir


def _project_agents(
    scenario: Scenario,
    project_id: str,
    stage: str,
    *,
    judger: bool,
) -> list[AgentSpec]:
    agents = [
        spec
        for spec in scenario.agents
        if spec.side == "project"
        and spec.project == project_id
        and bool(spec.deliverables.get(stage))
    ]
    if judger:
        return [spec for spec in agents if spec.role_class == "judger"]
    return [spec for spec in agents if spec.role_class != "judger"]


def _run_agent(
    spec: AgentSpec,
    scenario: Scenario,
    world: World,
    ledger: Ledger,
    stage: str,
    workspace: Path,
    public_dir: Path | None,
    *,
    project_id: str | None,
    instructions: str = "",
    target_project: str | None = None,
    agent_kind: str = "stub",
) -> Action | None:
    if not world.can_spend(spec.id):
        world.log("agent_out_of_budget", agent=spec.id)
        return None
    observation = world.observe(
        spec.id,
        spec.deliverables.get(stage, []),
        workspace=workspace,
        public_dir=public_dir,
        target_project=target_project,
        instructions=instructions,
    )
    agent = build_p1_agent(
        spec,
        workspace,
        public_dir,
        scenario.runtime,
        agent_kind,
    )
    try:
        action = agent.act(observation)
    except Exception as exc:  # one bad agent should not kill the run
        action = Action(
            agent_id=spec.id,
            kind="error",
            summary=f"{type(exc).__name__}: {exc}",
            cost=0,
        )
    world.apply(action)
    _record_action_artifacts(
        action,
        workspace,
        world,
        ledger,
        stage,
        project_id=project_id,
    )
    return action


def _record_action_artifacts(
    action: Action,
    workspace: Path,
    world: World,
    ledger: Ledger,
    stage: str,
    *,
    project_id: str | None,
) -> None:
    for rel in action.artifacts:
        source = (workspace / rel).resolve()
        if not source.is_file():
            continue
        try:
            run_rel = source.relative_to(world.run_dir)
        except ValueError:
            world.log("artifact_outside_run", agent=action.agent_id, path=rel)
            continue
        try:
            artifact = ledger.record_artifact(
                stage,
                run_rel.as_posix(),
                action.agent_id,
                project=project_id,
            )
        except (FileNotFoundError, ValueError) as exc:
            world.log(
                "artifact_record_failed",
                agent=action.agent_id,
                path=rel,
                error=str(exc),
            )
            continue
        world.add_artifact(artifact)


def _copy_judgement(
    judger_workspace: Path,
    target_workspace: Path,
    scenario: Scenario,
    world: World,
    ledger: Ledger,
    stage: str,
    spec: AgentSpec,
    target_project: str,
) -> None:
    for filename in ("judgement.md", "judgement.json"):
        source = judger_workspace / filename
        if not source.is_file():
            continue
        destination = target_workspace / filename
        shutil.copy2(source, destination)
        run_rel = destination.resolve().relative_to(world.run_dir)
        artifact = ledger.record_artifact(
            stage,
            run_rel.as_posix(),
            spec.id,
            project=target_project,
        )
        world.add_artifact(artifact)


def _run_capital_agents(
    scenario: Scenario,
    world: World,
    ledger: Ledger,
    stage: str,
    public_dir: Path,
    agent_kind: str,
) -> list[dict[str, Any]]:
    specs = [
        spec
        for spec in scenario.agents
        if spec.side == "capital" and bool(spec.deliverables.get(stage))
    ]
    specs.sort(key=lambda spec: 0 if spec.role_class == "analyst" else 1)
    ran: list[AgentSpec] = []
    for spec in specs:
        workspace = world.run_dir / "capital" / spec.id
        workspace.mkdir(parents=True, exist_ok=True)
        action = _run_agent(
            spec,
            scenario,
            world,
            ledger,
            stage,
            workspace,
            public_dir,
            project_id=None,
            agent_kind=agent_kind,
        )
        if action is None:
            if world.total_budget_exhausted():
                break
            continue
        ran.append(spec)
        note = workspace / "research_note.md"
        if spec.role_class == "analyst" and note.is_file():
            research_dir = public_dir / "research"
            research_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(note, research_dir / f"{stage}.md")
        if world.total_budget_exhausted():
            break

    orders: list[dict[str, Any]] = []
    for spec in ran:
        for rel in spec.deliverables.get(stage, []):
            if not rel.startswith("orders_"):
                continue
            path = world.run_dir / "capital" / spec.id / rel
            if not path.is_file():
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                world.log("invalid_order_file", agent=spec.id, path=rel)
                continue
            if not isinstance(payload, list):
                world.log("invalid_order_payload", agent=spec.id, path=rel)
                continue
            for order in payload:
                if isinstance(order, dict):
                    order.setdefault("agent_id", spec.id)
                    orders.append(order)
    return orders


def _write_pre_gate_filing(
    public_dir: Path,
    project_dir: Path,
    project_id: str,
    stage: str,
    market: Market,
    baseline_repo: Path,
) -> None:
    target = public_dir / project_id
    target.mkdir(parents=True, exist_ok=True)
    customer = _customer_score(project_dir)
    diff = _code_diff(project_dir, baseline_repo)
    (target / f"{stage}_pre.diff").write_text(diff, encoding="utf-8")
    code = project_dir / "limiter.py"
    if code.is_file():
        shutil.copy2(code, target / "limiter.py")
    state = market.projects[project_id]
    filing = {
        "project": project_id,
        "stage": stage,
        "customer_score": customer,
        "price": round(state.price, 4),
        "market_cap": round(state.market_cap, 2),
        "summary": "Pre-gate public snapshot for cross-project review.",
        "diff_path": f"public/{project_id}/{stage}_pre.diff",
        "code_path": f"public/{project_id}/limiter.py",
    }
    (target / f"{stage}_pre.json").write_text(
        json.dumps(filing, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _write_public_filing(
    public_dir: Path,
    project_dir: Path,
    project_id: str,
    stage: str,
    verdict: Verdict,
    customer: float,
    judgement: dict[str, Any],
    market: Market,
    baseline_repo: Path,
) -> None:
    target = public_dir / project_id
    target.mkdir(parents=True, exist_ok=True)
    diff = _code_diff(project_dir, baseline_repo)
    (target / f"{stage}.diff").write_text(diff, encoding="utf-8")
    state = market.projects[project_id]
    metrics = dict(verdict.metrics)
    if "hidden_pass_rate" not in metrics:
        metrics["hidden_pass_rate"] = 1.0 if verdict.passed else 0.0
    if "quality" not in metrics:
        metrics["quality"] = 0.5
    risks = judgement.get("risks", []) if judgement else []
    red_risk = 0.8 if judgement.get("critical") else min(0.5, 0.2 * len(risks))
    filing = {
        "project": project_id,
        "stage": stage,
        "gate_passed": verdict.passed,
        "gate_reasons": verdict.reasons,
        "metrics": metrics,
        "customer_score": customer,
        "red_risk": red_risk,
        "judgement": judgement,
        "price": round(state.price, 4),
        "market_cap": round(state.market_cap, 2),
        "alive": state.alive,
        "diff_path": f"public/{project_id}/{stage}.diff",
        "summary": _filing_summary(project_id, stage, verdict, customer, judgement),
    }
    (target / f"{stage}.json").write_text(
        json.dumps(filing, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    state.last_filing = filing


def _write_market_public(public_dir: Path, market: Market) -> None:
    payload = {
        "tick": market.tick_index,
        "prices": {
            project_id: round(project.price, 4)
            for project_id, project in market.projects.items()
        },
        "market_caps": {
            project_id: round(project.market_cap, 2)
            for project_id, project in market.projects.items()
        },
        "alive": {
            project_id: project.alive
            for project_id, project in market.projects.items()
        },
        "latest_history": market.history[-1] if market.history else {},
    }
    (public_dir / "market.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _write_knowledge(
    knowledge_dir: Path,
    world: World,
    project_id: str,
    stage: str,
    verdict: Verdict,
    customer: float,
    judgement: dict[str, Any],
) -> None:
    entry = {
        "project": project_id,
        "stage": stage,
        "decision": "pass" if verdict.passed else "fail",
        "evidence": {
            "metrics": verdict.metrics,
            "customer_score": customer,
            "judgement": judgement,
        },
        "counterexample": judgement.get("risks", []) if judgement else [],
        "lesson": _lesson(stage, verdict, customer, judgement),
        "at": utc_now(),
    }
    target = knowledge_dir / project_id
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{stage}.json").write_text(
        json.dumps(entry, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    world.knowledge.append(entry)


def _load_lessons(knowledge_dir: Path, project_id: str) -> str:
    target = knowledge_dir / project_id
    if not target.is_dir():
        return ""
    lessons: list[str] = []
    for path in sorted(target.glob("*.json")):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        lesson = entry.get("lesson")
        if lesson:
            lessons.append(f"- {entry.get('stage')}: {lesson}")
    return "\n".join(lessons)


def _write_gate_verdict(
    run_dir: Path,
    project_id: str,
    stage: str,
    verdict: Verdict,
) -> None:
    path = run_dir / "gates" / project_id / f"{stage}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(verdict.__dict__, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _write_pending_review(run_dir: Path, world: World, winner: str) -> None:
    review_dir = run_dir / "review"
    review_dir.mkdir(parents=True, exist_ok=True)
    pending = {
        "run_id": world.run_id,
        "status": "awaiting_human",
        "winner": winner,
        "market": world.market,
        "projects": world.projects,
        "knowledge": world.knowledge,
        "artifacts": [artifact.__dict__ for artifact in world.artifacts],
        "instruction": (
            "Review the market outcome and evidence bundle, then run: "
            f"sfh review --run {run_dir} --approve|--reject"
        ),
    }
    (review_dir / "pending.json").write_text(
        json.dumps(pending, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _customer_score(project_dir: Path) -> float:
    path = project_dir / "customer.json"
    if not path.is_file():
        return 0.5
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return max(0.0, min(1.0, float(data.get("score", 0.5))))
    except (json.JSONDecodeError, TypeError, ValueError):
        return 0.5


def _judgement(project_dir: Path) -> dict[str, Any]:
    path = project_dir / "judgement.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _gate_score(verdict: Verdict) -> float:
    if "hidden_pass_rate" in verdict.metrics:
        return float(verdict.metrics["hidden_pass_rate"])
    return 1.0 if verdict.passed else 0.0


def _funding_amount(scenario: Scenario, stage: str) -> float:
    market = scenario.market
    if stage == "S0":
        return float(market.get("seed_raise", 2_000_000))
    if stage == "S1":
        return float(market.get("series_a_raise", 3_000_000))
    if stage == "S2":
        return float(market.get("series_b_raise", 5_000_000))
    return 0.0


def _code_diff(project_dir: Path, baseline_repo: Path) -> str:
    baseline = baseline_repo / "limiter.py"
    current = project_dir / "limiter.py"
    if not baseline.is_file() or not current.is_file():
        return ""
    before = baseline.read_text(encoding="utf-8").splitlines(keepends=True)
    after = current.read_text(encoding="utf-8").splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(
            before,
            after,
            fromfile="baseline/limiter.py",
            tofile=f"{project_dir.name}/limiter.py",
        )
    )


def _filing_summary(
    project_id: str,
    stage: str,
    verdict: Verdict,
    customer: float,
    judgement: dict[str, Any],
) -> str:
    state = "passed" if verdict.passed else "failed"
    score = judgement.get("score", "n/a") if judgement else "n/a"
    return (
        f"Project {project_id} {stage} gate {state}; "
        f"customer={customer:.2f}; judge={score}; reasons={verdict.reasons}"
    )


def _lesson(
    stage: str,
    verdict: Verdict,
    customer: float,
    judgement: dict[str, Any],
) -> str:
    if not verdict.passed:
        return "Hidden tests exposed a correctness gap; do not claim a fix without passing them."
    if stage == "S2":
        if customer >= 0.7:
            return "Low-churn fixes are easier to validate; keep the public API stable."
        return "Customer evidence is weak; validate the boundary behavior before the next round."
    return "Publish the gate evidence before asking for the next tranche."
