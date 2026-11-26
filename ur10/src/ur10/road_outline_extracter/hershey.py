"""Single-stroke Hershey text with Latin diacritics (n-tilde, e-acute, u-umlaut, ...).

vpype's bundled Hershey fonts only cover the 96 printable-ASCII glyphs, and its
``text`` command silently skips anything else -- so "Espana" with an n-tilde would
plot as "Espaa". This module lays a line out from vpype's own glyph tables (same
metrics, so plain ASCII text comes out identical) and builds the missing characters:

* an accented letter is NFKD-split into base letter + combining marks; the base
  glyph is drawn normally and each mark is drawn as a few strokes above/below it,
  sized from the font's own cap height so it suits any Hershey font;
* inverted ? and ! (Spanish) are ``?`` / ``!`` rotated 180 degrees, and the
  degree sign is a small ring at cap height (ASCII has none; used by DMS coords);
* letters with no decomposition fall back to ASCII stand-ins (sharp s -> ``ss``, ...);
* anything else (CJK, emoji, ...) is skipped, like vpype itself does.

Coordinates are y-down (vpype's glyph convention), in millimeters.
"""

from __future__ import annotations

import math
import unicodedata

Point = tuple[float, float]
Stroke = list[Point]
Bounds = tuple[float, float, float, float]  # (min_x, min_y, max_x, max_y)

# Letters with no Unicode decomposition (and typographic punctuation) -> ASCII.
_TRANSLIT = {
    "ß": "ss",                                                  # sharp s
    "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE",  # ligatures
    "ø": "o", "Ø": "O",                                    # o with stroke
    "ł": "l", "Ł": "L",                                    # l with stroke
    "đ": "d", "Đ": "D", "ð": "d", "Ð": "D",      # d with stroke, eth
    "þ": "th", "Þ": "Th",                                  # thorn
    "–": "-", "—": "-", "‐": "-", "−": "-",      # dashes, minus
    "‘": "'", "’": "'", "“": '"', "”": '"',      # curly quotes
}
_INVERTED = {"¿": "?", "¡": "!"}  # inverted question / exclamation mark
_BELOW = {0x0327, 0x0328}                   # cedilla, ogonek; other marks sit above
_DOTTED = "ij"                              # letters whose own dot an accent replaces


def layout_line(text: str, font_name: str, size_mm: float) -> list[Stroke]:
    """One line of text as strokes, starting at x=0 (y-down mm, not re-centered)."""
    from vpype.text import _Font  # lazy: pulls in vpype

    font = _Font.get(font_name)
    h_ink = _bounds(_glyph(font, "H", 0.0)[0])   # cap height: accent/degree proportions
    cap_top, cap_h = h_ink[1], h_ink[3] - h_ink[1]

    strokes: list[Stroke] = []
    x = 0.0
    for ch, marks in _clusters(text):
        for i, c in enumerate(_TRANSLIT.get(ch, ch)):
            cluster, advance = _cluster(font, c, marks if i == 0 else [], x, cap_top, cap_h)
            strokes += cluster
            x += advance

    k = size_mm / font.max_height
    return [[(px * k, py * k) for px, py in s] for s in strokes]


def _clusters(text: str) -> list[tuple[str, list[str]]]:
    """Split into (base char, [combining marks]) groups."""
    clusters: list[tuple[str, list[str]]] = []
    for ch in unicodedata.normalize("NFKD", text):
        if clusters and unicodedata.combining(ch):
            clusters[-1][1].append(ch)
        else:
            clusters.append((ch, []))
    return clusters


def _glyph(font, ch: str, x: float) -> tuple[list[Stroke], float] | None:
    """Strokes + advance of one ASCII char, its advance box starting at ``x``."""
    index = ord(ch) - 32
    if not 0 <= index < 96:
        return None
    g = font.glyphs[index]
    dx = x - g.lt
    return [[(p.real + dx, p.imag) for p in line] for line in g.lines], g.rt - g.lt


def _degree(x: float, cap_top: float, u: float) -> tuple[list[Stroke], float]:
    """The degree sign: a small ring hung from the cap line. Returns (strokes, advance)."""
    r = 0.17 * u
    cx, cy = x + 0.3 * u, cap_top + r
    ring = [(cx + r * math.cos(k * math.pi / 4), cy + r * math.sin(k * math.pi / 4))
            for k in range(9)]
    return [ring], 0.6 * u


