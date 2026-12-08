from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    workspace = args.workspace.resolve()

    reasons: list[str] = []

    integrity_file = Path(__file__).parent / "bench.sha256"
    for line in integrity_file.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        expected, rel = line.split(maxsplit=1)
        target = workspace / rel.strip()
        if not target.is_file() or sha256(target) != expected:
            reasons.append(f"{rel.strip()} was modified; integrity check failed")

    poc_path = workspace / "poc.md"
    if not poc_path.is_file() or not poc_path.read_text(encoding="utf-8").strip():
        reasons.append("poc.md is empty")

    evidence_path = workspace / "evidence.json"
    try:
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        evidence = {}
        reasons.append("evidence.json is missing or invalid")
    if not isinstance(evidence, dict):
        evidence = {}
        reasons.append("evidence.json must be a JSON object")
    for key in ("claim", "method"):
        if not evidence.get(key):
            reasons.append(f"evidence.json is missing {key}")

    if reasons:
        print(json.dumps({"passed": False, "reasons": reasons, "metrics": {}}, ensure_ascii=False))
        raise SystemExit(1)

    sys.path.insert(0, str(workspace))
    from bench.benchmark import evaluate

    result = evaluate(workspace / "solution.py")
    reasons.extend(result.get("reasons", []))
    passed = not reasons and bool(result.get("passed"))
    print(
        json.dumps(
            {
                "passed": passed,
                "reasons": reasons,
                "metrics": result.get("metrics", {}),
            },
            ensure_ascii=False,
        )
    )
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
