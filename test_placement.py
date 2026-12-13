#!/usr/bin/env python3
"""Placement tests: the pad clamp must not squeeze the contacts together.

    .venv/bin/python -m unittest test_placement -v
    .venv/bin/python test_placement.py
"""
import math
import unittest

import campad


def per_contact_clip(pts):
    """What to_pad() used to do: clip each contact's own x and y."""
    lo_x, hi_x, lo_y, hi_y = campad.pad_limits()
    return [(min(max(x, lo_x), hi_x), min(max(y, lo_y), hi_y)) for x, y in pts]


def spacings(pts):
    return [math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
            for i in range(len(pts)) for j in range(i + 1, len(pts))]


class TestRigidClamp(unittest.TestCase):
    def setUp(self):
        lo_x, hi_x, lo_y, hi_y = campad.pad_limits()
        self.lo, self.hi = (lo_x, lo_y), (hi_x, hi_y)
        self.group = [(500.0, 400.0), (700.0, 420.0), (900.0, 450.0), (1100.0, 470.0)]

    def assert_inside(self, pts):
        lo_x, hi_x, lo_y, hi_y = campad.pad_limits()
        for x, y in pts:
            self.assertGreaterEqual(x, lo_x - 1e-9)
            self.assertLessEqual(x, hi_x + 1e-9)
            self.assertGreaterEqual(y, lo_y - 1e-9)
            self.assertLessEqual(y, hi_y + 1e-9)

    def test_spacing_is_kept_at_the_left_edge(self):
        lo_x, _hi_x, _lo_y, _hi_y = campad.pad_limits()
        shifted = [(x - lo_x - 50.0, y) for x, y in self.group]   # hangs off the left
        out = campad.rigid_clamp(shifted)
        self.assert_inside(out)
        for got, want in zip(spacings(out), spacings(shifted)):
            self.assertAlmostEqual(got, want, places=9)

    def test_spacing_is_kept_at_every_edge(self):
        lo_x, hi_x, lo_y, hi_y = campad.pad_limits()
        for dx, dy in ((-hi_x, 0.0), (hi_x, 0.0), (0.0, -hi_y), (0.0, hi_y),
                       (-hi_x, -hi_y), (hi_x, hi_y)):
            out = campad.rigid_clamp([(x + dx, y + dy) for x, y in self.group])
            self.assert_inside(out)
            for got, want in zip(spacings(out), spacings(self.group)):
                self.assertAlmostEqual(got, want, places=9)

    def test_untouched_when_already_inside(self):
        lo_x, hi_x, lo_y, hi_y = campad.pad_limits()
        inside = [(0.5 * (lo_x + hi_x), 0.5 * (lo_y + hi_y)),
                  (0.52 * (lo_x + hi_x), 0.5 * (lo_y + hi_y))]
        self.assertEqual(campad.rigid_clamp(inside), inside)

    def test_group_wider_than_pad_is_centred(self):
        lo_x, hi_x, lo_y, hi_y = campad.pad_limits()
        wide = [(lo_x - hi_x, 0.5 * (lo_y + hi_y)),
                (2.0 * hi_x, 0.5 * (lo_y + hi_y))]
        out = campad.rigid_clamp(wide)
        # cannot fit: spacing is unavoidable, but the group is centred in the pad
        self.assertAlmostEqual(sum(x for x, _y in out) / 2,
                               0.5 * (lo_x + hi_x), places=6)

    def test_single_contact_is_pushed_inside(self):
        out = campad.rigid_clamp([(-400.0, -300.0)])
        self.assert_inside(out)

    def test_per_contact_clipping_would_squeeze_the_group(self):
        """The old behaviour, kept as a regression witness: spacing changes."""
        lo_x, _hi_x, _lo_y, _hi_y = campad.pad_limits()
        shifted = [(x - lo_x - 400.0, y) for x, y in self.group]
        squeezed = per_contact_clip(shifted)
        self.assertNotAlmostEqual(spacings(squeezed)[0], spacings(shifted)[0], places=3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
