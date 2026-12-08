from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from .models import GateSpec, Verdict


class GateRunner:
    def __init__(self, timeout_seconds: int = 900):
        self.timeout_seconds = timeout_seconds

    def evaluate(
        self,
        stage: str,
        spec: GateSpec,
        workspace: Path,
        run_dir: Path,
        gate_dir: Path,
        extra: dict[str, str] | None = None,
    ) -> Verdict:
        missing = [
            rel for rel in spec.required if not (workspace / rel).is_file()
        ]
        if missing:
            return Verdict(
                stage=stage,
                passed=False,
                reasons=[f"missing artifact: {rel}" for rel in missing],
            )

        if not spec.command:
            return Verdict(
                stage=stage,
                passed=True,
                reasons=["required artifacts present"],
            )

        command = spec.command.format(
            workspace=str(workspace),
            gate_dir=str(gate_dir),
            **(extra or {}),
        )
        try:
            proc = subprocess.run(
                command,
                cwd=workspace,
                shell=True,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
            )
        except subprocess.TimeoutExpired:
            return Verdict(
                stage=stage,
                passed=False,
                reasons=[f"gate command timed out after {self.timeout_seconds}s"],
            )

        output = (proc.stdout or "") + (proc.stderr or "")
        parsed = _last_json(proc.stdout or "")
        if parsed is None:
            return Verdict(
                stage=stage,
                passed=proc.returncode == 0,
                reasons=[] if proc.returncode == 0 else [f"gate command exited with {proc.returncode}"],
                output=output[-4000:],
            )

        reasons = [str(reason) for reason in parsed.get("reasons", [])]
        if proc.returncode != 0 and not reasons:
            reasons.append(f"gate command exited with {proc.returncode}")
        return Verdict(
            stage=stage,
            passed=bool(parsed.get("passed", proc.returncode == 0)),
            reasons=reasons,
            metrics=dict(parsed.get("metrics", {})),
            output=output[-4000:],
        )


def _last_json(text: str) -> dict[str, Any] | None:
    for line in reversed(text.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None
