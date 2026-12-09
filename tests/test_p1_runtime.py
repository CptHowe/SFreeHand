from __future__ import annotations

from pathlib import Path

from sfreehand.agents import FreeHandAgent
from sfreehand.models import AgentSpec, Observation


def _engineer_spec() -> AgentSpec:
    return AgentSpec(
        id="A_engineer",
        role="engineer",
        project="A",
        model="deepseek-chat",
        budget_usd=6.0,
        deliverables={"S2": ["limiter.py", "fix.md", "evidence.json"]},
    )


def _observation(tmp_path: Path) -> Observation:
    return Observation(
        run_id="run-1",
        stage="S2",
        tick=0,
        agent_id="A_engineer",
        role="engineer",
        goal="fix the limiter",
        workspace=tmp_path / "workspace",
        run_dir=tmp_path / "run",
        budget=10,
        required_artifacts=["limiter.py", "fix.md", "evidence.json"],
        model="deepseek-chat",
        budget_usd=6.0,
        public_dir=tmp_path / "public",
    )


def _runtime(**overrides) -> dict:
    runtime = {
        "mode": "docker",
        "dry_run": True,
        "image": "sfreehand-freehand:latest",
        "command": "freehand",
        "provider": "openai-chat",
        "api_base": "https://api.deepseek.com/v1",
        "api_key_env": "DEEPSEEK_API_KEY",
        "cpus": "1",
        "memory": "2g",
    }
    runtime.update(overrides)
    return runtime


def test_docker_dry_run_builds_sandboxed_command(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    public = tmp_path / "public"
    public.mkdir()

    agent = FreeHandAgent(_engineer_spec(), workspace, _runtime())
    action = agent.act(_observation(tmp_path))

    assert action.kind == "dry_run"
    command = action.payload["command"]

    assert command[:3] == ["docker", "run", "--rm"]
    assert f"{workspace}:/work" in command
    assert f"{public}:/public:ro" in command
    assert "FREEHAND_HOME=/freehand-home" in command
    assert "DEEPSEEK_API_KEY" in command
    assert "--user" in command
    assert command[command.index("--provider") + 1] == "openai-chat"
    assert command[command.index("--model") + 1] == "deepseek-chat"
    assert command[command.index("sfreehand-freehand:latest") + 1] == "freehand"
    assert not any(".ssh" in part or "docker.sock" in part for part in command)


def test_freehand_refuses_without_api_key(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    public = tmp_path / "public"
    public.mkdir()

    agent = FreeHandAgent(
        _engineer_spec(),
        workspace,
        _runtime(mode="local", dry_run=False),
    )
    action = agent.act(_observation(tmp_path))

    assert action.kind == "error"
    assert "DEEPSEEK_API_KEY" in action.summary
