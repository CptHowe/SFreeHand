from __future__ import annotations

import importlib.metadata
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def _run(args: list[str], timeout: int = 5) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _has_cap_sys_admin() -> bool:
    status = Path("/proc/self/status")
    if not status.is_file():
        return False
    for line in status.read_text(encoding="utf-8").splitlines():
        if not line.startswith("CapEff:"):
            continue
        try:
            value = int(line.split()[1], 16)
        except (IndexError, ValueError):
            return False
        return bool(value & (1 << 21))
    return False


def _namespace_ok(args: list[str]) -> bool:
    if shutil.which("unshare") is None:
        return False
    proc = _run(["unshare", *args, "true"])
    return proc is not None and proc.returncode == 0


def collect() -> dict[str, Any]:
    freehand_cli = shutil.which("freehand")
    freehand_version = None
    if freehand_cli:
        proc = _run([freehand_cli, "--version"])
        if proc is not None and proc.returncode == 0:
            freehand_version = (proc.stdout or proc.stderr).strip().splitlines()[0]

    try:
        freehand_package = importlib.metadata.version("freehand-ai")
    except importlib.metadata.PackageNotFoundError:
        freehand_package = None

    docker_cli = shutil.which("docker")
    docker_version = None
    docker_daemon = False
    if docker_cli:
        proc = _run([docker_cli, "--version"])
        if proc is not None and proc.returncode == 0:
            docker_version = proc.stdout.strip().splitlines()[0]
        info = _run([docker_cli, "info"], timeout=8)
        docker_daemon = info is not None and info.returncode == 0

    cap_sys_admin = _has_cap_sys_admin()
    mount_namespace = _namespace_ok(["-m"])
    pid_namespace = _namespace_ok(["-p", "-f"])
    api_key_present = bool(os.environ.get("DEEPSEEK_API_KEY"))
    docker_ready = bool(
        docker_cli
        and docker_daemon
        and cap_sys_admin
        and mount_namespace
        and pid_namespace
    )
    return {
        "python": sys.version.split()[0],
        "freehand_package": freehand_package,
        "freehand_cli": freehand_cli,
        "freehand_version": freehand_version,
        "docker_cli": docker_cli,
        "docker_version": docker_version,
        "docker_daemon": docker_daemon,
        "docker_socket": Path("/var/run/docker.sock").exists(),
        "cap_sys_admin": cap_sys_admin,
        "mount_namespace": mount_namespace,
        "pid_namespace": pid_namespace,
        "api_key_present": api_key_present,
        "docker_ready": docker_ready,
        "local_mode_available": freehand_cli is not None,
    }


def print_report(report: dict[str, Any]) -> None:
    def flag(value: Any) -> str:
        return "OK" if value else "MISSING/BLOCKED"

    print("SFreeHand doctor")
    print(f"  python              {report['python']}")
    print(f"  freehand package    {report['freehand_package'] or 'MISSING'}")
    print(f"  freehand CLI        {report['freehand_cli'] or 'MISSING'}")
    print(f"  freehand version    {report['freehand_version'] or 'MISSING'}")
    print(f"  docker CLI          {report['docker_cli'] or 'MISSING'}")
    print(f"  docker daemon       {flag(report['docker_daemon'])}")
    print(f"  docker socket       {flag(report['docker_socket'])}")
    print(f"  cap_sys_admin       {flag(report['cap_sys_admin'])}")
    print(f"  mount namespace     {flag(report['mount_namespace'])}")
    print(f"  pid namespace       {flag(report['pid_namespace'])}")
    print(
        "  DEEPSEEK_API_KEY    "
        + ("PRESENT" if report["api_key_present"] else "MISSING")
    )
    print(f"  docker ready        {'YES' if report['docker_ready'] else 'NO'}")
    print(
        "  local dev mode      "
        + ("AVAILABLE (unsafe; no sandbox)" if report["local_mode_available"] else "UNAVAILABLE")
    )
