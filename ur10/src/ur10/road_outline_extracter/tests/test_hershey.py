"""Accent-aware Hershey layout (needs vpype; no network)."""

from __future__ import annotations

import numpy as np
from vpype_cli import execute

from road_outline_extracter import label
from road_outline_extracter.hershey import layout_line

FONT = "futural"
SIZE_MM = 4.0
PX_PER_MM = 96 / 25.4


def _bounds(strokes):
    pts = np.array([p for s in strokes for p in s])
    return pts.min(axis=0), pts.max(axis=0)


def test_ascii_matches_vpype_text_command():
    # Guard: plain ASCII must come out exactly as before the accent support.
    text = "Sa Calobra 12% max grade, 37.3415 -> -121.64"
    doc = execute(
        f'text -f "{FONT}" -s {SIZE_MM}mm -p 0mm 0mm "{text.replace("%", "%%")}"')
    expected = [[(p.real / PX_PER_MM, p.imag / PX_PER_MM) for p in arr]
                for lc in doc.layers.values() for arr in lc]
    got = layout_line(text, FONT, SIZE_MM)

    assert len(got) == len(expected)
    for g, e in zip(got, expected):
        assert np.allclose(np.array(g), np.array(e))


def test_n_tilde_is_drawn_not_dropped():
    assert _bounds(layout_line("España", FONT, SIZE_MM))[1][0] > \
        _bounds(layout_line("Espaa", FONT, SIZE_MM))[1][0]


def test_accent_sits_above_base_and_keeps_advance():
    base, accented = layout_line("n", FONT, SIZE_MM), layout_line("ñ", FONT, SIZE_MM)
    assert accented[:len(base)] == base          # base glyph untouched
    extra = accented[len(base):]
    assert extra                                 # the tilde
    assert _bounds(extra)[1][1] < _bounds(base)[0][1]   # y-down: above the n's top

    # The next glyph lands in the same place as after a plain "n".
    tail = len(layout_line("x", FONT, SIZE_MM))
    assert layout_line("ñx", FONT, SIZE_MM)[-tail:] == layout_line("nx", FONT, SIZE_MM)[-tail:]


def test_cedilla_hangs_below_base():
    base, accented = layout_line("c", FONT, SIZE_MM), layout_line("ç", FONT, SIZE_MM)
    assert _bounds(accented)[1][1] > _bounds(base)[1][1]


def test_inverted_question_mark_keeps_footprint():
    q, inv = layout_line("?", FONT, SIZE_MM), layout_line("¿", FONT, SIZE_MM)
    assert inv != q
    assert np.allclose(_bounds(inv)[0], _bounds(q)[0])
    assert np.allclose(_bounds(inv)[1], _bounds(q)[1])


def test_degree_sign_is_a_ring_hung_from_the_cap_line():
    (ring,) = layout_line("°", FONT, SIZE_MM)
    assert ring[0] == ring[-1]                                   # closed
    cap_top = _bounds(layout_line("H", FONT, SIZE_MM))[0][1]
    assert np.isclose(_bounds([ring])[0][1], cap_top)             # top at cap height
    assert _bounds([ring])[1][1] < _bounds(layout_line("H", FONT, SIZE_MM))[1][1]


def test_dms_string_is_fully_drawn():
    dms = "37°20'29.5\"N"
    assert len(layout_line(dms, FONT, SIZE_MM)) > len(layout_line("3720'29.5\"N", FONT, SIZE_MM))


def test_unsupported_characters_are_skipped():
    assert layout_line("a中b", FONT, SIZE_MM) == layout_line("ab", FONT, SIZE_MM)


def test_ligature_letters_fall_back_to_ascii():
    assert layout_line("Straße", FONT, SIZE_MM) == layout_line("Strasse", FONT, SIZE_MM)


def test_label_row_includes_accents():
    plain = label.render_rows([label.RowSpec("Espaa", SIZE_MM)], FONT)
    accented = label.render_rows([label.RowSpec("España", SIZE_MM)], FONT)
    assert accented[0].width > plain[0].width
