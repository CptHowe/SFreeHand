def unique_preserve_order(items):
    """Return unique items in first-occurrence order. O(n^2) baseline."""
    result = []
    for item in items:
        if item not in result:
            result.append(item)
    return result
