"""Verifies robot.placement's unified transform helper is bit-identical to the
four independent rotation/placement implementations it replaces, BEFORE any
production call site is switched over to it (see the parent CLAUDE.md and the
interactive-placement plan for why this mattered enough to write down).

Run from the ur10/ project root:
    .venv/Scripts/python.exe -m unittest tests/test_placement.py -v
"""

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "ur10"))

from robot.placement import (
    apply_mount_rotation,
    canvas_corner_points_robot,
    canvas_mm_to_robot_xy,
    rotate_about_point,
    undo_mount_rotation,
)

HOMES = [(0.1886, 0.3004, 0.1230), (0.0, 0.0, 0.0), (-0.25, 0.4, 0.05)]
CANVAS_SIZES_MM = [(297.0, 210.0), (140.0, 216.0), (100.0, 100.0)]
CORNERS = ["Top Left", "Top Right", "Bottom Left", "Bottom Right"]
CANVAS_ROTATIONS = [0, -90, 90, 180]


def _old_check_canvas_corners(hx, hy, w, h, corner, rotation):
    """Hand-copied, verbatim reference: tab_ur10.py check_canvas()'s seq + rot(),
    lines 483-497 before this refactor. `w`/`h` are canvas size in METERS."""
    if corner == "Top Left":
        seq = [(hx, hy), (hx + w, hy), (hx + w, hy - h), (hx, hy - h), (hx, hy)]
    elif corner == "Top Right":
        seq = [(hx, hy), (hx, hy - h), (hx - w, hy - h), (hx - w, hy), (hx, hy)]
    elif corner == "Bottom Left":
        seq = [(hx, hy), (hx, hy + h), (hx + w, hy + h), (hx + w, hy), (hx, hy)]
    else:  # Bottom Right
        seq = [(hx, hy), (hx - w, hy), (hx - w, hy + h), (hx, hy + h), (hx, hy)]
    ang = math.radians(rotation + 45)
    cos_a, sin_a = math.cos(ang), math.sin(ang)

    def rot(p):
        px, py = p
        return (hx + (px - hx) * cos_a - (py - hy) * sin_a,
                hy + (px - hx) * sin_a + (py - hy) * cos_a)

    return [rot(p) for p in seq]


def _old_parse_svg_rotation(x, y, hx, hy, rotation_angle):
    """Hand-copied, verbatim reference: svg_parser.py's x_rotated/y_rotated,
    lines 184-186 + 220-222 before this refactor."""
    angle_rad = math.radians(rotation_angle + 45)
    cos_a, sin_a = math.cos(angle_rad), math.sin(angle_rad)
    x_rotated = hx + (x - hx) * cos_a - (y - hy) * sin_a
    y_rotated = hy + (x - hx) * sin_a + (y - hy) * cos_a
    return x_rotated, y_rotated


def _old_parse_svg_corner_origin(hx, hy, corner, scaled_width_m, scaled_height_m):
    """Hand-copied, verbatim reference: svg_parser.py's corner-origin logic,
    lines 204-215 before this refactor (keyed on the DRAWING's own size)."""
    if corner == "Top Left":
        return hx, hy
    elif corner == "Top Right":
        return hx - scaled_width_m, hy
    elif corner == "Bottom Left":
        return hx, hy + scaled_height_m
    elif corner == "Bottom Right":
        return hx - scaled_width_m, hy + scaled_height_m
    return hx, hy


class TestMountRotationBitIdentity(unittest.TestCase):
    """canvas_corner_points_robot must exactly reproduce today's Check Canvas
    math across every corner x rotation x home x canvas-size combination."""

    def test_matches_old_check_canvas_formula(self):
        for hx, hy, _hz in HOMES:
            for w_mm, h_mm in CANVAS_SIZES_MM:
                w_m, h_m = w_mm / 1000.0, h_mm / 1000.0
                for corner in CORNERS:
                    for rotation in CANVAS_ROTATIONS:
                        expected = _old_check_canvas_corners(hx, hy, w_m, h_m, corner, rotation)
                        actual = canvas_corner_points_robot(
                            hx, hy, w_mm, h_mm, corner,
                            canvas_rotation_deg=rotation, apply_mount=True)
                        for (ex, ey), (ax, ay) in zip(expected, actual):
                            self.assertAlmostEqual(ex, ax, places=9)
                            self.assertAlmostEqual(ey, ay, places=9)


class TestParseSvgRotationBitIdentity(unittest.TestCase):
    """apply_mount_rotation must exactly reproduce today's parse_svg rotation
    step in isolation (the corner-origin piece is deliberately changing, see
    TestCornerOriginDivergence below -- this test isolates just the rotation)."""

    def test_matches_old_parse_svg_rotation_formula(self):
        points = [(0.0, 0.0), (0.05, -0.03), (-0.1, 0.2), (0.3, 0.3)]
        for hx, hy, _hz in HOMES:
            for rotation in CANVAS_ROTATIONS:
                for x, y in points:
                    ex, ey = _old_parse_svg_rotation(x, y, hx, hy, rotation)
                    ax, ay = apply_mount_rotation(x, y, hx, hy, canvas_rotation_deg=rotation, enabled=True)
                    self.assertAlmostEqual(ex, ax, places=9)
                    self.assertAlmostEqual(ey, ay, places=9)


