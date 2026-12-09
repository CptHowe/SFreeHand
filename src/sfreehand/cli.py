from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from .orchestrator import review_run, run_scenario
from .world import load_run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sfh",
        description="SFreeHand innovation cluster",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="run a scenario")
    run_parser.add_argument(
        "--scenario",
        type=Path,
        default=Path("scenarios/ai_se/scenario.yaml"),
    )
    run_parser.add_argument(
        "--agent",
        choices=["stub", "freehand"],
        default="stub",
        help="stub proves the loop without an LLM; freehand runs real agents",
    )
    run_parser.add_argument(
        "--runtime",
        choices=["scenario", "docker", "local"],
        default="scenario",
        help="override the scenario runtime mode",
    )
    run_parser.add_argument(
        "--allow-unsafe-local",
        action="store_true",
        help="required for --runtime local; FreeHand has no sandbox",
    )
    run_parser.add_argument("--run-root", type=Path, default=Path("runs"))

    status_parser = sub.add_parser("status", help="show a run")
    status_parser.add_argument("--run", type=Path, required=True)

    review_parser = sub.add_parser(
        "review",
        help="approve or reject a run awaiting human review",
    )
    review_parser.add_argument("--run", type=Path, required=True)
    group = review_parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--approve", action="store_true")
    group.add_argument("--reject", action="store_true")
    review_parser.add_argument("--note", default="")

    list_parser = sub.add_parser("list", help="list runs")
    list_parser.add_argument("--run-root", type=Path, default=Path("runs"))

    build_parser = sub.add_parser(
        "build-image",
        help="build the FreeHand Docker image used by P1",
    )
    build_parser.add_argument("--image", default="sfreehand-freehand:latest")
    build_parser.add_argument(
        "--dockerfile",
        type=Path,
        default=Path("docker/Dockerfile.freehand"),
    )

    sub.add_parser("doctor", help="check Docker, FreeHand, namespaces and API key")

    args = parser.parse_args(argv)

    if args.command == "run":
        if args.runtime == "local" and not args.allow_unsafe_local:
            print(
                "refusing --runtime local without --allow-unsafe-local: "
                "FreeHand has no sandbox and runs with your permissions"
            )
            return 1
        if args.runtime == "local":
            print(
                "WARNING: local mode is for development only; "
                "FreeHand can read the whole filesystem and network."
            )
        run_dir = run_scenario(
            args.scenario,
            args.agent,
            args.run_root,
            runtime_override=None if args.runtime == "scenario" else args.runtime,
        )
        world = load_run(run_dir)
        print(f"run: {run_dir}")
        print(f"status: {world['status']}")
        if world["status"] == "awaiting_human":
            print(f"review: sfh review --run {run_dir} --approve")
        return 0

    if args.command == "status":
        world = load_run(args.run)
        print(f"run: {world['run_id']}")
        print(f"scenario: {world['scenario']} ({world['domain']})")
        print(f"status: {world['status']}")
        print(f"stage: {world.get('stage')}  tick: {world.get('tick')}")
        print(f"artifacts: {len(world.get('artifacts', []))}")
        if world.get("total_budget_usd"):
            print(
                f"llm cost: ${world.get('total_spent_usd', 0.0):.2f} / "
                f"${world['total_budget_usd']:.2f}"
            )
            print(
                "agent spend: "
                + ", ".join(
                    f"{key}=${value:.2f}"
                    for key, value in world.get("spent_usd", {}).items()
                )
            )
        else:
            print(
                "budgets: "
                + ", ".join(
                    f"{key}={value}" for key, value in world.get("budgets", {}).items()
                )
            )
        if world.get("winner"):
            print(f"winner: {world['winner']}")
        if world.get("market"):
            for project_id, project in world["market"].get("projects", {}).items():
                print(
                    f"project {project_id}: price={project['price']} "
                    f"cap={project['market_cap']} alive={project['alive']} "
                    f"killed={project['killed_reason']}"
                )
        verdicts = world.get("verdicts", [])
        if verdicts:
            latest: dict[str, dict] = {}
            for verdict in verdicts:
                latest[verdict.get("project", "")] = verdict
            for project, verdict in latest.items():
                state = "PASS" if verdict["passed"] else "FAIL"
                print(
                    f"last gate {project or '-'}: {verdict['stage']} {state} "
                    f"{verdict.get('metrics', {})}"
                )
        if world["status"] == "awaiting_human":
            print(f"review: sfh review --run {args.run} --approve")
        return 0

    if args.command == "review":
        world = review_run(args.run, approve=args.approve, note=args.note)
        print(f"run: {args.run}")
        print(f"status: {world['status']}")
        if args.approve:
            print(f"certificate: {Path(args.run) / 'certificate.json'}")
        return 0

    if args.command == "doctor":
        from .doctor import collect, print_report

        print_report(collect())
        return 0

    if args.command == "build-image":
        if not args.dockerfile.is_file():
            print(f"dockerfile not found: {args.dockerfile}")
            return 1
        try:
            proc = subprocess.run(
                [
                    "docker",
                    "build",
                    "-t",
                    args.image,
                    "-f",
                    str(args.dockerfile),
                    ".",
                ]
            )
        except FileNotFoundError:
            print("docker is not installed")
            return 1
        return proc.returncode

    if args.command == "list":
        root = args.run_root
        if not root.is_dir():
            print("no runs")
            return 0
        for path in sorted(root.iterdir()):
            world_path = path / "world.json"
            if not world_path.is_file():
                continue
            world = json.loads(world_path.read_text(encoding="utf-8"))
            print(f"{path.name}\t{world.get('status')}\t{world.get('stage')}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
