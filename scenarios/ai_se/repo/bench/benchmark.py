from __future__ import annotations

import argparse
import importlib.util
import json
import random
import time
from pathlib import Path
from typing import Callable

from .baseline import unique_preserve_order as baseline


def load_solution(path: Path) -> Callable:
    spec = importlib.util.spec_from_file_location("candidate_solution", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.unique_preserve_order


def make_input(seed: int, size: int, unique: int) -> list[int]:
    rng = random.Random(seed)
    pool = list(range(unique))
    return [rng.choice(pool) for _ in range(size)]


def measure(fn: Callable, items: list[int]) -> tuple[float, list[int]]:
    start = time.perf_counter()
    result = fn(items)
    elapsed = time.perf_counter() - start
    return elapsed, result


def evaluate(
    solution_path: Path,
    seed: int = 42,
    size: int = 6000,
    unique: int = 1500,
) -> dict:
    candidate = load_solution(solution_path)
    items = make_input(seed, size, unique)

    checks = {
        "empty": candidate([]) == baseline([]),
        "duplicates": candidate([1, 2, 1, 3, 2]) == baseline([1, 2, 1, 3, 2]),
        "strings": candidate(["a", "b", "a", "c"]) == baseline(["a", "b", "a", "c"]),
        "large": candidate(items) == baseline(items),
    }

    baseline_seconds, _ = measure(baseline, items)
    solution_seconds, _ = measure(candidate, items)
    speedup = baseline_seconds / max(solution_seconds, 1e-9)

    reasons = []
    if not all(checks.values()):
        failed = ", ".join(name for name, ok in checks.items() if not ok)
        reasons.append(f"correctness check failed: {failed}")
    if speedup < 2.0:
        reasons.append(f"speedup {speedup:.2f}x is below 2.0x")

    return {
        "passed": not reasons,
        "reasons": reasons,
        "metrics": {
            "speedup": round(speedup, 2),
            "baseline_seconds": round(baseline_seconds, 6),
            "solution_seconds": round(solution_seconds, 6),
            "size": size,
            "unique": unique,
            "checks": checks,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--solution", type=Path, default=Path("solution.py"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--size", type=int, default=6000)
    parser.add_argument("--unique", type=int, default=1500)
    args = parser.parse_args()
    result = evaluate(args.solution, args.seed, args.size, args.unique)
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
