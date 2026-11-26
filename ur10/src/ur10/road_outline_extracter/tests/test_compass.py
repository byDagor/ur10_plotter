"""The north compass is pinned to the top-right corner, whatever the rotation."""

from __future__ import annotations

import pytest

from road_outline_extracter import compass

W, H, MARGIN, R = 200.0, 300.0, 10.0, 9.0
INSET = MARGIN - compass.CORNER_PULL_MM   # the compass hugs the corner a bit tighter


@pytest.mark.parametrize("rotation", [0.0, 37.0, 90.0, -135.0])
def test_compass_is_in_top_right_corner(rotation):
    strokes = compass.render(rotation, W, H, MARGIN, R)
    xs = [x for s in strokes for x, _ in s.coords]
    ys = [y for s in strokes for _, y in s.coords]   # y-up: top is large y

    eps = 1e-9
    assert max(xs) <= W - INSET + eps
    assert max(ys) <= H - INSET + eps
    assert min(xs) >= W - INSET - 2 * R - eps
    assert min(ys) >= H - INSET - 2 * R - eps


def test_compass_never_leaves_the_page_when_margin_is_small():
    strokes = compass.render(0.0, W, H, 1.0, R)   # margin < pull: clamps to the edge
    assert max(x for s in strokes for x, _ in s.coords) <= W + 1e-9
    assert max(y for s in strokes for _, y in s.coords) <= H + 1e-9


def test_compass_off_when_radius_zero():
    assert compass.render(0.0, W, H, INSET, 0.0) == []


def _center(strokes):
    xs = [x for s in strokes for x, _ in s.coords]
    ys = [y for s in strokes for _, y in s.coords]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def test_nudge_moves_the_compass_plus_x_right_plus_y_up():
    bx, by = _center(compass.render(0.0, W, H, MARGIN, R))
    mx, my = _center(compass.render(0.0, W, H, MARGIN, R,
                                    offset_x_mm=-20.0, offset_y_mm=15.0))
    assert mx == pytest.approx(bx - 20.0)   # -x moves it left
    assert my == pytest.approx(by + 15.0)   # +y moves it up (y-up frame)
