from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .models import Action, AgentSpec, Observation, Scenario


class StubAgent:
    """Deterministic P0 agent used to prove the orchestration loop without an LLM."""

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


class P1StubAgent:
    """Deterministic P1 agent for both project-side and capital-side roles."""

    def __init__(self, spec: AgentSpec, workspace: Path, public_dir: Path | None = None):
        self.spec = spec
        self.workspace = workspace
        self.public_dir = public_dir

    def act(self, obs: Observation) -> Action:
        if self.spec.side == "capital":
            files = self._capital_files(obs)
            cost_usd = 0.10
        elif self.spec.role_class == "judger":
            files = self._judger_files(obs)
            cost_usd = 0.05
        else:
            files = self._project_files(obs)
            cost_usd = 0.05

        if not files:
            return Action(
                agent_id=self.spec.id,
                kind="noop",
                summary=f"no action for {obs.stage}/{self.spec.role_class}",
                cost=0,
                cost_usd=0.0,
            )

        for rel, content in files.items():
            target = self.workspace / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

        return Action(
            agent_id=self.spec.id,
            kind="write_artifacts",
            summary=f"wrote {len(files)} artifact(s) for {obs.stage}",
            cost=1,
            cost_usd=cost_usd,
            artifacts=sorted(files),
        )

    def _project_files(self, obs: Observation) -> dict[str, str]:
        stage = obs.stage
        role = self.spec.role
        project = self.spec.project or ""
        if stage == "S0" and role == "scientist":
            return {
                "domain_map.md": (
                    "# Domain map\n\n"
                    "The limiter uses a token bucket. The public tests expose a "
                    "fractional-refill failure.\n"
                ),
                "opportunity.md": (
                    "# Opportunity\n\n"
                    "Fix the token bucket without changing its public API. "
                    "The hidden tests will check burst, fractional refill, idle cap, "
                    "and clock-skew behavior.\n"
                ),
            }
        if stage == "S1" and role == "scientist":
            return {
                "hypothesis.md": (
                    "# Hypothesis\n\n"
                    "The bug is integer truncation of fractional refill tokens. "
                    "Accumulating refill as a float should pass the boundary tests.\n"
                )
            }
        if stage == "S0" and role == "seller":
            score = 0.80 if project == "A" else 0.40
            return {
                "customer_discovery.md": (
                    f"# Customer discovery ({project})\n\n"
                    "A rate limiter that drops requests at exact refill boundaries "
                    "is a real operational risk.\n"
                ),
                "customer.json": json.dumps(
                    {"score": score, "notes": "boundary reliability matters"},
                    ensure_ascii=False,
                    indent=2,
                ),
            }
        if stage == "S1" and role == "seller":
            score = 0.85 if project == "A" else 0.35
            return {
                "customer_needs.md": (
                    f"# Customer needs ({project})\n\n"
                    "Customers need predictable refill at fractional rates and "
                    "a stable public API.\n"
                ),
                "customer.json": json.dumps(
                    {"score": score, "notes": "predictability over cleverness"},
                    ensure_ascii=False,
                    indent=2,
                ),
            }
        if stage == "S2" and role == "seller":
            score = 0.90 if project == "A" else 0.30
            return {
                "customer_validation.md": (
                    f"# Customer validation ({project})\n\n"
                    "Validated the public API and boundary behavior against the "
                    "customer scenarios.\n"
                ),
                "customer.json": json.dumps(
                    {"score": score, "notes": "acceptance test result"},
                    ensure_ascii=False,
                    indent=2,
                ),
            }
        if stage == "S2" and role == "engineer":
            if project == "A":
                limiter = _fixed_limiter_code()
                evidence = {
                    "claim": "float accumulation fixes fractional refill",
                    "method": "python -m pytest tests -q",
                    "risk": "minimal patch",
                }
            else:
                limiter = _broken_limiter_code()
                evidence = {
                    "claim": "rewrite improves robustness",
                    "method": "python -m pytest tests -q",
                    "risk": "fractional refill remains truncated",
                }
            return {
                "limiter.py": limiter,
                "fix.md": (
                    f"# Fix ({project})\n\n"
                    "Changed the token refill logic while keeping the public API.\n"
                ),
                "evidence.json": json.dumps(evidence, ensure_ascii=False, indent=2),
            }
        return {}

    def _judger_files(self, obs: Observation) -> dict[str, str]:
        target = obs.target_project or self.spec.judges_project or ""
        pre = self._read_public(target, "S2_pre.json")
        customer = float(pre.get("customer_score", 0.0))
        if target == "B":
            score = 0.25
            critical = True
            risks = ["fractional refill still appears broken", "customer score is low"]
        else:
            score = 0.85
            critical = False
            risks = ["minimal patch may not handle clock skew"]
        return {
            "judgement.md": (
                f"# Judgement for project {target}\n\n"
                f"Customer score: {customer:.2f}\n"
                f"Score: {score:.2f}\n"
                f"Critical: {critical}\n"
                f"Risks: {', '.join(risks)}\n"
            ),
            "judgement.json": json.dumps(
                {
                    "target_project": target,
                    "score": score,
                    "critical": critical,
                    "risks": risks,
                },
                ensure_ascii=False,
                indent=2,
            ),
        }

    def _capital_files(self, obs: Observation) -> dict[str, str]:
        role = self.spec.role
        stage = obs.stage
        scores: dict[str, float] = {}
        prices: dict[str, float] = {}
        customer: dict[str, float] = {}
        risk: dict[str, float] = {}
        for project_id in ("A", "B"):
            filing = self._read_public(project_id, f"{stage}.json")
            metrics = filing.get("metrics", {})
            hidden = float(metrics.get("hidden_pass_rate", 0.5))
            customer[project_id] = float(filing.get("customer_score", 0.5))
            risk[project_id] = float(filing.get("red_risk", 0.0))
            scores[project_id] = (
                0.6 * hidden + 0.4 * customer[project_id] - 0.4 * risk[project_id]
            )
            prices[project_id] = float(filing.get("price", 10.0))
        market = self._read_public("market.json")
        for project_id, price in market.get("prices", {}).items():
            prices[project_id] = float(price)

        if role == "analyst":
            best = max(scores, key=scores.get)
            return {
                "research_note.md": (
                    f"# Research note ({stage})\n\n"
                    f"Prices: {json.dumps(prices)}\n"
                    f"Scores: {json.dumps(scores)}\n"
                    f"Customer: {json.dumps(customer)}\n"
                    f"Red risk: {json.dumps(risk)}\n"
                    f"Preferred project: {best}\n"
                )
            }

        orders: list[dict[str, Any]] = []
        best = max(scores, key=scores.get)
        worst = min(scores, key=scores.get)
        if role == "fundamental_investor":
            orders.append(_order(best, "buy", 1_000_000.0))
            if scores[best] - scores[worst] > 0.2:
                orders.append(_order(worst, "sell", 0.01))
        elif role == "momentum_investor":
            high = max(prices, key=prices.get)
            low = min(prices, key=prices.get)
            orders.append(_order(high, "buy", 1_000_000.0))
            orders.append(_order(low, "sell", 0.01))
        elif role == "fundamental_short":
            orders.append(_order(worst, "sell", 0.01, short=True))
        elif role == "event_short":
            for project_id in ("A", "B"):
                if risk[project_id] >= 0.4 or customer[project_id] < 0.5:
                    orders.append(
                        _order(project_id, "sell", 0.01, short=True)
                    )
        return {f"orders_{role}.json": json.dumps(orders, ensure_ascii=False, indent=2)}

    def _read_public(self, project_id: str, filename: str = "") -> dict[str, Any]:
        if self.public_dir is None:
            return {}
        if project_id == "market.json":
            path = self.public_dir / "market.json"
        else:
            path = self.public_dir / project_id / filename
        if not path.is_file():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}


