"""Long label lines wrap to the canvas width instead of running off the page."""

from __future__ import annotations

from road_outline_extracter import label
from road_outline_extracter.models import LabelConfig, RoadMetadata

FONT = "futural"
W, H, INSET = 200.0, 300.0, 10.0
LONG = "Carretera de Sóller a Sa Calobra, Escorca, Serra de Tramuntana, Illes Balears, España"


def _widths(rows):
    return [r.width for r in rows]


def test_short_line_is_not_wrapped():
    rows = label.render_rows([label.RowSpec("Sa Calobra", 4.0)], FONT, 180.0)
    assert len(rows) == 1


def test_long_line_wraps_within_limit():
    rows = label.render_rows([label.RowSpec(LONG, 4.0)], FONT, 80.0)
    assert len(rows) > 1
    assert all(w <= 80.0 + 1e-9 for w in _widths(rows))


def test_no_limit_means_no_wrapping():
    assert len(label.render_rows([label.RowSpec(LONG, 4.0)], FONT)) == 1
    assert len(label.render_rows([label.RowSpec(LONG, 4.0)], FONT, 0.0)) == 1


def test_wrapped_rows_keep_size_and_title_role():
    rows = label.render_rows([label.RowSpec(LONG, 6.0, is_title=True)], FONT, 80.0)
    assert len(rows) > 1
    assert all(r.is_title and r.size_mm == 6.0 for r in rows)


def test_unbreakable_word_is_hard_broken():
    rows = label.render_rows([label.RowSpec("W" * 60, 4.0)], FONT, 50.0)
    assert len(rows) > 1
    assert all(w <= 50.0 + 1e-9 for w in _widths(rows))


def test_wrapping_loses_no_words():
    # Same total ink, just redistributed: every word's glyphs are still drawn.
    one = label.render_rows([label.RowSpec(LONG, 4.0)], FONT)
    many = label.render_rows([label.RowSpec(LONG, 4.0)], FONT, 80.0)
    count = lambda rows: sum(len(r.polylines) for r in rows)  # noqa: E731
    assert count(many) == count(one)


def _strokes_bounds(strokes):
    xs = [x for s in strokes for x, _ in s.coords]
    ys = [y for s in strokes for _, y in s.coords]
    return min(xs), min(ys), max(xs), max(ys)


def test_long_name_and_title_stay_inside_margins():
    meta = RoadMetadata(nickname=LONG, real_name=LONG)
    cfg = LabelConfig(enabled=True, show_nickname=True, show_name=True,
                      show_date=False, position="Bottom Left", size_mm=5.0)
    strokes = label.render_label(meta, None, cfg, W, H, INSET)

    minx, miny, maxx, maxy = _strokes_bounds(strokes)
    assert minx >= INSET - 1e-9
    assert maxx <= W - INSET + 1e-9
    assert miny >= INSET - 1e-9
    assert maxy <= H - INSET + 1e-9


def test_wrapped_title_obstacle_covers_all_lines():
    meta = RoadMetadata(nickname=LONG)
    cfg = LabelConfig(enabled=True, show_nickname=True, show_name=False,
                      show_date=False, size_mm=5.0)
    rows = label.build_rows(meta, None, cfg)
    rendered = label.render_rows(rows, FONT, label.max_line_width(W, INSET))
    assert len(rendered) > 1

    (box,) = label.obstacle_boxes(rendered, cfg, W, H, INSET)
    strokes = label.place_rows(rendered, cfg, W, H, INSET)
    minx, miny, maxx, maxy = _strokes_bounds(strokes)
    assert box[0] <= minx + 1e-9 and box[2] >= maxx - 1e-9
    assert box[1] <= miny + 1e-9 and box[3] >= maxy - 1e-9
