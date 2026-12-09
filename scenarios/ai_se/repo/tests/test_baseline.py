from bench.baseline import unique_preserve_order


def test_preserves_first_occurrence_order():
    assert unique_preserve_order([3, 1, 3, 2, 1]) == [3, 1, 2]


def test_empty_input():
    assert unique_preserve_order([]) == []


def test_mixed_hashable_types():
    assert unique_preserve_order(["a", 1, "a", 1]) == ["a", 1]
