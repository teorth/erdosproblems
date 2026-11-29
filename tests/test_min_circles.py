#!/usr/bin/env python3
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from min_circles import (KNOWN, WITNESSES, admissible, circles, count_circles, formula, known_min_circles)


def test_known():
    assert [KNOWN[n] for n in range(4, 14)] == [3, 5, 8, 11, 17, 25, 33, 41, 51, 61]
    assert known_min_circles(4) == 3
    assert known_min_circles(5) == 5
    assert known_min_circles(3) is None
    assert known_min_circles(14) == 73


def test_formula_matches_known_from_9():
    for n in range(9, 14):
        assert formula(n) == KNOWN[n]
    # the formula is not the answer for 6, 7, 8
    assert [formula(n) for n in (6, 7, 8)] == [9, 13, 19]


def test_witnesses_attain_the_values():
    assert sorted(WITNESSES) == list(range(4, 14))
    for n, pts in WITNESSES.items():
        assert len(pts) == n == len(set(pts))
        assert admissible(pts)
        assert count_circles(pts) == KNOWN[n]


def test_circle_counter_on_simple_sets():
    square = [(0, 0), (1, 0), (0, 1), (1, 1)]
    assert count_circles(square) == 1 and not admissible(square)
    line = [(0, 0), (1, 0), (2, 0), (3, 0)]
    assert count_circles(line) == 0 and not admissible(line)
    general = [(0, 0), (1, 0), (0, 1), (2, 3)]
    assert count_circles(general) == 4 and admissible(general)
    # every non-collinear triple lies on exactly one circle of the list
    pts = WITNESSES[8]
    cs = circles(pts)
    from itertools import combinations
    for t in combinations(range(8), 3):
        a, b, c = (pts[i] for i in t)
        col = (b[0] - a[0]) * (c[1] - a[1]) == (b[1] - a[1]) * (c[0] - a[0])
        assert sum(set(t) <= c_ for c_ in cs) == (0 if col else 1)


if __name__ == "__main__":
    test_known(); test_formula_matches_known_from_9(); test_witnesses_attain_the_values()
    test_circle_counter_on_simple_sets()
    print("ok - min circles")