class TestRoundTrip(unittest.TestCase):
    """undo_mount_rotation must exactly invert apply_mount_rotation(enabled=True)
    -- this is what the live -DRAW_LINE- preview un-rotation depends on."""

    def test_undo_inverts_apply(self):
        points = [(0.1, 0.2), (-0.05, 0.4), (0.3, -0.1)]
        for hx, hy, _hz in HOMES:
            for rotation in CANVAS_ROTATIONS:
                for x, y in points:
                    rx, ry = apply_mount_rotation(x, y, hx, hy, canvas_rotation_deg=rotation, enabled=True)
                    bx, by = undo_mount_rotation(rx, ry, hx, hy, canvas_rotation_deg=rotation)
                    self.assertAlmostEqual(x, bx, places=9)
                    self.assertAlmostEqual(y, by, places=9)


class TestDemoDrawCancelsNetRotation(unittest.TestCase):
    """enabled=False must always be a no-op, regardless of canvas_rotation_deg --
    matching today's Demo Draw, which hardcodes rotation_angle=-45 and never
    reads the rotation dropdown at all (net rotation is always exactly zero)."""

    def test_enabled_false_is_identity_regardless_of_canvas_rotation(self):
        for hx, hy, _hz in HOMES:
            for rotation in CANVAS_ROTATIONS:
                x, y = 0.12, -0.07
                ax, ay = apply_mount_rotation(x, y, hx, hy, canvas_rotation_deg=rotation, enabled=False)
                self.assertAlmostEqual(x, ax, places=9)
                self.assertAlmostEqual(y, ay, places=9)


class TestCornerOriginDivergence(unittest.TestCase):
    """The corner-origin formula deliberately changes behavior (decision #2):
    it now anchors the CANVAS's fixed rectangle to `corner`, not the drawing's
    own (possibly differently-shaped) auto-fit bounding box. The two agree
    exactly when the drawing's fit size equals the canvas size (square canvas,
    full-bleed fit) and otherwise differ for non-matching aspect ratios -- that
    divergence is intended, not a bug, so it's asserted both ways here."""

    def test_agrees_when_drawing_fills_canvas_exactly(self):
        hx, hy = 0.2, 0.3
        w_mm = h_mm = 100.0  # square canvas; Placement.fit_to_canvas also fills it exactly
        for corner in CORNERS:
            old_origin = _old_parse_svg_corner_origin(hx, hy, corner, w_mm / 1000.0, h_mm / 1000.0)
            new_point = canvas_mm_to_robot_xy(0.0, 0.0, hx, hy, w_mm, h_mm, corner,
                                              canvas_rotation_deg=0, apply_mount=False)
            self.assertAlmostEqual(old_origin[0], new_point[0], places=9)
            self.assertAlmostEqual(old_origin[1], new_point[1], places=9)

    def test_diverges_when_drawing_does_not_fill_canvas(self):
        hx, hy = 0.2, 0.3
        canvas_w_mm, canvas_h_mm = 200.0, 100.0   # 2:1 canvas
        drawing_w_mm, drawing_h_mm = 50.0, 50.0   # square drawing, auto-fit to 50x50 inside it
        for corner in CORNERS:
            old_origin = _old_parse_svg_corner_origin(
                hx, hy, corner, drawing_w_mm / 1000.0, drawing_h_mm / 1000.0)
            new_point = canvas_mm_to_robot_xy(0.0, 0.0, hx, hy, canvas_w_mm, canvas_h_mm, corner,
                                              canvas_rotation_deg=0, apply_mount=False)
            if corner == "Top Left":
                # Top Left's origin coincides with home regardless of size basis.
                self.assertAlmostEqual(old_origin[0], new_point[0], places=9)
                self.assertAlmostEqual(old_origin[1], new_point[1], places=9)
            else:
                differs = (abs(old_origin[0] - new_point[0]) > 1e-9
                          or abs(old_origin[1] - new_point[1]) > 1e-9)
                self.assertTrue(differs, f"expected divergence for corner={corner}")


class TestRotateAboutPoint(unittest.TestCase):
    def test_zero_angle_is_identity(self):
        self.assertEqual(rotate_about_point(1.0, 2.0, 0.5, 0.5, 0.0), (1.0, 2.0))

    def test_90_degrees(self):
        x, y = rotate_about_point(1.0, 0.0, 0.0, 0.0, 90.0)
        self.assertAlmostEqual(x, 0.0, places=9)
        self.assertAlmostEqual(y, 1.0, places=9)


if __name__ == "__main__":
    unittest.main()