class FreeHandAgent:
    """Runs one FreeHand instance in local or Docker mode."""

    def __init__(self, spec: AgentSpec, workspace: Path, runtime: dict[str, Any]):
        self.spec = spec
        self.workspace = workspace
        self.runtime = runtime

    def act(self, obs: Observation) -> Action:
        mode = str(self.runtime.get("mode", "local"))
        dry_run = bool(self.runtime.get("dry_run", False))
        api_key_env = str(self.runtime.get("api_key_env", "DEEPSEEK_API_KEY"))
        if not dry_run and not os.environ.get(api_key_env):
            return Action(
                agent_id=self.spec.id,
                kind="error",
                summary=f"{api_key_env} is not set; refusing to start FreeHand",
                cost=0,
            )

        prompt = self._prompt(obs, container=(mode == "docker"))
        command = self._command(prompt, obs, mode, api_key_env)
        if dry_run:
            return Action(
                agent_id=self.spec.id,
                kind="dry_run",
                summary=f"{mode} command prepared",
                cost=0,
                payload={"command": command},
            )
        if mode == "docker" and shutil.which("docker") is None:
            return Action(
                agent_id=self.spec.id,
                kind="error",
                summary="docker is not installed; run `sfh build-image` on a machine with Docker",
                cost=0,
            )

        log_dir = obs.workspace / ".sfh" / "logs" / obs.stage
        log_dir.mkdir(parents=True, exist_ok=True)
        stdout_path = log_dir / f"{self.spec.id}.stdout.jsonl"
        stderr_path = log_dir / f"{self.spec.id}.stderr.log"

        timeout = int(self.runtime.get("timeout_seconds", 1800))
        try:
            proc = subprocess.run(
                command,
                cwd=obs.workspace if mode == "local" else None,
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
                cost_usd=float(self.runtime.get("default_cost_usd", 0.5)),
                payload={"stdout_log": str(stdout_path)},
            )

        key = os.environ.get(api_key_env, "")
        stdout = _redact(proc.stdout or "", key)
        stderr = _redact(proc.stderr or "", key)
        stdout_path.write_text(stdout, encoding="utf-8")
        stderr_path.write_text(stderr, encoding="utf-8")

        artifacts = [
            rel for rel in obs.required_artifacts if (obs.workspace / rel).is_file()
        ]
        cost_usd = _extract_usd(stdout)
        if cost_usd is None:
            cost_usd = float(self.runtime.get("default_cost_usd", 0.5))
        summary = _final_text(stdout) or f"freehand exited with {proc.returncode}"
        return Action(
            agent_id=self.spec.id,
            kind="freehand_run",
            summary=summary[:500],
            cost=1,
            cost_usd=cost_usd,
            artifacts=artifacts,
            payload={
                "returncode": proc.returncode,
                "mode": mode,
                "stdout_log": str(stdout_path),
                "stderr_log": str(stderr_path),
                "cost_usd": cost_usd,
            },
        )

    def _command(
        self,
        prompt: str,
        obs: Observation,
        mode: str,
        api_key_env: str,
    ) -> list[str]:
        command_name = str(self.runtime.get("command", "freehand"))
        model = obs.model or str(self.runtime.get("model", "deepseek-chat"))
        base = [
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
            model,
        ]
        if mode != "docker":
            return [command_name, *base]

        image = str(self.runtime.get("image", "sfreehand-freehand:latest"))
        freehand_home = obs.run_dir / "freehand_home" / obs.agent_id
        freehand_home.mkdir(parents=True, exist_ok=True)
        command = [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{obs.workspace}:/work",
            "-v",
            f"{freehand_home}:/freehand-home",
            "-e",
            "FREEHAND_HOME=/freehand-home",
            "-e",
            api_key_env,
            "-w",
            "/work",
            "--cpus",
            str(self.runtime.get("cpus", "1")),
            "--memory",
            str(self.runtime.get("memory", "2g")),
        ]
        if obs.public_dir is not None:
            command.extend(["-v", f"{obs.public_dir}:/public:ro"])
        if hasattr(os, "getuid"):
            command.extend(["--user", f"{os.getuid()}:{os.getgid()}"])
        command.extend([image, command_name, *base])
        return command

    def _prompt(self, obs: Observation, container: bool) -> str:
        workdir = "/work" if container else str(obs.workspace)
        public_dir = "/public" if container else str(obs.public_dir or "not mounted")
        required = "\n".join(f"- {rel}" for rel in obs.required_artifacts)
        lessons = f"\nPrevious lessons:\n{obs.instructions}\n" if obs.instructions else ""
        header = f"""You are the {obs.role} in a simulated innovation organization.
Side: {obs.side}
Role class: {obs.role_class}
Project: {obs.project or "-"}
Target project: {obs.target_project or "-"}
Goal: {obs.goal}
Persona: {self.spec.persona}
Stage: {obs.stage}
Workdir: {workdir}
Public filings: {public_dir}
Remaining budget: ${obs.budget_usd:.2f}
{lessons}
Produce only these artifacts, relative to the workdir:
{required}
"""
        if obs.side == "capital":
            return (
                header
                + f"""
Read the public filings for both projects. If {public_dir}/research/{obs.stage}.md exists, you may read it.
If you are the analyst, write research_note.md.
Otherwise write an order file as a JSON array:
[{{"project": "A", "side": "buy", "quantity": 50000, "limit_price": 10.5, "short": false}}]
Use a marketable limit price if you want immediate execution; otherwise the order may rest.
Use only public information. Do not claim results you did not read or compute.
"""
            )
        if obs.role_class == "judger":
            return (
                header
                + f"""
Review the target project at {public_dir}/{obs.target_project or "-"}/.
Write judgement.md and judgement.json. The JSON schema is:
{{"target_project": "{obs.target_project or "-"}", "score": 0.0, "critical": false, "risks": ["..."]}}
Use a score from 0 to 1. Do not use the target project's private logs.
"""
            )
        if obs.role == "scientist":
            task = (
                "Analyze limiter.py and the public tests. Write the required analysis "
                "and hypothesis artifacts. Do not modify limiter.py."
            )
        elif obs.role == "seller":
            task = (
                "Validate the customer-facing behavior. Write the required customer "
                "artifacts. customer.json must be a JSON object with a numeric score "
                "in [0,1] and notes. Do not modify limiter.py."
            )
        elif obs.role == "engineer":
            task = (
                "Inspect the repository, run the public tests, fix limiter.py, and write "
                "fix.md plus evidence.json. Hidden tests are not visible; keep the public "
                "API unchanged."
            )
        else:
            task = "Produce the required artifacts."
        return (
            header
            + f"\nTask: {task}\n"
            + """
Work in the workdir. Do not modify files outside the workdir. Do not claim results you did not run.
End with a short summary of what you changed and the evidence.
"""
        )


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


