#!/usr/bin/env python3
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from min_circles import (KNOWN, KNOWN_NC, WITNESSES, WITNESSES_NC, admissible, circles, collinear, count_circles,
                         formula, formula_nc, known_min_circles, known_min_circles_nc, no_three_collinear)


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


def test_no_three_collinear_variant():
    assert [KNOWN_NC[n] for n in range(4, 14)] == [4, 7, 11, 16, 20, 29, 37, 46, 56, 67]
    # 1 + C(n-1, 2) everywhere except n = 8
    assert [n for n in range(4, 14) if formula_nc(n) != KNOWN_NC[n]] == [8] and formula_nc(8) == 22
    assert known_min_circles_nc(3) is None and known_min_circles_nc(8) == 20 and known_min_circles_nc(14) == 79
    assert sorted(WITNESSES_NC) == list(range(4, 14))
    for n, pts in WITNESSES_NC.items():
        assert len(pts) == n == len(set(pts))
        assert admissible(pts) and no_three_collinear(pts)
        assert count_circles(pts) == KNOWN_NC[n]
        # the extra hypothesis can only increase the minimum; the witnesses of the main problem do not satisfy it
        assert KNOWN_NC[n] > KNOWN[n] and not no_three_collinear(WITNESSES[n])


def test_eight_point_witness_is_an_inversion_of_two_squares():
    from fractions import Fraction
    from itertools import combinations
    squares = [(1, 1), (2, 2), (-1, 1), (-2, 2), (1, -1), (2, -2), (-1, -1), (-2, -2)]
    # 18 circles and the two diagonals, each through four of the points
    assert count_circles(squares) == 18
    lines = {frozenset(i for i in range(8) if collinear(squares[a], squares[b], squares[i]))
             for a, b in combinations(range(8), 2)}
    assert sorted(len(l) for l in lines if len(l) >= 3) == [4, 4]
    # inversion in the unit circle centred at z = (-1, 0), then translation by -z and scaling by 65
    zx, zy = -1, 0
    image = []
    for x, y in squares:
        d = (x - zx) ** 2 + (y - zy) ** 2
        image.append((Fraction(65 * (x - zx), d), Fraction(65 * (y - zy), d)))
    assert image == [(Fraction(a), Fraction(b)) for a, b in WITNESSES_NC[8]]


if __name__ == "__main__":
    test_known(); test_formula_matches_known_from_9(); test_witnesses_attain_the_values()
    test_circle_counter_on_simple_sets(); test_no_three_collinear_variant()
    test_eight_point_witness_is_an_inversion_of_two_squares()
    print("ok - min circles")
