from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from .models import Action, AgentSpec, Observation, Scenario


class StubAgent:
    """Deterministic agent used to prove the orchestration loop without an LLM."""

    def __init__(self, spec: AgentSpec, workspace: Path):
        self.spec = spec
        self.workspace = workspace

    def act(self, obs: Observation) -> Action:
        stage = obs.stage
        role = self.spec.role
        files: dict[str, str] = {}

        if stage == "S0" and role == "scientist":
            files = {
                "domain_map.md": (
                    "# Domain map\n\n"
                    "Baseline: order-preserving dedupe in `bench/baseline.py` "
                    "uses an O(n^2) list scan.\n"
                    "Gap: no tested O(n) implementation that preserves first-occurrence order.\n"
                ),
                "opportunity.md": (
                    "# Opportunity\n\n"
                    "A dict-based implementation can preserve first-occurrence order "
                    "while running in O(n).\n"
                    "Success: correctness on hashable values, speedup >= 2x, "
                    "and a reproducible benchmark.\n"
                ),
            }
        elif stage == "S1" and role == "scientist":
            files = {
                "hypothesis.md": (
                    "# Hypothesis\n\n"
                    "`dict.fromkeys(items)` preserves insertion order and deduplicates "
                    "in O(n).\n"
                    "Prediction: >= 2x speedup on 6,000 items with 1,500 unique values, "
                    "with the same output as the baseline.\n"
                ),
            }
        elif stage == "S2" and role == "engineer":
            files = {
                "solution.py": (
                    '"""Order-preserving dedupe candidate."""\n\n\n'
                    "def unique_preserve_order(items):\n"
                    "    return list(dict.fromkeys(items))\n"
                ),
                "poc.md": (
                    "# PoC\n\n"
                    "Replaced the nested list scan with `dict.fromkeys`, which preserves "
                    "first-occurrence order and deduplicates in O(n).\n"
                    "Run `python -m bench.benchmark --solution solution.py` for the measurement.\n"
                ),
                "evidence.json": json.dumps(
                    {
                        "claim": (
                            "dict.fromkeys is O(n) and preserves first-occurrence order "
                            "for hashable values"
                        ),
                        "baseline": "bench/baseline.py",
                        "method": "python -m bench.benchmark --solution solution.py",
                        "expected_speedup": 2.0,
                        "limitations": ["requires hashable items"],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
            }
        elif stage == "S2" and role == "red_team":
            files = {
                "red_team.md": (
                    "# Red team review\n\n"
                    "Checked empty input, all-duplicate input, mixed int/str input, "
                    "and order preservation.\n"
                    "The candidate relies on hashability; unhashable items are out of "
                    "scope for this P0 scenario.\n"
                    "No critical issue found.\n"
                ),
            }

        if not files:
            return Action(
                agent_id=self.spec.id,
                kind="noop",
                summary=f"no action for {stage}/{role}",
                cost=0,
            )

        for rel, content in files.items():
            target = self.workspace / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

        return Action(
            agent_id=self.spec.id,
            kind="write_artifacts",
            summary=f"wrote {len(files)} artifact(s) for {stage}",
            cost=1,
            artifacts=sorted(files),
        )


class FreeHandAgent:
    """Runs one FreeHand instance inside the run workspace."""

    def __init__(self, spec: AgentSpec, workspace: Path, runtime: dict[str, Any]):
        self.spec = spec
        self.workspace = workspace
        self.runtime = runtime

    def act(self, obs: Observation) -> Action:
        api_key_env = self.runtime.get("api_key_env", "DEEPSEEK_API_KEY")
        if not os.environ.get(api_key_env):
            return Action(
                agent_id=self.spec.id,
                kind="error",
                summary=f"{api_key_env} is not set; refusing to start FreeHand",
                cost=0,
            )

        prompt = self._prompt(obs)
        log_dir = self.workspace / ".sfh" / "logs" / obs.stage
        log_dir.mkdir(parents=True, exist_ok=True)
        stdout_path = log_dir / f"{self.spec.id}.stdout.jsonl"
        stderr_path = log_dir / f"{self.spec.id}.stderr.log"

        command = [
            str(self.runtime.get("command", "freehand")),
            "-p",
            prompt,
            "--json",
            "--provider",
            str(self.runtime.get("provider", "openai-chat")),
            "--api-base",
            str(self.runtime.get("api_base", "https://api.deepseek.com/v1")),
            "--api-key-env",
            api_key_env,
            "--model",
            str(self.runtime.get("model", "deepseek-chat")),
        ]
        timeout = int(self.runtime.get("timeout_seconds", 1800))
        try:
            proc = subprocess.run(
                command,
                cwd=self.workspace,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=os.environ.copy(),
            )
        except subprocess.TimeoutExpired:
            stdout_path.write_text("", encoding="utf-8")
            stderr_path.write_text(f"timeout after {timeout}s\n", encoding="utf-8")
            return Action(
                agent_id=self.spec.id,
                kind="error",
                summary=f"FreeHand timed out after {timeout}s",
                cost=1,
                payload={"stdout_log": str(stdout_path.relative_to(self.workspace))},
            )

        key = os.environ.get(api_key_env, "")
        stdout = _redact(proc.stdout or "", key)
        stderr = _redact(proc.stderr or "", key)
        stdout_path.write_text(stdout, encoding="utf-8")
        stderr_path.write_text(stderr, encoding="utf-8")

        artifacts = [
            rel
            for rel in obs.required_artifacts
            if (self.workspace / rel).is_file()
        ]
        summary = _final_text(stdout) or f"freehand exited with {proc.returncode}"
        return Action(
            agent_id=self.spec.id,
            kind="freehand_run",
            summary=summary[:500],
            cost=1,
            artifacts=artifacts,
            payload={
                "returncode": proc.returncode,
                "stdout_log": str(stdout_path.relative_to(self.workspace)),
                "stderr_log": str(stderr_path.relative_to(self.workspace)),
                "cost_usd": _extract_usd(stdout),
            },
        )

    def _prompt(self, obs: Observation) -> str:
        required = "\n".join(f"- {rel}" for rel in obs.required_artifacts)
        return f"""You are the {obs.role} in a simulated innovation cluster.
Goal: {obs.goal}
Stage: {obs.stage}
Workspace: {obs.workspace}
Budget: {obs.budget} credits.

Produce only these artifacts, relative to the workspace:
{required}

Use the shell to inspect the repository and run the existing tests or benchmark. Do not modify files outside the workspace. Do not claim results you did not run. End with a short summary of what you changed and the evidence.
"""


def build_agents(
    scenario: Scenario,
    workspace: Path,
    kind: str,
) -> list[StubAgent | FreeHandAgent]:
    agents: list[StubAgent | FreeHandAgent] = []
    for spec in scenario.agents:
        if kind == "freehand":
            agents.append(FreeHandAgent(spec, workspace, scenario.runtime))
        elif kind == "stub":
            agents.append(StubAgent(spec, workspace))
        else:
            raise ValueError(f"unknown agent kind: {kind}")
    return agents


def _redact(text: str, key: str) -> str:
    if key:
        text = text.replace(key, "[REDACTED]")
    return re.sub(r"sk-[A-Za-z0-9_-]{12,}", "[REDACTED]", text)


def _final_text(stdout: str) -> str:
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            return str(event.get("text") or event.get("summary") or "")
    return ""


def _extract_usd(stdout: str) -> float | None:
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        for key in ("cost_usd", "cost", "total_cost"):
            value = event.get(key)
            if isinstance(value, (int, float)):
                return float(value)
    return None
