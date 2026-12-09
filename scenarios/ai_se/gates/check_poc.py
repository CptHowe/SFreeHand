from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REQUIRED_SPEEDUP = 2.0
DEFAULT_ITEMS = 6000
DEFAULT_UNIQUE = 1500


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_integrity(workspace: Path, checksum_file: Path) -> list[str]:
    if not checksum_file.is_file():
        return []
    problems: list[str] = []
    for line in checksum_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        expected, _, rel = line.partition("  ")
        target = workspace / rel
        if not target.is_file():
            problems.append(f"missing benchmark file: {rel}")
            continue
        if sha256_file(target) != expected:
            problems.append(f"benchmark file was modified: {rel}")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--min-speedup", type=float, default=REQUIRED_SPEEDUP)
    parser.add_argument("--items", type=int, default=DEFAULT_ITEMS)
    parser.add_argument("--unique", type=int, default=DEFAULT_UNIQUE)
    args = parser.parse_args()

    workspace = args.workspace.resolve()
    gate_dir = Path(__file__).resolve().parent
    reasons: list[str] = list(
        check_integrity(workspace, gate_dir / "bench.sha256")
    )
    metrics: dict[str, object] = {}

    try:
        sys.path.insert(0, str(workspace))
        from bench.benchmark import benchmark

        result = benchmark(
            workspace / "solution.py", args.items, args.unique
        )
    except Exception as exc:
        print(
            json.dumps(
                {
                    "passed": False,
                    "reasons": [
                        *reasons,
                        f"benchmark failed: {type(exc).__name__}: {exc}",
                    ],
                    "metrics": metrics,
                },
                ensure_ascii=False,
            )
        )
        raise SystemExit(1)

    metrics.update(result)
    if not result.get("correct"):
        reasons.append("solution output differs from the baseline")
    speedup = float(result.get("speedup", 0.0))
    if speedup < args.min_speedup:
        reasons.append(
            f"speedup {speedup:.2f}x is below the required "
            f"{args.min_speedup:.2f}x"
        )

    print(
        json.dumps(
            {"passed": not reasons, "reasons": reasons, "metrics": metrics},
            ensure_ascii=False,
        )
    )
    raise SystemExit(0 if not reasons else 1)


if __name__ == "__main__":
    main()
