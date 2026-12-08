from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class AgentSpec:
    id: str
    role: str
    goal: str = ""
    budget: int = 100
    permissions: list[str] = field(default_factory=list)
    deliverables: dict[str, list[str]] = field(default_factory=dict)
    side: str = "project"
    role_class: str = "builder"
    project: str | None = None
    model: str = "deepseek-chat"
    budget_usd: float = 0.0
    judges_project: str | None = None
    persona: str = ""


@dataclass
class ProjectSpec:
    id: str
    name: str
    risk_profile: str = "balanced"


@dataclass
class GateSpec:
    required: list[str] = field(default_factory=list)
    command: str | None = None
    human_check: bool = False


@dataclass
class Scenario:
    name: str
    domain: str
    seed: int
    max_ticks_per_stage: int
    stages: list[str]
    agents: list[AgentSpec]
    gates: dict[str, GateSpec]
    repo: Path
    runtime: dict[str, Any]
    human_sample_rate: float
    root: Path
    projects: list[ProjectSpec] = field(default_factory=list)
    total_budget_usd: float = 0.0
    market: dict[str, Any] = field(default_factory=dict)
    knowledge: dict[str, Any] = field(default_factory=dict)


@dataclass
class Observation:
    run_id: str
    stage: str
    tick: int
    agent_id: str
    role: str
    goal: str
    workspace: Path
    run_dir: Path
    budget: int
    required_artifacts: list[str]
    instructions: str = ""
    role_class: str = "builder"
    side: str = "project"
    project: str | None = None
    model: str = "deepseek-chat"
    budget_usd: float = 0.0
    public_dir: Path | None = None
    target_project: str | None = None


@dataclass
class Action:
    agent_id: str
    kind: str
    summary: str
    cost: int = 0
    cost_usd: float = 0.0
    artifacts: list[str] = field(default_factory=list)
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class Artifact:
    id: str
    stage: str
    path: str
    sha256: str
    produced_by: str
    size: int = 0
    project: str = ""


@dataclass
class Verdict:
    stage: str
    passed: bool
    reasons: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    output: str = ""
    project: str = ""


def load_scenario(path: Path) -> Scenario:
    path = path.resolve()
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    base = path.parent
    agents = [AgentSpec(**item) for item in data["agents"]]
    gates = {stage: GateSpec(**spec) for stage, spec in data["gates"].items()}
    projects = [ProjectSpec(**item) for item in data.get("projects", [])]
    human = data.get("human_check", {})
    return Scenario(
        name=data["name"],
        domain=data["domain"],
        seed=int(data.get("seed", 0)),
        max_ticks_per_stage=int(data.get("max_ticks_per_stage", 4)),
        stages=list(data["stages"]),
        agents=agents,
        gates=gates,
        repo=(base / data.get("repo", "repo")).resolve(),
        runtime=dict(data.get("runtime", {})),
        human_sample_rate=float(human.get("sample_rate", 0.1)),
        root=base,
        projects=projects,
        total_budget_usd=float(data.get("total_budget_usd", 0.0)),
        market=dict(data.get("market", {})),
        knowledge=dict(data.get("knowledge", {})),
    )
