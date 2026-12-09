from __future__ import annotations

import argparse
import difflib
import importlib.util
import json
from pathlib import Path

from hidden_tests import HIDDEN_TESTS


def load_token_bucket(path: Path):
    spec = importlib.util.spec_from_file_location("candidate_limiter", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.TokenBucket


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--risk-profile", default="balanced")
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    risk_profile = args.risk_profile

    try:
        token_bucket = load_token_bucket(workspace / "limiter.py")
    except Exception as exc:
        print(
            json.dumps(
                {
                    "passed": False,
                    "reasons": [f"cannot import limiter.py: {type(exc).__name__}: {exc}"],
                    "metrics": {},
                },
                ensure_ascii=False,
            )
        )
        raise SystemExit(1)

    results: list[dict[str, object]] = []
    for name, test in HIDDEN_TESTS:
        try:
            test(token_bucket)
            results.append({"name": name, "passed": True})
        except Exception as exc:
            results.append(
                {
                    "name": name,
                    "passed": False,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    passed_count = sum(1 for result in results if result["passed"])
    total = len(results)
    pass_rate = passed_count / total if total else 0.0

    baseline = (Path(__file__).parent / "baseline_limiter.py").read_text(encoding="utf-8")
    current = (workspace / "limiter.py").read_text(encoding="utf-8")
    diff = list(
        difflib.unified_diff(
            baseline.splitlines(),
            current.splitlines(),
            lineterm="",
        )
    )
    loc_changed = sum(
        1
        for line in diff
        if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
    )
    quality = max(0.0, 1.0 - min(1.0, loc_changed / 80.0))

    reasons: list[str] = []
    if pass_rate < 1.0:
        failed = [str(result["name"]) for result in results if not result["passed"]]
        reasons.append(f"hidden tests: {passed_count}/{total} passed; failed: {failed}")
    if risk_profile == "low" and loc_changed > 25:
        reasons.append("low-risk project changed too many lines")

    metrics = {
        "hidden_pass_rate": round(pass_rate, 4),
        "hidden_tests_passed": passed_count,
        "hidden_tests_total": total,
        "loc_changed": loc_changed,
        "quality": round(quality, 4),
        "risk_profile": risk_profile,
        "hidden_results": results,
    }
    print(
        json.dumps(
            {
                "passed": not reasons,
                "reasons": reasons,
                "metrics": metrics,
            },
            ensure_ascii=False,
        )
    )
    raise SystemExit(0 if not reasons else 1)


if __name__ == "__main__":
    main()
