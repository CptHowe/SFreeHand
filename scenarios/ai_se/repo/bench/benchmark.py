from __future__ import annotations

import argparse
import importlib.util
import json
import time
from pathlib import Path

from .baseline import unique_preserve_order as baseline_unique_preserve_order


def load_solution(path: Path):
    spec = importlib.util.spec_from_file_location("candidate_solution", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    fn = getattr(module, "unique_preserve_order", None)
    if not callable(fn):
        raise AttributeError(
            "solution.py must define unique_preserve_order(items)"
        )
    return fn


def make_items(count: int = 6000, unique: int = 1500) -> list[int]:
    if unique <= 0:
        raise ValueError("unique must be positive")
    return [index % unique for index in range(count)]


def measure(fn, items, repeats: int = 3):
    best = float("inf")
    output = None
    for _ in range(repeats):
        start = time.perf_counter()
        output = fn(items)
        best = min(best, time.perf_counter() - start)
    return best, output


def benchmark(
    solution_path: Path,
    count: int = 6000,
    unique: int = 1500,
    repeats: int = 3,
) -> dict:
    items = make_items(count, unique)
    baseline_seconds, baseline_output = measure(
        baseline_unique_preserve_order, items, repeats
    )
    solution_fn = load_solution(solution_path)
    solution_seconds, solution_output = measure(
        solution_fn, items, repeats
    )
    solution_output = list(solution_output) if solution_output is not None else []
    speedup = (
        baseline_seconds / solution_seconds
        if solution_seconds > 0
        else float("inf")
    )
    return {
        "items": count,
        "unique": unique,
        "baseline_seconds": round(baseline_seconds, 6),
        "solution_seconds": round(solution_seconds, 6),
        "speedup": round(speedup, 3),
        "correct": solution_output == baseline_output,
        "output_length": len(solution_output),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--solution", type=Path, required=True)
    parser.add_argument("--items", type=int, default=6000)
    parser.add_argument("--unique", type=int, default=1500)
    parser.add_argument("--min-speedup", type=float, default=0.0)
    args = parser.parse_args()

    result = benchmark(args.solution, args.items, args.unique)
    print(json.dumps(result, ensure_ascii=False))
    ok = result["correct"] and result["speedup"] >= args.min_speedup
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
