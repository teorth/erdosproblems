#!/usr/bin/env python3
"""Minimum number of circles determined by n points (Erdős problem 506, issue #297).

Convention (Elliott 1967, also used in the comments to issue #297): the n points are distinct, not all on a
line and not all on a circle; f(n) is the minimum number of distinct circles that pass through at least three
of the points.  Lines are not counted.  With three points there is nothing to minimise over (three
non-collinear points lie on a circle), so the sequence starts at n = 4.

Values, n = 4, 5, ...:   3, 5, 8, 11, 17, 25, 33, 41, 51, 61, 73, ...
For n >= 9:              f(n) = 1 + C(n-1, 2) - floor((n-1)/2).

What this script checks, and what it does not.

* Upper bounds, n = 4..13: for each n an explicit set of integer points is given and its circles are counted
  in exact integer arithmetic (`count_circles`).  This proves f(n) <= KNOWN[n].
* Lower bound, n = 4, by hand: four admissible points have at most one collinear triple.  If a, b, c are
  collinear, the triples abd, acd, bcd give three circles, and two of them coinciding would put the collinear
  points a, b, c on a circle.  If no triple is collinear, two of the four triples on a common circle would make
  all four points concyclic; so there are four circles.  Hence f(4) = 3.
* Lower bounds, n >= 5: NOT checked here.  They are taken from the literature:
  n = 5, 6 and f(7) >= 10 are classical (Jucovič); the remaining small cases and the formula for n >= 9 are in
  S. Cambie, D. Paliy, R. Wrona, "Short proofs for the minimum number of determined circles",
  arXiv:2610.18918, and L. Wang, "Circles determined by planar point sets", arXiv:2608.19844;
  n > 393 is due to Elliott (1967) with the correction by Purdy and Smith.

The witnesses for n = 6, 7, 8 are taken from the erdosproblems.com thread on problem 506 and from the comments
to issue #297 (the 8-point set is R. Wrona's, scaled to integers).  For n >= 9 the witness is n-1 points on a
circle, as many as possible in antipodal pairs, together with the centre.

Variant: no three points on a line.  If in addition no three of the points are collinear, every triple
determines a circle and the minimum, here f_nc(n), is larger:

    n = 4, 5, ...:   4, 7, 11, 16, 20, 29, 37, 46, 56, 67, ...
    f_nc(n) = 1 + C(n-1, 2) for every n >= 4 except n = 8, and f_nc(8) = 20

(L. Wang, arXiv:2608.19844, Corollary 1.3).  In particular f_nc(4) = 4, against f(4) = 3 above.

* Upper bounds, n = 4..13: checked here in the same way (`WITNESSES_NC`, with `no_three_collinear`).  For
  n != 8 the witness is n-1 points on a circle and one further point on none of their secants.  For n = 8 it is
  the image of the two concentric squares (+-1, +-1), (+-2, +-2) under inversion in the unit circle centred at
  (-1, 0), scaled to integers; the squares determine 18 circles and 2 three-point lines, and the inversion turns
  these into 20 circles.  Wang gives the same construction with centre (0, 10).
* Lower bound, n = 4: the second case of the hand argument above.
* Lower bounds, n >= 5: NOT checked here; they are Wang's.
"""
from __future__ import annotations

from itertools import combinations
from math import comb

KNOWN = {4: 3, 5: 5, 6: 8, 7: 11, 8: 17, 9: 25, 10: 33, 11: 41, 12: 51, 13: 61}

# twelve integer points on the circle x^2 + y^2 = 25, listed in antipodal pairs
_CIRCLE = [(5, 0), (-5, 0), (0, 5), (0, -5), (3, 4), (-3, -4), (4, 3), (-4, -3), (3, -4), (-3, 4), (4, -3), (-4, 3)]

WITNESSES = {
    4: [(0, 0), (1, 0), (2, 0), (0, 1)],                                             # three collinear points and one more
    5: [(1, 0), (-1, 0), (0, 1), (0, -1), (0, 0)],                                   # a square and its centre
    6: [(0, 0), (25, 0), (-15, 0), (-15, -20), (5, -10), (9, 12)],
    7: [(0, 0), (175, 0), (-225, 300), (-225, -300), (-225, 0), (63, 84), (63, -84)],
    8: [(0, 0), (15, 0), (5, 0), (10, 0), (10, 5), (6, 3), (5, 5), (9, 3)],
    **{n: _CIRCLE[: n - 1] + [(0, 0)] for n in range(9, 14)},
}


KNOWN_NC = {4: 4, 5: 7, 6: 11, 7: 16, 8: 20, 9: 29, 10: 37, 11: 46, 12: 56, 13: 67}

WITNESSES_NC = {
    **{n: _CIRCLE[: n - 1] + [(1, 1)] for n in range(4, 14)},                        # (1, 1) is on no secant of _CIRCLE
    8: [(26, 13), (15, 10), (0, 65), (-13, 26), (26, -13), (15, -10), (0, -65), (-13, -26)],
}


def formula(n: int) -> int:
    """The value of f(n) for n >= 9."""
    return 1 + comb(n - 1, 2) - (n - 1) // 2


def formula_nc(n: int) -> int:
    """The value of f_nc(n) for every n >= 4 except n = 8."""
    return 1 + comb(n - 1, 2)


def collinear(a, b, c) -> bool:
    return (b[0] - a[0]) * (c[1] - a[1]) == (b[1] - a[1]) * (c[0] - a[0])


def concyclic_or_collinear(a, b, c, d) -> bool:
    """True iff the four points lie on one circle or one line (the 4x4 determinant with rows x^2+y^2, x, y, 1)."""
    rows = [(p[0] - d[0], p[1] - d[1]) for p in (a, b, c)]
    m = [(x * x + y * y, x, y) for x, y in rows]
    det = (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
           - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
           + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
    return det == 0


def circles(points) -> list[frozenset]:
    """The circles through at least three of the points, each as the set of indices of the points on it."""
    n = len(points)
    assert len(set(points)) == n
    found, seen = [], set()
    for t in combinations(range(n), 3):
        if t in seen or collinear(*(points[i] for i in t)):
            continue
        on = [i for i in range(n) if i in t or concyclic_or_collinear(*(points[j] for j in t), points[i])]
        seen.update(combinations(on, 3))
        found.append(frozenset(on))
    return found


def admissible(points) -> bool:
    """Not all on a line and not all on a circle."""
    n = len(points)
    if all(collinear(points[0], points[1], p) for p in points[2:]):
        return False
    return not any(len(c) == n for c in circles(points))


def no_three_collinear(points) -> bool:
    return not any(collinear(*t) for t in combinations(points, 3))


def count_circles(points) -> int:
    return len(circles(points))


def known_min_circles(n: int) -> int | None:
    if n in KNOWN:
        return KNOWN[n]
    return formula(n) if n >= 9 else None


def known_min_circles_nc(n: int) -> int | None:
    """The minimum when no three of the points are collinear."""
    if n in KNOWN_NC:
        return KNOWN_NC[n]
    return formula_nc(n) if n >= 9 else None


if __name__ == "__main__":
    for n, pts in sorted(WITNESSES.items()):
        assert admissible(pts)
        print(n, KNOWN[n], "witness has", count_circles(pts), "circles")
    for n, pts in sorted(WITNESSES_NC.items()):
        assert admissible(pts) and no_three_collinear(pts)
        print(n, KNOWN_NC[n], "no three collinear: witness has", count_circles(pts), "circles")
