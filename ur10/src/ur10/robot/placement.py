"""Placement math: free, continuous drawing placement + the unified physical-
setup rotation helper.

Two rotations are in play here, and they must stay conceptually separate:

- ``Placement.rotation_deg`` -- a free, continuous, creative rotation of the
  drawing about its own center, applied *within* the canvas rectangle. This is
  the new interactive-gizmo feature.
- ``canvas_rotation_deg`` (the UR10 tab's "Canvas Rotation" control, formerly
  labeled just "Rotation") -- a physical-setup fact describing how the paper
  itself is taped to the table, independent of the drawing. Combined with the
  robot's fixed diagonal-mount offset (``MOUNT_OFFSET_DEG``), it describes how
  the whole paper rectangle sits in robot space relative to ``home_pose``.

Today's code applied a single ``rotation_angle + 45`` rotation because the
drawing always filled the canvas exactly, so "rotate the drawing" and "rotate
the paper" were indistinguishable. Decoupling free drawing placement from the
canvas means they're now two separate, composable rotations; this module is
the single place both kinds of rotation math live, replacing four previously
independent reimplementations (parse_svg, Demo Draw's cancel-via-``-45``, the
live preview's un-rotation, and Check Canvas).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# The robot is mounted diagonally relative to the table/canvas; this is a fixed
# hardware fact, not a user setting. See the parent CLAUDE.md for the physical
# rationale.
MOUNT_OFFSET_DEG = 45.0


def rotate_about_point(x: float, y: float, cx: float, cy: float, angle_deg: float) -> tuple[float, float]:
    """Rotate (x, y) about (cx, cy) by angle_deg (standard CCW-positive convention)."""
    rad = math.radians(angle_deg)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    dx, dy = x - cx, y - cy
    return cx + dx * cos_a - dy * sin_a, cy + dx * sin_a + dy * cos_a


def apply_mount_rotation(
    x: float, y: float, home_x: float, home_y: float,
    canvas_rotation_deg: float = 0.0, enabled: bool = True,
) -> tuple[float, float]:
    """Rotate a robot-space point about home by the combined physical-setup angle.

    ``enabled=True`` (a real plot, Check Canvas): rotates by
    ``canvas_rotation_deg + MOUNT_OFFSET_DEG`` -- ``canvas_rotation_deg`` is the
    Canvas Rotation control's value (how the paper is taped down).
    ``enabled=False`` (Demo Draw): net-zero rotation, matching today's
    hardcoded ``rotation_angle=-45`` call exactly -- the "upright" preview
    cancels the mount offset *and* the canvas rotation setting together, not
    just the mount offset alone (today's Demo Draw never reads the rotation
    dropdown at all).
    """
    angle = (canvas_rotation_deg + MOUNT_OFFSET_DEG) if enabled else 0.0
    return rotate_about_point(x, y, home_x, home_y, angle)


def undo_mount_rotation(
    x: float, y: float, home_x: float, home_y: float, canvas_rotation_deg: float = 0.0,
) -> tuple[float, float]:
    """Inverse of ``apply_mount_rotation(..., enabled=True)`` -- for the live preview."""
    return rotate_about_point(x, y, home_x, home_y, -(canvas_rotation_deg + MOUNT_OFFSET_DEG))


@dataclass
class Placement:
    """Where a drawing sits within the canvas: free, continuous, decoupled from
    the canvas's own physical setup (Corner / Canvas Rotation).

    ``scale`` is a multiplier on top of the auto-fit-to-canvas scale (1.0 =
    snugly fit, matching today's only behavior). ``rotation_deg`` rotates the
    drawing about its own center -- unrelated to ``canvas_rotation_deg`` above.
    ``center_x_mm``/``center_y_mm`` are the drawing's bounding-box center, in
    canvas-local millimeters: (0, 0) is the canvas's canonical top-left corner,
    x right, y down (matching SVG's native convention).
    """

    scale: float = 1.0
    rotation_deg: float = 0.0
    center_x_mm: float = 0.0
    center_y_mm: float = 0.0

    @staticmethod
    def fit_to_canvas(canvas_width_mm: float, canvas_height_mm: float) -> "Placement":
        return Placement(1.0, 0.0, canvas_width_mm / 2.0, canvas_height_mm / 2.0)


def place_point_mm(
    x_local_mm: float, y_local_mm: float,
    local_w_mm: float, local_h_mm: float,
    placement: Placement,
) -> tuple[float, float]:
    """Map a point in the drawing's own local mm frame (post fit-scale, pre-
    Placement; (0, 0) = the drawing's own bounding-box top-left, extents
    local_w_mm x local_h_mm) into canvas-local mm: scale and rotate about the
    drawing's own center, then translate that center to the Placement's."""
    local_cx, local_cy = local_w_mm / 2.0, local_h_mm / 2.0
    dx = (x_local_mm - local_cx) * placement.scale
    dy = (y_local_mm - local_cy) * placement.scale
    rx, ry = rotate_about_point(dx, dy, 0.0, 0.0, placement.rotation_deg)
    return placement.center_x_mm + rx, placement.center_y_mm + ry


def canvas_mm_to_robot_xy(
    x_canvas_mm: float, y_canvas_mm: float,
    home_x: float, home_y: float,
    canvas_width_mm: float, canvas_height_mm: float,
    corner: str,
    canvas_rotation_deg: float = 0.0,
    apply_mount: bool = True,
) -> tuple[float, float]:
    """Map one canvas-local mm point (0,0 = canonical top-left; x right, y down)
    into robot (x, y) meters.

    Anchors ``corner`` relative to home using the *canvas's* fixed size (not
    the drawing's -- the decision that decouples placement from the physical
    canvas anchor), inverts Y (SVG is Y-down, robot is treated Y-up from the
    anchor corner), then applies/skips the combined mount+canvas rotation.
    """
    cw_m, ch_m = canvas_width_mm / 1000.0, canvas_height_mm / 1000.0
    if corner == "Top Left":
        origin_x, origin_y = home_x, home_y
    elif corner == "Top Right":
        origin_x, origin_y = home_x - cw_m, home_y
    elif corner == "Bottom Left":
        origin_x, origin_y = home_x, home_y + ch_m
    elif corner == "Bottom Right":
        origin_x, origin_y = home_x - cw_m, home_y + ch_m
    else:  # Default to Top Left
        origin_x, origin_y = home_x, home_y

    x = origin_x + x_canvas_mm / 1000.0
    y = origin_y - y_canvas_mm / 1000.0
    return apply_mount_rotation(x, y, home_x, home_y, canvas_rotation_deg, enabled=apply_mount)


_CLOCKWISE_CORNERS = ("Top Left", "Top Right", "Bottom Right", "Bottom Left")


def _canonical_corner_mm(name: str, w: float, h: float) -> tuple[float, float]:
    return {"Top Left": (0.0, 0.0), "Top Right": (w, 0.0),
            "Bottom Right": (w, h), "Bottom Left": (0.0, h)}[name]


def canvas_corner_points_robot(
    home_x: float, home_y: float,
    canvas_width_mm: float, canvas_height_mm: float,
    corner: str,
    canvas_rotation_deg: float = 0.0,
    apply_mount: bool = True,
) -> list[tuple[float, float]]:
    """5-point closed robot-XY polygon tracing the physical canvas rectangle's
    corners, starting and ending at `corner` (== home) -- not at a fixed
    canonical corner -- so the robot always starts this check from wherever it
    already is, never jumping to a far corner first. Walks the other 3 corners
    clockwise from there. Replaces Check Canvas's hand-rolled seq+rot()."""
    w, h = canvas_width_mm, canvas_height_mm
    start = _CLOCKWISE_CORNERS.index(corner) if corner in _CLOCKWISE_CORNERS else 0
    cycle = [_CLOCKWISE_CORNERS[(start + i) % 4] for i in range(5)]
    local = [_canonical_corner_mm(name, w, h) for name in cycle]
    return [
        canvas_mm_to_robot_xy(x, y, home_x, home_y, canvas_width_mm, canvas_height_mm,
                              corner, canvas_rotation_deg, apply_mount)
        for x, y in local
    ]