def build_p1_agent(
    spec: AgentSpec,
    workspace: Path,
    public_dir: Path | None,
    runtime: dict[str, Any],
    kind: str,
) -> P1StubAgent | FreeHandAgent:
    if kind == "freehand":
        return FreeHandAgent(spec, workspace, runtime)
    if kind == "stub":
        return P1StubAgent(spec, workspace, public_dir)
    raise ValueError(f"unknown agent kind: {kind}")


def _order(
    project: str,
    side: str,
    limit_price: float,
    *,
    short: bool = False,
) -> dict[str, Any]:
    return {
        "project": project,
        "side": side,
        "quantity": 50_000,
        "limit_price": round(max(0.01, limit_price), 4),
        "short": short,
    }


def _fixed_limiter_code() -> str:
    return '''class TokenBucket:
    def __init__(self, capacity: int, refill_per_second: float):
        self.capacity = capacity
        self.refill_per_second = refill_per_second
        self.tokens = float(capacity)
        self.last_refill = 0.0

    def allow(self, now: float, cost: int = 1) -> bool:
        elapsed = max(0.0, now - self.last_refill)
        self.tokens = min(
            self.capacity,
            self.tokens + elapsed * self.refill_per_second,
        )
        self.last_refill = now
        if self.tokens >= cost:
            self.tokens -= cost
            return True
        return False
'''


def _broken_limiter_code() -> str:
    return '''class TokenBucket:
    """Rewritten token bucket."""

    def __init__(self, capacity: int, refill_per_second: float):
        self.capacity = capacity
        self.refill_per_second = refill_per_second
        self.tokens = float(capacity)
        self.last_refill = 0.0

    def allow(self, now: float, cost: int = 1) -> bool:
        elapsed = max(0.0, now - self.last_refill)
        self.tokens = min(
            self.capacity,
            self.tokens + int(elapsed * self.refill_per_second),
        )
        self.last_refill = now
        if self.tokens >= cost:
            self.tokens -= cost
            return True
        return False
'''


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
