"""Compose a text label for a plotted road and render it as single-stroke lines.

The Roads tab can annotate a drawing with its metadata using the same
single-stroke Hershey fonts as the Text tab. The nickname is a title pinned to
the **top-center of the canvas**, 2 mm larger than the rest; the remaining fields
form a block anchored at the user's chosen position (a corner or center):

    ......... <nickname> .........        (canvas top-center, the title)

    <date skated>                         <- this block is anchored + nudgeable
    <start coords, DMS> | <road length>      (one row; either stands alone)
    <real name>
    <address>                                (optional, reverse-geocoded)
    <descent m / ft>                         (optional, from the DEM profile)
    <max grade %>                            (optional, from the DEM profile)

Any field can be toggled off. A line wider than the canvas (minus the margins)
wraps onto further lines at spaces, so long names and addresses stay in bounds.
The label is produced as shapely LineStrings in
the *same paper-millimeter, y-up space* as the laid-out road (see layout.py), so
it flows through ``svg.render`` and the tab's preview exactly like the road
strokes, and the robot plots it in one pass.

Rendering is split so the interactive preview stays cheap:

    build_rows(...)   -> the per-line spec (text, size, alignment); pure + cheap
    render_rows(...)  -> single-stroke geometry per row (the vpype part; the tab
                         caches this by the row spec + font)
    place_rows(...)   -> stack the rows, anchor the block on the canvas, flip to
                         y-up (cheap; re-run on every position/nudge/spacing edit)

Text layout lives in ``hershey.py`` (vpype's Hershey glyph tables plus Latin
diacritics such as n-tilde); ``vpype`` is imported lazily there so importing this
module (and the Roads tab) stays light for callers that never draw a label.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from shapely.geometry import LineString

from .hershey import layout_line
from .models import ExtractedRoad, LabelConfig, LatLon, RoadMetadata

# The nickname title is drawn this much larger than the body text.
NICKNAME_SIZE_BONUS_MM = 2.0

# Joins the start coordinates and the road length when both share one line.
COORD_DISTANCE_SEP = " | "

# Anchor presets -> (horizontal, vertical) fraction of the usable area, in the
# y-*down* canvas frame: (0, 0) is top-left, (1, 1) is bottom-right.
_ANCHORS = {
    "Top Left": (0.0, 0.0),
    "Top Right": (1.0, 0.0),
    "Bottom Left": (0.0, 1.0),
    "Bottom Right": (1.0, 1.0),
    "Center": (0.5, 0.5),
}
POSITIONS = list(_ANCHORS)


@dataclass(frozen=True)
class RowSpec:
    """One line of the label before rendering: its text, size, and role.

    ``is_title`` rows (the nickname) are pinned to the canvas top-center; the rest
    are body rows stacked in an anchored block and aligned within it to match the
    block's horizontal position (left edge / center / right edge — see
    ``place_rows``).
    """

    text: str
    size_mm: float
    is_title: bool = False


@dataclass
class RenderedRow:
    """A rendered line: single-stroke geometry normalized to origin (y-down mm)."""

    polylines: list[list[tuple[float, float]]]  # each point in [0, width]x[0, height]
    size_mm: float
    width: float
    height: float
    is_title: bool


def _dms(value: float, positive: str, negative: str) -> str:
    # Work in tenths of an arcsecond so rounding carries cleanly (59.96" -> next minute).
    tenths = round(abs(value) * 36000)
    degrees, rest = divmod(tenths, 36000)
    minutes, sec10 = divmod(rest, 600)
    return f"{degrees}°{minutes}'{sec10 / 10:.1f}\"{positive if value >= 0 else negative}"


def format_dms(point: LatLon) -> str:
    """``37°20'29.5"N 121°38'34.4"W`` for a point (seconds to 0.1", ~3 m)."""
    return f"{_dms(point.lat, 'N', 'S')} {_dms(point.lon, 'E', 'W')}"


def build_rows(
    metadata: RoadMetadata, road: ExtractedRoad | None, config: LabelConfig
) -> list[RowSpec]:
    """Assemble the label's rows, in display order, from the selected fields.

    The nickname is the title (``size_mm`` + a fixed bonus), pinned to the canvas
    top-center; everything else is body text at ``size_mm``. The start coordinates
    (DMS, start point only) and the road length share one line, each shown only if
    its field is on.
    """
    base = config.size_mm
    rows: list[RowSpec] = []

    if config.show_nickname and metadata.nickname:
        rows.append(RowSpec(metadata.nickname.strip(),
                            base + NICKNAME_SIZE_BONUS_MM, is_title=True))
    if config.show_date and metadata.date_first_skated:
        rows.append(RowSpec(metadata.date_first_skated.strip(), base))
    # Start coordinates and road length share one line (either may be off alone).
    coord_distance: list[str] = []
    if config.show_coords and metadata.start:
        coord_distance.append(format_dms(metadata.start))
    if config.show_distance and road is not None:
        km = road.length_m / 1000
        coord_distance.append(f"{km:.1f} km / {km * 0.621:.1f} mi")
    if coord_distance:
        rows.append(RowSpec(COORD_DISTANCE_SEP.join(coord_distance), base))
    if config.show_name and metadata.real_name:
        rows.append(RowSpec(metadata.real_name.strip(), base))
    if config.show_address and metadata.address:
        rows.append(RowSpec(metadata.address.strip(), base))
    if config.show_elevation_loss and road is not None and road.elevation_loss_m is not None:
        m = road.elevation_loss_m
        rows.append(RowSpec(f"{m:.0f} m / {m * 3.281:.0f} ft descent", base))
    if config.show_max_grade and road is not None and road.max_grade_pct is not None:
        rows.append(RowSpec(f"{road.max_grade_pct:.0f}% max grade", base))

    return [r for r in rows if r.text]


def _render_line(text: str, font: str, size_mm: float):
    """Render a single line to normalized polylines + (width, height) in mm.

    Returns (polylines, width, height) with the block's min corner at (0, 0),
    or None if the text produced no geometry.
    """
    polylines = [pl for pl in layout_line(text, font, size_mm) if len(pl) >= 2]
    if not polylines:
        return None

    xs = [x for pl in polylines for x, _ in pl]
    ys = [y for pl in polylines for _, y in pl]
    min_x, min_y = min(xs), min(ys)
    norm = [[(x - min_x, y - min_y) for x, y in pl] for pl in polylines]
    return norm, max(xs) - min_x, max(ys) - min_y


def max_line_width(canvas_w_mm: float, inset_mm: float) -> float:
    """Widest a label line may be: the canvas minus the margin on both sides."""
    return max(canvas_w_mm - 2 * inset_mm, 0.0)


def _wrap_text(text: str, font: str, size_mm: float, max_width_mm: float) -> list[str]:
    """Greedy word-wrap ``text`` into lines whose drawn width is <= ``max_width_mm``.

    Breaks at spaces; a single word wider than the limit is hard-broken between
    characters. Runs of spaces inside a line are preserved.
    """
    def fits(s: str) -> bool:
        r = _render_line(s, font, size_mm)
        return r is None or r[1] <= max_width_mm

    lines: list[str] = []
    current = ""
    for token in re.findall(r"\S+\s*", text):
        if fits((current + token).rstrip()):
            current += token
            continue
        if current:
            lines.append(current.rstrip())
            current = ""
        word = token.rstrip()
        while len(word) > 1 and not fits(word):
            k = max((i for i in range(1, len(word)) if fits(word[:i])), default=1)
            lines.append(word[:k])
            word = word[k:]
        current = word + token[len(token.rstrip()):]
    if current.strip():
        lines.append(current.rstrip())
    return lines


def render_rows(
    specs: list[RowSpec], font: str, max_width_mm: float | None = None
) -> list[RenderedRow] | None:
    """Render each row's single-stroke geometry. None if nothing to draw.

    A row wider than ``max_width_mm`` (if given and > 0) is wrapped onto several
    lines, each becoming its own ``RenderedRow`` with the row's size and role.
    """
    wrap = max_width_mm is not None and max_width_mm > 0
    rendered: list[RenderedRow] = []
    for spec in specs:
        if not spec.text.strip() or spec.size_mm <= 0:
            continue
        lines = (_wrap_text(spec.text, font, spec.size_mm, max_width_mm)
                 if wrap else [spec.text])
        for line in lines:
            result = _render_line(line, font, spec.size_mm)
            if result is None:
                continue
            polylines, width, height = result
            rendered.append(RenderedRow(polylines, spec.size_mm, width, height,
                                        spec.is_title))
    return rendered or None


def _emit_row(row: RenderedRow, tx: float, ty: float,
              canvas_h_mm: float) -> list[LineString]:
    """Place one normalized row at (tx, ty) in y-down mm and flip to y-up strokes."""
    return [
        LineString([(tx + x, canvas_h_mm - (ty + y)) for x, y in pl])
        for pl in row.polylines
    ]


def _stack(rows: list[RenderedRow], line_spacing: float) -> tuple[list[float], float, float]:
    """Top offset of each row when stacked top-to-top by ``size_mm * line_spacing``.

    Returns (tops, block_w, block_h).
    """
    tops: list[float] = []
    y = 0.0
    for r in rows:
        tops.append(y)
        y += r.size_mm * line_spacing
    return tops, max(r.width for r in rows), tops[-1] + rows[-1].height


def _body_layout(
    body: list[RenderedRow], config: LabelConfig,
    canvas_w_mm: float, canvas_h_mm: float, inset_mm: float,
) -> tuple[list[float], float, float, float, float, float]:
    """Geometry of the anchored body block, in y-down mm.

    Returns (row_tops, tx0, ty0, block_w, block_h, hx): the per-row top offsets
    within the block, the block's top-left origin, its size, and the horizontal
    anchor fraction ``hx`` (0 left / 0.5 center / 1 right). Shared by
    ``place_rows`` (to draw the rows) and ``obstacle_boxes`` (to report the block
    footprint) so the two never drift.
    """
    tops, block_w, block_h = _stack(body, config.line_spacing)

    hx, hy = _ANCHORS.get(config.position, (0.0, 1.0))
    avail_w = max(canvas_w_mm - 2 * inset_mm, 0.0)
    avail_h = max(canvas_h_mm - 2 * inset_mm, 0.0)
    tx0 = inset_mm + hx * (avail_w - block_w) + config.offset_x_mm
    ty0 = inset_mm + hy * (avail_h - block_h) - config.offset_y_mm
    return tops, tx0, ty0, block_w, block_h, hx


def place_rows(
    rendered: list[RenderedRow] | None,
    config: LabelConfig,
    canvas_w_mm: float,
    canvas_h_mm: float,
    inset_mm: float,
) -> list[LineString]:
    """Place the label and flip it to y-up mm strokes.

    The title (nickname) is centered across the full canvas width and pinned to
    the top edge (inset by ``inset_mm``); if it wrapped, its lines stack downward
    from there. The body rows stack top-to-top by
    ``size_mm * line_spacing`` into a block anchored inside the canvas minus
    ``inset_mm`` at ``config.position`` and nudged by the config offsets
    (+x right, +y up); each body row is aligned within the block to match the
    block's horizontal position (left edge for a left anchor, centered for a
    center anchor, right edge for a right anchor).
    """
    if not rendered:
        return []

    strokes: list[LineString] = []

    # Title: each line centered on the canvas, stacked down from the top edge.
    title = [r for r in rendered if r.is_title]
    if title:
        tops, _, _ = _stack(title, config.line_spacing)
        for r, top in zip(title, tops):
            strokes += _emit_row(r, (canvas_w_mm - r.width) / 2, inset_mm + top,
                                 canvas_h_mm)

    # Body block: stacked and anchored at the chosen position.
    body = [r for r in rendered if not r.is_title]
    if body:
        tops, tx0, ty0, block_w, _, hx = _body_layout(
            body, config, canvas_w_mm, canvas_h_mm, inset_mm)
        for r, top in zip(body, tops):
            x_off = hx * (block_w - r.width)
            strokes += _emit_row(r, tx0 + x_off, ty0 + top, canvas_h_mm)

    return strokes


def obstacle_boxes(
    rendered: list[RenderedRow] | None,
    config: LabelConfig,
    canvas_w_mm: float,
    canvas_h_mm: float,
    inset_mm: float,
) -> list[tuple[float, float, float, float]]:
    """Rectangles the placed label occupies, (minx, miny, maxx, maxy) in y-up mm.

    One box for the top-center title and one for the anchored body block, matching
    exactly what ``place_rows`` draws. The Roads tab feeds these to ``layout`` so
    the road is fit into the space the label leaves free.
    """
    if not rendered:
        return []

    boxes: list[tuple[float, float, float, float]] = []

    # Title: centered on the canvas, at the top edge (y-down [inset, inset+h]);
    # a wrapped title is one box around all its lines.
    title = [r for r in rendered if r.is_title]
    if title:
        _, title_w, title_h = _stack(title, config.line_spacing)
        x0 = (canvas_w_mm - title_w) / 2
        boxes.append((x0, canvas_h_mm - inset_mm - title_h,
                      x0 + title_w, canvas_h_mm - inset_mm))

    # Body block: the anchored, stacked rows (y-down [ty0, ty0+block_h]).
    body = [r for r in rendered if not r.is_title]
    if body:
        _, tx0, ty0, block_w, block_h, _ = _body_layout(
            body, config, canvas_w_mm, canvas_h_mm, inset_mm)
        boxes.append((tx0, canvas_h_mm - (ty0 + block_h),
                      tx0 + block_w, canvas_h_mm - ty0))

    return boxes


def render_label(
    metadata: RoadMetadata,
    road: ExtractedRoad | None,
    config: LabelConfig,
    canvas_w_mm: float,
    canvas_h_mm: float,
    inset_mm: float,
) -> list[LineString]:
    """One-shot convenience: metadata + config -> placed label strokes (y-up mm).

    The Roads tab uses the three-step form for caching; this is for spikes/tests.
    """
    if not config.enabled:
        return []
    rows = build_rows(metadata, road, config)
    rendered = render_rows(rows, config.font, max_line_width(canvas_w_mm, inset_mm))
    return place_rows(rendered, config, canvas_w_mm, canvas_h_mm, inset_mm)
