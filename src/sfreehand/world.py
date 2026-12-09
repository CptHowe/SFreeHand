from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import Action, Artifact, Observation, Scenario, Verdict


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class World:
    def __init__(self, run_id: str, run_dir: Path, workspace: Path, scenario: Scenario):
        self.run_id = run_id
        self.run_dir = run_dir
        self.workspace = workspace.resolve()
        self.scenario = scenario
        self.created_at = utc_now()
        self.tick = 0
        self.stage: str | None = None
        self.status = "running"
        self.budgets = {agent.id: agent.budget for agent in scenario.agents}
        self.spent_usd = {agent.id: 0.0 for agent in scenario.agents}
        self.total_spent_usd = 0.0
        self.total_budget_usd = scenario.total_budget_usd
        self.artifacts: list[Artifact] = []
        self.verdicts: list[Verdict] = []
        self.events: list[dict[str, Any]] = []
        self.market: dict[str, Any] = {}
        self.knowledge: list[dict[str, Any]] = []
        self.projects: dict[str, Any] = {}
        self.winner: str | None = None

    def start_stage(self, stage: str) -> None:
        self.stage = stage
        self.tick = 0
        self.log("stage_started", stage=stage)

    def observe(
        self,
        agent_id: str,
        required_artifacts: list[str],
        *,
        workspace: Path | None = None,
        public_dir: Path | None = None,
        target_project: str | None = None,
        instructions: str = "",
    ) -> Observation:
        spec = next(agent for agent in self.scenario.agents if agent.id == agent_id)
        remaining_usd = 0.0
        if spec.budget_usd > 0:
            remaining_usd = max(0.0, spec.budget_usd - self.spent_usd.get(agent_id, 0.0))
        return Observation(
            run_id=self.run_id,
            stage=self.stage or "",
            tick=self.tick,
            agent_id=agent_id,
            role=spec.role,
            goal=spec.goal,
            workspace=(workspace or self.workspace).resolve(),
            run_dir=self.run_dir,
            budget=self.budgets.get(agent_id, 0),
            required_artifacts=required_artifacts,
            instructions=instructions,
            role_class=spec.role_class,
            side=spec.side,
            project=spec.project,
            model=spec.model,
            budget_usd=remaining_usd,
            public_dir=public_dir,
            target_project=target_project or spec.judges_project,
        )

    def total_budget_exhausted(self) -> bool:
        return (
            self.total_budget_usd > 0
            and self.total_spent_usd >= self.total_budget_usd
        )

    def agent_budget_exhausted(self, agent_id: str) -> bool:
        spec = next(agent for agent in self.scenario.agents if agent.id == agent_id)
        return (
            spec.budget_usd > 0
            and self.spent_usd.get(agent_id, 0.0) >= spec.budget_usd
        )

    def can_spend(self, agent_id: str) -> bool:
        return not self.total_budget_exhausted() and not self.agent_budget_exhausted(agent_id)

    def apply(self, action: Action) -> None:
        self.budgets[action.agent_id] = max(
            0, self.budgets.get(action.agent_id, 0) - action.cost
        )
        self.spent_usd[action.agent_id] = (
            self.spent_usd.get(action.agent_id, 0.0) + action.cost_usd
        )
        self.total_spent_usd += action.cost_usd
        self.log(
            "agent_action",
            agent=action.agent_id,
            kind=action.kind,
            summary=action.summary,
            cost=action.cost,
            cost_usd=round(action.cost_usd, 6),
            artifacts=action.artifacts,
            payload=action.payload,
        )

    def add_artifact(self, artifact: Artifact) -> None:
        self.artifacts = [a for a in self.artifacts if a.id != artifact.id]
        self.artifacts.append(artifact)
        self.log(
            "artifact_recorded",
            artifact=artifact.id,
            sha256=artifact.sha256,
            produced_by=artifact.produced_by,
        )

    def add_verdict(self, verdict: Verdict) -> None:
        self.verdicts.append(verdict)
        self.log(
            "gate_evaluated",
            project=verdict.project,
            stage=verdict.stage,
            passed=verdict.passed,
            reasons=verdict.reasons,
            metrics=verdict.metrics,
        )

    def log(self, event_type: str, **fields: Any) -> None:
        event = {
            "at": utc_now(),
            "tick": self.tick,
            "stage": self.stage,
            "type": event_type,
            **fields,
        }
        self.events.append(event)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        with (self.run_dir / "events.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "scenario": self.scenario.name,
            "domain": self.scenario.domain,
            "status": self.status,
            "stage": self.stage,
            "tick": self.tick,
            "budgets": self.budgets,
            "spent_usd": {key: round(value, 6) for key, value in self.spent_usd.items()},
            "total_spent_usd": round(self.total_spent_usd, 6),
            "total_budget_usd": self.total_budget_usd,
            "artifacts": [artifact.__dict__ for artifact in self.artifacts],
            "verdicts": [verdict.__dict__ for verdict in self.verdicts],
            "market": self.market,
            "knowledge": self.knowledge,
            "projects": self.projects,
            "winner": self.winner,
            "created_at": self.created_at,
            "updated_at": utc_now(),
        }

    def save(self) -> None:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "world.json").write_text(
            json.dumps(self.as_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


class Ledger:
    def __init__(self, run_dir: Path, workspace: Path):
        self.run_dir = run_dir
        self.workspace = workspace.resolve()
        self.root = run_dir / "ledger"
        self.artifacts_root = self.root / "artifacts"
        self.root.mkdir(parents=True, exist_ok=True)

    def record_artifact(
        self,
        stage: str,
        rel_path: str,
        produced_by: str,
        project: str | None = None,
    ) -> Artifact:
        rel = Path(rel_path)
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError(f"artifact path must stay inside the workspace: {rel_path}")
        source = (self.workspace / rel).resolve()
        try:
            source.relative_to(self.workspace)
        except ValueError as exc:
            raise ValueError(f"artifact escapes the workspace: {rel_path}") from exc
        if not source.is_file():
            raise FileNotFoundError(rel_path)

        destination = self.artifacts_root / (project or "_") / stage / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        artifact_id = f"{project}:{stage}:{rel.as_posix()}" if project else f"{stage}:{rel.as_posix()}"
        return Artifact(
            id=artifact_id,
            stage=stage,
            path=rel.as_posix(),
            sha256=sha256_file(source),
            produced_by=produced_by,
            size=source.stat().st_size,
            project=project or "",
        )

    def write_manifest(self, world: World) -> Path:
        manifest = {
            "version": 2,
            "run_id": world.run_id,
            "scenario": world.scenario.name,
            "domain": world.scenario.domain,
            "status": world.status,
            "artifacts": [artifact.__dict__ for artifact in world.artifacts],
            "verdicts": [verdict.__dict__ for verdict in world.verdicts],
            "total_spent_usd": round(world.total_spent_usd, 6),
            "market": world.market,
            "knowledge": world.knowledge,
            "winner": world.winner,
            "generated_at": utc_now(),
        }
        path = self.root / "manifest.json"
        path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return path


def load_run(run_dir: Path) -> dict[str, Any]:
    world_path = Path(run_dir).resolve() / "world.json"
    if not world_path.is_file():
        raise FileNotFoundError(world_path)
    return json.loads(world_path.read_text(encoding="utf-8"))
