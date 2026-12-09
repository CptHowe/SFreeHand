from __future__ import annotations

from pathlib import Path

from sfreehand.doctor import collect
from sfreehand.models import load_scenario
from sfreehand.orchestrator import apply_runtime_override

SCENARIO = (
    Path(__file__).resolve().parents[1]
    / "scenarios"
    / "ai_se_p1"
    / "scenario.yaml"
)


def test_runtime_override_switches_mode() -> None:
    scenario = load_scenario(SCENARIO)
    assert scenario.runtime["mode"] == "docker"

    apply_runtime_override(scenario, "local")
    assert scenario.runtime["mode"] == "local"

    apply_runtime_override(scenario, None)
    assert scenario.runtime["mode"] == "local"

    fresh = load_scenario(SCENARIO)
    apply_runtime_override(fresh, None)
    assert fresh.runtime["mode"] == "docker"


def test_doctor_report_has_expected_fields() -> None:
    report = collect()

    for key in (
        "python",
        "freehand_package",
        "freehand_cli",
        "freehand_version",
        "docker_cli",
        "docker_daemon",
        "docker_socket",
        "cap_sys_admin",
        "mount_namespace",
        "pid_namespace",
        "api_key_present",
        "docker_ready",
        "local_mode_available",
    ):
        assert key in report

    assert isinstance(report["docker_ready"], bool)
    assert isinstance(report["api_key_present"], bool)
    assert isinstance(report["local_mode_available"], bool)
