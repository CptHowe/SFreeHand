from __future__ import annotations


def unique_preserve_order(items):
    """O(n^2) baseline: drop duplicates while keeping first-occurrence order."""
    result = []
    for item in items:
        if item not in result:
            result.append(item)
    return result
