from __future__ import annotations

from pathlib import Path

from sfreehand.agents import FreeHandAgent
from sfreehand.models import AgentSpec, Observation


def test_docker_command_is_isolated(tmp_path):
    workspace = tmp_path / "capital" / "capital_x"
    workspace.mkdir(parents=True)
    public_dir = tmp_path / "public"
    public_dir.mkdir()
    runtime = {
        "mode": "docker",
        "dry_run": True,
        "image": "sfreehand-freehand:latest",
        "api_key_env": "DEEPSEEK_API_KEY",
        "provider": "openai-chat",
        "api_base": "https://api.deepseek.com/v1",
        "timeout_seconds": 10,
        "default_cost_usd": 0.5,
    }
    spec = AgentSpec(
        id="capital_x",
        role="fundamental_investor",
        goal="price projects",
        side="capital",
        role_class="investor",
        model="deepseek-chat",
        budget_usd=5,
    )
    agent = FreeHandAgent(spec, workspace, runtime)
    observation = Observation(
        run_id="test",
        stage="S1",
        tick=0,
        agent_id="capital_x",
        role="fundamental_investor",
        goal="price projects",
        workspace=workspace,
        run_dir=tmp_path,
        budget=100,
        required_artifacts=["orders_fundamental_investor.json"],
        side="capital",
        role_class="investor",
        model="deepseek-chat",
        budget_usd=5,
        public_dir=public_dir,
    )
    action = agent.act(observation)
    assert action.kind == "dry_run"
    command = action.payload["command"]
    assert command[0] == "docker"
    assert command[1] == "run"
    assert "--rm" in command
    assert "--user" in command
    assert f"{workspace}:/work" in command
    assert f"{public_dir}:/public:ro" in command
    assert "-e" in command
    assert "DEEPSEEK_API_KEY" in command
    assert "--api-key-env" in command
    assert "--model" in command
    assert "sfreehand-freehand:latest" in command
    joined = " ".join(str(part) for part in command)
    assert ".ssh" not in joined
    assert "docker.sock" not in joined
    assert str(Path.home()) not in joined.replace(str(tmp_path), "")