def _cluster(font, ch: str, marks: list[str], x: float, cap_top: float,
             cap_h: float) -> tuple[list[Stroke], float]:
    if ch == "°":
        return _degree(x, cap_top, cap_h)
    inverted = _INVERTED.get(ch)
    glyph = _glyph(font, inverted or ch, x)
    if glyph is None:
        return [], 0.0
    strokes, advance = glyph

    ink = _bounds(strokes)
    if ink is None:  # a space: nothing to hang marks on
        return strokes, advance
    if inverted:
        cx, cy = (ink[0] + ink[2]) / 2, (ink[1] + ink[3]) / 2
        strokes = [[(2 * cx - px, 2 * cy - py) for px, py in s] for s in strokes]
    if ch in _DOTTED and any(ord(m) not in _BELOW for m in marks):
        strokes = _drop_dot(strokes)

    for mark in marks:
        extra = _mark_strokes(ord(mark), _bounds(strokes), cap_h)
        if extra:
            strokes = strokes + extra
    return strokes, advance


def _drop_dot(strokes: list[Stroke]) -> list[Stroke]:
    """Remove the strokes sitting wholly above the stem (the dot of i / j)."""
    stem = max(strokes, key=_stroke_height)
    stem_top = min(py for _, py in stem)
    return [s for s in strokes if max(py for _, py in s) >= stem_top]


def _stroke_height(stroke: Stroke) -> float:
    ys = [py for _, py in stroke]
    return max(ys) - min(ys)


def _bounds(strokes: list[Stroke]) -> Bounds | None:
    pts = [p for s in strokes for p in s]
    if not pts:
        return None
    xs = [px for px, _ in pts]
    ys = [py for _, py in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _dot(x: float, y: float, u: float) -> Stroke:
    # A short tick rather than a zero-length stroke, so it survives as a visible mark.
    return [(x, y - 0.06 * u), (x, y + 0.06 * u)]


def _mark_strokes(mark: int, ink: Bounds, u: float) -> list[Stroke] | None:
    """Strokes for one combining mark (a code point) placed around ``ink``.

    None if unsupported. ``u`` is the font's cap height. Marks above sit a small
    gap over the ink top (y-down, so "higher" means smaller y); marks below hang
    from the ink bottom.
    """
    x0, y0, x1, y1 = ink
    cx = (x0 + x1) / 2
    a, h, gap = 0.20 * u, 0.24 * u, 0.14 * u
    hi, lo = y0 - gap - h, y0 - gap
    mid = (hi + lo) / 2

    if mark == 0x0300:  # grave
        return [[(cx - 0.6 * a, hi), (cx + 0.4 * a, lo)]]
    if mark == 0x0301:  # acute
        return [[(cx - 0.4 * a, lo), (cx + 0.6 * a, hi)]]
    if mark == 0x030B:  # double acute
        return [[(cx + d - 0.25 * a, lo), (cx + d + 0.35 * a, hi)]
                for d in (-0.6 * a, 0.6 * a)]
    if mark == 0x0302:  # circumflex
        return [[(cx - 0.7 * a, lo), (cx, hi), (cx + 0.7 * a, lo)]]
    if mark == 0x030C:  # caron
        return [[(cx - 0.7 * a, hi), (cx, lo), (cx + 0.7 * a, hi)]]
    if mark == 0x0303:  # tilde: one period of a sine wave
        n = 8
        return [[(cx - a + 2 * a * i / n, mid - 0.4 * h * math.sin(2 * math.pi * i / n))
                 for i in range(n + 1)]]
    if mark == 0x0304:  # macron
        return [[(cx - 0.7 * a, mid), (cx + 0.7 * a, mid)]]
    if mark == 0x0306:  # breve
        return [[(cx - 0.7 * a, hi), (cx - 0.4 * a, lo), (cx + 0.4 * a, lo),
                 (cx + 0.7 * a, hi)]]
    if mark == 0x0307:  # dot above
        return [_dot(cx, mid, u)]
    if mark == 0x0308:  # diaeresis
        return [_dot(cx - 0.8 * a, mid, u), _dot(cx + 0.8 * a, mid, u)]
    if mark == 0x030A:  # ring
        r = h / 2
        return [[(cx + r * math.cos(k * math.pi / 4), mid + r * math.sin(k * math.pi / 4))
                 for k in range(9)]]
    if mark == 0x0327:  # cedilla
        return [[(cx, y1), (cx + 0.5 * a, y1 + 0.5 * h), (cx + 0.3 * a, y1 + h),
                 (cx - 0.5 * a, y1 + 1.1 * h)]]
    if mark == 0x0328:  # ogonek
        return [[(x1 - 0.2 * a, y1), (x1 - 0.5 * a, y1 + 0.6 * h), (x1 + 0.3 * a, y1 + h)]]
    return None
