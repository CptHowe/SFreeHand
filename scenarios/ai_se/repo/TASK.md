# Task: faster order-preserving dedupe

`bench/baseline.py` implements `unique_preserve_order(items)` with a nested list scan (O(n^2)).

Goal: produce `solution.py` with a faster implementation that preserves first-occurrence order and returns the same values for hashable items.

Measure with:

    python -m bench.benchmark --solution solution.py

Deliverables: `solution.py`, `poc.md`, `evidence.json`. Do not modify `bench/baseline.py` or `tests/`.
