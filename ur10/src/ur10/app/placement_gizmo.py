"""PlacementGizmo: interactive move/resize/rotate of an SVG within a fixed
physical canvas rectangle, for the UR10 Control tab.

Deliberately NOT an extension of PreviewCanvas (canvas.py) -- that class's
identity is "auto-fit whatever data is loaded to the drawlist, every redraw,"
which is incompatible with "fixed canvas rectangle, the drawing may float or
extend beyond it." This reuses PreviewCanvas's pure, DPG-state-free helpers
(load_svg_polylines, polyline_is_dot, detect_dots) instead of its class.

Rendering uses a single GPU-side matrix transform (draw_node + apply_transform)
rather than re-blitting every point in Python on each drag tick, so dragging
stays smooth regardless of how many points the SVG has -- confirmed available
on a plain dpg.drawlist (not just dpg.plot) via Dear PyGui's own demo.py
("Draw Nodes & 3D transforms").

Two coordinate systems meet here: canvas-local mm (0,0 = canvas's canonical
top-left, x right, y down -- matching SVG convention) and screen pixels within
this widget's own drawlist. `_fit_params`/`_canvas_mm_to_screen`/
`_screen_to_canvas_mm` convert between them; the conversion matches
canvas.make_tf's arithmetic (aspect-preserving fit with padding) so this
gizmo's "canvas fits the drawlist" behavior looks consistent with every other
preview canvas in the app, even though it's a separate implementation.
"""

from __future__ import annotations

import math

import dearpygui.dearpygui as dpg

from robot.placement import Placement, rotate_about_point
from robot.svg_parser import get_svg_size_mm
from .canvas import load_svg_polylines, polyline_is_dot, detect_dots
from .theme import CANVAS_BG, PAPER_EDGE, INK, C_STOP

_PAD_PX = 28            # match canvas.make_tf's padding, for visual consistency
_HANDLE_HIT_PX = 10.0   # hit-test radius for corner/rotate handles
_HANDLE_DRAW_PX = 5.0
_ROTATE_OFFSET_PX = 26  # how far above the top edge the rotate handle sits
_MIN_SCALE = 0.02

# Dot radius in LOCAL (pre-transform) units, for dithered-SVG dots drawn inside
# the geometry draw_node. This must NOT be computed as a function of fit_scale
# (e.g. "1.6 / fit_scale" to target a constant on-screen size) -- empirically,
# dpg.draw_circle silently fails to rasterize ANYTHING (regardless of segments)
# once its raw, pre-transform radius drops below ~1.0; at large window sizes
# fit_scale grows enough to push a fit_scale-compensated radius under that
# floor, and the dots vanish while the boundary rect and polylines (whose
# thickness degrades gracefully via anti-aliasing, not a hard cutoff) still
# render fine. A fixed, safely-large local radius sidesteps the floor; the
# enclosing transform still scales it with the canvas/placement normally, so
# dots get proportionally bigger/smaller as the drawing is resized, same as
# line thickness does.
_DOT_RADIUS_MM = 1.8


class PlacementGizmo:
    def __init__(self, tag):
        self.tag = tag
        self.w = 700
        self.h = 560
        self.canvas_w_mm = 297.0
        self.canvas_h_mm = 210.0

        self.local_polylines = []   # [(is_dot, [(x_mm, y_mm), ...])], pre-centered at local (0, 0)
        self.local_w_mm = 0.0
        self.local_h_mm = 0.0
        self.is_dots = False

        self.placement = Placement.fit_to_canvas(self.canvas_w_mm, self.canvas_h_mm)
        self.on_change = None   # callback(Placement) -> None; fired on every live change

        self._geometry_node = None
        self._boundary_tag = f"{self.tag}__boundary"
        self._handles_layer_tag = f"{self.tag}__handles"
        self._dirty = True
        self._out_of_bounds = False

        self._drag_mode = None            # None | "move" | "resize" | "rotate"
        self._drag_start_mouse_px = None
        self._drag_start_placement = None
        self._drag_pivot_mm = None
        self._drag_start_dist_mm = None
        self._drag_start_angle_deg = None

    # ------------------------------------------------------------------ #
    # Construction
    # ------------------------------------------------------------------ #
    def build(self):
        with dpg.drawlist(width=self.w, height=self.h, tag=self.tag):
            pass
        with dpg.handler_registry():
            dpg.add_mouse_down_handler(button=dpg.mvMouseButton_Left, callback=self._on_mouse_down)
            dpg.add_mouse_drag_handler(button=dpg.mvMouseButton_Left, threshold=0, callback=self._on_mouse_drag)
            dpg.add_mouse_release_handler(button=dpg.mvMouseButton_Left, callback=self._on_mouse_release)
        self._full_redraw()

    # ------------------------------------------------------------------ #
    # Loading / configuration
    # ------------------------------------------------------------------ #
    def load_svg(self, path):
        """Load an SVG, resetting placement to Fit-to-Canvas. Returns
        (ok, is_dots) -- ok=False if the file has no drawable geometry."""
        svg_w, svg_h, min_x, min_y = get_svg_size_mm(path)
        polylines = load_svg_polylines(path)
        if svg_w <= 0 or svg_h <= 0 or not polylines:
            return False, False

        scale_factor = min(self.canvas_w_mm / svg_w, self.canvas_h_mm / svg_h)
        self.local_w_mm = svg_w * scale_factor
        self.local_h_mm = svg_h * scale_factor
        half_w, half_h = self.local_w_mm / 2.0, self.local_h_mm / 2.0

        is_dots = detect_dots(polylines, polyline_is_dot)
        self.is_dots = is_dots
        local = []
        for pl in polylines:
            pts_mm = [((x - min_x) * scale_factor - half_w, (y - min_y) * scale_factor - half_h)
                      for x, y in pl]
            local.append((is_dots or polyline_is_dot(pl), pts_mm))
        self.local_polylines = local

        self.placement = Placement.fit_to_canvas(self.canvas_w_mm, self.canvas_h_mm)
        self._full_redraw()
        return True, is_dots

    def set_canvas_size(self, canvas_w_mm, canvas_h_mm):
        if canvas_w_mm <= 0 or canvas_h_mm <= 0:
            return
        self.canvas_w_mm, self.canvas_h_mm = canvas_w_mm, canvas_h_mm
        self._full_redraw()

    def set_placement(self, placement: Placement):
        self.placement = placement
        self._dirty = True

    def fit_to_canvas(self):
        self.set_placement(Placement.fit_to_canvas(self.canvas_w_mm, self.canvas_h_mm))
        self._notify_change()

    # ------------------------------------------------------------------ #
    # Sizing (duck-types PreviewCanvas.resize for BaseTab.relayout)
    # ------------------------------------------------------------------ #
    def resize(self, w, h):
        self.w = max(int(w), 120)
        self.h = max(int(h), 120)
        if dpg.does_item_exist(self.tag):
            dpg.configure_item(self.tag, width=self.w, height=self.h)
        self._full_redraw()

    # ------------------------------------------------------------------ #
    # Canvas-mm <-> screen-px (matches canvas.make_tf's fit arithmetic)
    # ------------------------------------------------------------------ #
    def _fit_params(self):
        span_x = self.canvas_w_mm or 1.0
        span_y = self.canvas_h_mm or 1.0
        scale = min((self.w - 2 * _PAD_PX) / span_x, (self.h - 2 * _PAD_PX) / span_y)
        off_x = (self.w - span_x * scale) / 2.0
        off_y = (self.h - span_y * scale) / 2.0
        return scale, off_x, off_y

    def _canvas_mm_to_screen(self, x_mm, y_mm):
        scale, off_x, off_y = self._fit_params()
        return off_x + x_mm * scale, off_y + y_mm * scale

    def _screen_to_canvas_mm(self, sx, sy):
        scale, off_x, off_y = self._fit_params()
        return (sx - off_x) / scale, (sy - off_y) / scale

    def _mouse_screen_pos(self):
        """Mouse position in this drawlist's local pixel space, valid even once
        the cursor leaves the drawlist's own rect mid-drag (e.g. resizing past
        the canvas edge) -- unlike get_drawing_mouse_pos()."""
        mx, my = dpg.get_mouse_pos(local=False)
        rx, ry = dpg.get_item_rect_min(self.tag)
        return mx - rx, my - ry

    # ------------------------------------------------------------------ #
    # Rendering
    # ------------------------------------------------------------------ #
    def _full_redraw(self):
        """Rebuild everything: paper background, boundary rect, geometry
        draw_node. Only called on resize, canvas-size change, or a new SVG
        load -- never during a drag (see on_frame/_apply_dirty)."""
        if not dpg.does_item_exist(self.tag):
            return
        dpg.delete_item(self.tag, children_only=True)

        dpg.draw_rectangle([0, 0], [self.w, self.h], fill=CANVAS_BG, color=CANVAS_BG, parent=self.tag)
        p0 = self._canvas_mm_to_screen(0, 0)
        p1 = self._canvas_mm_to_screen(self.canvas_w_mm, self.canvas_h_mm)
        dpg.draw_rectangle(p0, p1, color=PAPER_EDGE, thickness=1.5,
                           tag=self._boundary_tag, parent=self.tag)

        fit_scale, _, _ = self._fit_params()
        line_px = 1.1 / max(fit_scale, 1e-6)
        with dpg.draw_node(parent=self.tag) as node:
            for is_dot, pts in self.local_polylines:
                if is_dot:
                    dpg.draw_circle(pts[0], _DOT_RADIUS_MM, fill=INK, color=INK)
                elif len(pts) >= 2:
                    dpg.draw_polyline(pts, color=INK, thickness=line_px)
        self._geometry_node = node

        with dpg.draw_layer(parent=self.tag, tag=self._handles_layer_tag):
            pass

        self._dirty = True
        self._apply_dirty()

    def _apply_dirty(self):
        """Cheap per-dirty-frame update: the geometry's transform matrix, the
        handle glyphs, and the out-of-bounds flag. Never touches the
        (expensive-to-rebuild) geometry itself."""
        if self._geometry_node is None or not dpg.does_item_exist(self.tag):
            self._dirty = False
            return
        fit_scale, off_x, off_y = self._fit_params()
        p = self.placement
        dpg.apply_transform(
            self._geometry_node,
            dpg.create_translation_matrix([off_x, off_y])
            * dpg.create_scale_matrix([fit_scale, fit_scale])
            * dpg.create_translation_matrix([p.center_x_mm, p.center_y_mm])
            * dpg.create_rotation_matrix(math.radians(p.rotation_deg), [0, 0, -1])
            * dpg.create_scale_matrix([p.scale, p.scale]),
        )
        self._update_out_of_bounds_flag()
        self._redraw_handles()
        self._dirty = False

    def on_frame(self):
        if self._dirty:
            self._apply_dirty()

    # ------------------------------------------------------------------ #
    # Out-of-bounds flag
    # ------------------------------------------------------------------ #
    def _update_out_of_bounds_flag(self):
        corners = self._corner_points_mm()
        out = any(x < 0 or x > self.canvas_w_mm or y < 0 or y > self.canvas_h_mm
                  for x, y in corners)
        if out != self._out_of_bounds:
            self._out_of_bounds = out
            if dpg.does_item_exist(self._boundary_tag):
                dpg.configure_item(self._boundary_tag, color=C_STOP if out else PAPER_EDGE)

    # ------------------------------------------------------------------ #
    # Handle geometry (canvas-local mm)
    # ------------------------------------------------------------------ #
    def _corner_points_mm(self):
        """[Top Left, Top Right, Bottom Right, Bottom Left] of the placed
        drawing's (rotated) bounding box, in canvas-local mm."""
        half_w = (self.local_w_mm * self.placement.scale) / 2.0
        half_h = (self.local_h_mm * self.placement.scale) / 2.0
        local = [(-half_w, -half_h), (half_w, -half_h), (half_w, half_h), (-half_w, half_h)]
        out = []
        for lx, ly in local:
            rx, ry = rotate_about_point(lx, ly, 0.0, 0.0, self.placement.rotation_deg)
            out.append((self.placement.center_x_mm + rx, self.placement.center_y_mm + ry))
        return out

    def _rotate_handle_point_mm(self):
        half_h = (self.local_h_mm * self.placement.scale) / 2.0
        fit_scale, _, _ = self._fit_params()
        offset_mm = _ROTATE_OFFSET_PX / max(fit_scale, 1e-6)
        lx, ly = 0.0, -(half_h + offset_mm)
        rx, ry = rotate_about_point(lx, ly, 0.0, 0.0, self.placement.rotation_deg)
        return self.placement.center_x_mm + rx, self.placement.center_y_mm + ry

    def _redraw_handles(self):
        if not dpg.does_item_exist(self._handles_layer_tag):
            return
        dpg.delete_item(self._handles_layer_tag, children_only=True)
        if not self.local_polylines:
            return
        layer = self._handles_layer_tag
        corners = [self._canvas_mm_to_screen(*p) for p in self._corner_points_mm()]
        for cx, cy in corners:
            dpg.draw_rectangle([cx - _HANDLE_DRAW_PX, cy - _HANDLE_DRAW_PX],
                               [cx + _HANDLE_DRAW_PX, cy + _HANDLE_DRAW_PX],
                               color=INK, fill=CANVAS_BG, thickness=1.5, parent=layer)
        top_mid = ((corners[0][0] + corners[1][0]) / 2.0, (corners[0][1] + corners[1][1]) / 2.0)
        rot_screen = self._canvas_mm_to_screen(*self._rotate_handle_point_mm())
        dpg.draw_line(top_mid, rot_screen, color=INK, thickness=1.0, parent=layer)
        dpg.draw_circle(rot_screen, _HANDLE_DRAW_PX, color=INK, fill=CANVAS_BG, thickness=1.5, parent=layer)

    # ------------------------------------------------------------------ #
    # Interaction
    # ------------------------------------------------------------------ #
    def _notify_change(self):
        if self.on_change:
            self.on_change(self.placement)

    def _on_mouse_down(self, sender, app_data):
        if self._drag_mode is not None or not self.local_polylines:
            return
        if not dpg.does_item_exist(self.tag) or not dpg.is_item_hovered(self.tag):
            return
        mouse_px = self._mouse_screen_pos()

        rot_px = self._canvas_mm_to_screen(*self._rotate_handle_point_mm())
        if _dist(mouse_px, rot_px) <= _HANDLE_HIT_PX:
            self._begin_drag("rotate", mouse_px)
            return

        corners_mm = self._corner_points_mm()
        for i, c_mm in enumerate(corners_mm):
            if _dist(mouse_px, self._canvas_mm_to_screen(*c_mm)) <= _HANDLE_HIT_PX:
                self._begin_drag("resize", mouse_px, pivot_mm=corners_mm[(i + 2) % 4])
                return

        if self._point_in_drawing(mouse_px):
            self._begin_drag("move", mouse_px)

    def _point_in_drawing(self, mouse_px):
        mx_mm, my_mm = self._screen_to_canvas_mm(*mouse_px)
        dx, dy = mx_mm - self.placement.center_x_mm, my_mm - self.placement.center_y_mm
        lx, ly = rotate_about_point(dx, dy, 0.0, 0.0, -self.placement.rotation_deg)
        half_w = (self.local_w_mm * self.placement.scale) / 2.0
        half_h = (self.local_h_mm * self.placement.scale) / 2.0
        return abs(lx) <= half_w and abs(ly) <= half_h

    def _begin_drag(self, mode, mouse_px, pivot_mm=None):
        self._drag_mode = mode
        self._drag_start_mouse_px = mouse_px
        p = self.placement
        self._drag_start_placement = Placement(p.scale, p.rotation_deg, p.center_x_mm, p.center_y_mm)
        mx_mm, my_mm = self._screen_to_canvas_mm(*mouse_px)
        if mode == "resize":
            self._drag_pivot_mm = pivot_mm
            self._drag_start_dist_mm = math.hypot(mx_mm - pivot_mm[0], my_mm - pivot_mm[1])
        elif mode == "rotate":
            self._drag_start_angle_deg = math.degrees(
                math.atan2(my_mm - p.center_y_mm, mx_mm - p.center_x_mm))

    def _on_mouse_drag(self, sender, app_data):
        if self._drag_mode is None:
            return
        mouse_px = self._mouse_screen_pos()
        start = self._drag_start_placement
        mx_mm, my_mm = self._screen_to_canvas_mm(*mouse_px)

        if self._drag_mode == "move":
            fit_scale, _, _ = self._fit_params()
            sx0, sy0 = self._drag_start_mouse_px
            sx1, sy1 = mouse_px
            dx_mm = (sx1 - sx0) / max(fit_scale, 1e-6)
            dy_mm = (sy1 - sy0) / max(fit_scale, 1e-6)
            self.placement = Placement(start.scale, start.rotation_deg,
                                       start.center_x_mm + dx_mm, start.center_y_mm + dy_mm)

        elif self._drag_mode == "resize":
            pivot = self._drag_pivot_mm
            cur_dist = math.hypot(mx_mm - pivot[0], my_mm - pivot[1])
            ratio = (cur_dist / self._drag_start_dist_mm) if self._drag_start_dist_mm > 1e-6 else 1.0
            new_scale = max(_MIN_SCALE, start.scale * ratio)
            factor = (new_scale / start.scale) if start.scale > 1e-9 else 1.0
            new_cx = pivot[0] + (start.center_x_mm - pivot[0]) * factor
            new_cy = pivot[1] + (start.center_y_mm - pivot[1]) * factor
            self.placement = Placement(new_scale, start.rotation_deg, new_cx, new_cy)

        elif self._drag_mode == "rotate":
            cur_angle = math.degrees(math.atan2(my_mm - start.center_y_mm, mx_mm - start.center_x_mm))
            delta = cur_angle - self._drag_start_angle_deg
            self.placement = Placement(start.scale, start.rotation_deg + delta,
                                       start.center_x_mm, start.center_y_mm)

        self._dirty = True
        self._notify_change()

    def _on_mouse_release(self, sender, app_data):
        self._drag_mode = None


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])
