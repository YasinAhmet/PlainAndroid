"""The map: one view for both modes. Tiles below, then lines, dots and labels of what is open in the side panel."""
from array import array
from math import cos, floor, log2, pi, radians

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, GObject, Graphene, Gsk, Gtk, Pango  # noqa: E402

from . import geo, native, style  # noqa: E402

MIN_Z, MAX_Z = 3.0, 20.0


def rgba(c, a=1.0):
    r = Gdk.RGBA()
    r.red, r.green, r.blue, r.alpha = (c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255, a
    return r


def rect(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


def texture(w, h, data, mode):
    f, n = {"RGB": (Gdk.MemoryFormat.R8G8B8, 3), "RGBA": (Gdk.MemoryFormat.R8G8B8A8, 4), "BGRA": (Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED, 4)}[mode]
    return Gdk.MemoryTexture.new(w, h, f, GLib.Bytes.new(data), w * n)


class Line:
    """Drawn over the map. [parts]: flat lon, lat arrays."""

    def __init__(self, parts, color, width=4.0, casing=True, dashed=False, alpha=1.0):
        self.parts = [array("d", (c for i in range(0, len(p) - 1, 2) for c in (geo.mx(p[i]), geo.my(p[i + 1])))) for p in parts]
        self.color, self.width, self.casing, self.dashed, self.alpha = color, width, casing, dashed, alpha


class Dot:
    def __init__(self, lat, lon, color, r=4.0, ring=0xFFFFFF, label=None, min_z=0):
        self.x, self.y, self.color, self.r, self.ring, self.label, self.min_z = geo.mx(lon), geo.my(lat), color, r, ring, label, min_z


class MapView(Gtk.Widget):
    __gtype_name__ = "PlainMapView"
    __gsignals__ = {
        "moved": (GObject.SignalFlags.RUN_FIRST, None, ()),  # the view shows another place or zoom
        "tapped": (GObject.SignalFlags.RUN_FIRST, None, (float, float, float, float)),  # lat, lon, x, y
        "menu": (GObject.SignalFlags.RUN_FIRST, None, (float, float, float, float)),
        "hover": (GObject.SignalFlags.RUN_FIRST, None, (float, float)),
        "dot-dragged": (GObject.SignalFlags.RUN_FIRST, None, (int, float, float, bool)),  # its number, lat, lon, let go
    }

    def __init__(self, tiles, lon, lat, zoom):
        super().__init__(hexpand=True, vexpand=True, focusable=True, overflow=Gtk.Overflow.HIDDEN)
        self.tiles = tiles
        self.x, self.y, self.zoom = geo.mx(lon), geo.my(lat), min(MAX_Z, max(MIN_Z, zoom))
        self.layers = ["STREETS", "CITY"]
        self.lines, self.dots, self.circle, self.mark = [], [], None, None
        self.extras = []  # the plugins that draw on the map and answer the pointer
        self.finds = None  # the search results (finder.Pins), before the plugins
        self.hand = 0  # counts what the user did to the view, unlike what the app did
        self.fade = False
        self.drag_dots = False  # the dots are a plan's points and can be moved
        self.paths, self.text = {}, {}
        self.anim = None
        self.pointer = None
        self._press = self._dragging = None
        self.line_scale = 1.0
        self.set_accessible_role(Gtk.AccessibleRole.IMG)

        drag = Gtk.GestureDrag(button=1)
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag)
        drag.connect("drag-end", self._drag_end)
        self.add_controller(drag)
        for button, fn in ((1, self._click), (3, self._menu)):
            c = Gtk.GestureClick(button=button)
            c.connect("released" if button == 1 else "pressed", fn)
            self.add_controller(c)
            if button == 1:
                c.group(drag)
        pinch = Gtk.GestureZoom()
        pinch.connect("begin", lambda *_: setattr(self, "_pinch", self.zoom))
        pinch.connect("scale-changed", self._pinched)
        self.add_controller(pinch)
        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        scroll.connect("scroll", self._scroll)
        self.add_controller(scroll)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._motion)
        motion.connect("leave", lambda *_: self._left())
        self.add_controller(motion)
        key = Gtk.EventControllerKey()
        key.connect("key-pressed", self._key)
        self.add_controller(key)

    # ---- geometry
    @property
    def world(self):
        """The world's width in units."""
        return 256.0 * 2.0 ** self.zoom

    @property
    def center(self):
        return geo.lat(self.y), geo.lon(self.x)

    def to_screen(self, x, y):
        w = self.world
        return (x - self.x) * w + self.get_width() / 2, (y - self.y) * w + self.get_height() / 2

    def at(self, sx, sy):
        """(lat, lon) under a point of the widget."""
        w = self.world
        return geo.lat(self.y + (sy - self.get_height() / 2) / w), geo.lon(self.x + (sx - self.get_width() / 2) / w)

    def bbox(self):
        (n, w), (s, e) = self.at(0, 0), self.at(self.get_width(), self.get_height())
        return w, s, e, n

    def meters_per_px(self):
        return geo.meters_per_unit(geo.lat(self.y)) / self.world

    # ---- moving
    def _set(self, x, y, zoom):
        self.zoom = min(MAX_Z, max(MIN_Z, zoom))
        self.x, self.y = x % 1.0, min(1.0, max(0.0, y))
        self.queue_draw()
        self.emit("moved")

    def stop(self):
        if self.anim:
            self.remove_tick_callback(self.anim)
            self.anim = None

    def _animate(self, step, ms):
        """[step](0…1) every frame."""
        self.stop()
        if not self.get_mapped() or not self.get_settings().get_property("gtk-enable-animations"):
            step(1.0)
            return
        start = GLib.get_monotonic_time()

        def tick(*_):
            t = min(1.0, (GLib.get_monotonic_time() - start) / 1000 / ms)
            step(1 - (1 - t) ** 3)
            if t >= 1:
                self.anim = None
                return GLib.SOURCE_REMOVE
            return GLib.SOURCE_CONTINUE
        self.anim = self.add_tick_callback(tick)

    def zoom_at(self, zoom, sx=None, sy=None, animate=True):
        """Zooms around a point of the widget (its middle by default)."""
        zoom = min(MAX_Z, max(MIN_Z, zoom))
        dx, dy = (sx if sx is not None else self.get_width() / 2) - self.get_width() / 2, (sy if sy is not None else self.get_height() / 2) - self.get_height() / 2
        px, py, z0 = self.x + dx / self.world, self.y + dy / self.world, self.zoom

        def step(t):
            z = z0 + (zoom - z0) * t if t < 1 else zoom
            w = 256.0 * 2.0 ** z
            self._set(px - dx / w, py - dy / w, z)
        self.goal = zoom
        if animate:
            self._animate(step, 180)
        else:
            self.stop()
            step(1.0)

    def zoom_by(self, d):
        self.zoom_at(round((self.goal if self.anim else self.zoom) * 2) / 2 + d)

    goal = 0.0

    def go(self, lat, lon, zoom=None):
        """Flies to a place."""
        x0, y0, z0 = self.x, self.y, self.zoom
        x1, y1, z1 = geo.mx(lon), geo.my(lat), zoom if zoom is not None else self.zoom
        far = max(abs(x1 - x0), abs(y1 - y0)) * self.world > 4 * max(self.get_width(), self.get_height(), 1)
        self.goal = z1
        if far:
            self.stop()
            self._set(x1, y1, z1)
        else:
            self._animate(lambda t: self._set(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, z0 + (z1 - z0) * t), 260)

    def fit(self, box, max_zoom=17.0):
        """Shows all of a (west, south, east, north) box."""
        x0, y0, x1, y1 = geo.mx(box[0]), geo.my(box[3]), geo.mx(box[2]), geo.my(box[1])
        w, h = max(self.get_width(), 200) - 90, max(self.get_height(), 200) - 90
        z = min(log2(w / 256 / max(x1 - x0, 1e-9)), log2(h / 256 / max(y1 - y0, 1e-9)), max_zoom)
        self.go(geo.lat((y0 + y1) / 2), geo.lon((x0 + x1) / 2), max(MIN_Z, floor(z * 2) / 2))

    # ---- input
    def _dot_at(self, sx, sy):
        best, bd = None, 14.0 ** 2
        for i, d in enumerate(self.dots):
            x, y = self.to_screen(d.x, d.y)
            if (r := (x - sx) ** 2 + (y - sy) ** 2) < bd:
                best, bd = i, r
        return best

    def _drag_begin(self, g, sx, sy):
        self.stop()
        self.grab_focus()
        self._press = self.x, self.y
        self._dragging = self._dot_at(sx, sy) if self.drag_dots else None
        self._start, self._moved, self._press_on = (sx, sy), False, True

    def _drag(self, g, dx, dy):
        if not self._moved and dx * dx + dy * dy < 25:
            return
        self._moved = True
        if self._dragging is not None:
            self.emit("dot-dragged", self._dragging, *self.at(self._start[0] + dx, self._start[1] + dy), False)
            return
        self.set_cursor_from_name("grabbing")
        self.hand += 1
        self._set(self._press[0] - dx / self.world, self._press[1] - dy / self.world, self.zoom)

    def _drag_end(self, g, dx, dy):
        self._press_on = False
        if self._moved and self._dragging is not None:
            self.emit("dot-dragged", self._dragging, *self.at(self._start[0] + dx, self._start[1] + dy), True)
        self._dragging = None
        self.set_cursor(None)

    _start, _moved, _press_on = (0, 0), False, False

    def _click(self, g, n, sx, sy):
        if self._moved:
            return
        if n == 2 and not self.drag_dots:
            self.zoom_at(self.zoom + 1, sx, sy)
        elif n == 1 and not (self.finds and self.finds.tap(sx, sy)) and not any([e.tap(sx, sy) for e in self.extras]):
            self.emit("tapped", *self.at(sx, sy), sx, sy)

    def _menu(self, g, n, sx, sy):
        self.emit("menu", *self.at(sx, sy), sx, sy)

    def _scroll(self, c, dx, dy):
        sx, sy = self.pointer or (self.get_width() / 2, self.get_height() / 2)
        self.hand += 1
        if c.get_unit() == Gdk.ScrollUnit.SURFACE:  # a touchpad: two fingers move, with Ctrl they zoom
            if c.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
                self.zoom_at(self.zoom - dy / 60, sx, sy, False)
            else:
                self.stop()
                self._set(self.x + dx / self.world, self.y + dy / self.world, self.zoom)
        elif dy:
            z = self.goal if self.anim else self.zoom
            self.zoom_at(round((z - 0.5 * dy) * 2) / 2 if abs(dy) >= 1 else z - 0.5 * dy, sx, sy)
        return True

    def _pinched(self, g, k):
        ok, x, y = g.get_bounding_box_center()
        if k > 0:
            self.hand += 1
            self.zoom_at(self._pinch + log2(k), x if ok else None, y if ok else None, False)

    def _motion(self, c, x, y):
        self.pointer = x, y
        self.emit("hover", *self.at(x, y))
        if not self._press_on:
            on = self.finds and self.finds.hover(x, y)
            for e in self.extras:
                e.hover(*(None, None) if on else (x, y))
            if on:  # the extras may have changed it
                self.set_cursor_from_name("pointer")

    def _left(self):
        self.pointer = None
        if self.finds:
            self.finds.hover(None, None)
        for e in self.extras:
            e.hover(None, None)

    def _key(self, c, key, code, state):
        if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            return False
        step = 120 / self.world
        move = {Gdk.KEY_Left: (-1, 0), Gdk.KEY_Right: (1, 0), Gdk.KEY_Up: (0, -1), Gdk.KEY_Down: (0, 1)}.get(key)
        if move:
            self.stop()
            self.hand += 1
            self._set(self.x + move[0] * step, self.y + move[1] * step, self.zoom)
        elif key in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self.zoom_by(0.5)
        elif key in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
            self.zoom_by(-0.5)
        else:
            return False
        return True

    # ---- drawing
    def overlay(self, lines=(), dots=(), circle=None, fade=False):
        """What is drawn over the tiles. [circle]: (lat, lon, metres). [fade]: the map steps back behind it."""
        self.fade = fade
        self.lines, self.dots, self.circle = list(lines), list(dots), circle
        self.paths.clear()
        self.queue_draw()

    def set_mark(self, lat=None, lon=None):
        """The pin of a chosen place."""
        self.mark = (geo.mx(lon), geo.my(lat)) if lat is not None else None
        self.queue_draw()

    def do_snapshot(self, s):
        w, h = self.get_width(), self.get_height()
        if w < 2 or h < 2:
            return
        self.tiles.scale = self.get_scale_factor()
        s.append_color(rgba(int(style.back(self.tiles.dark)[1:], 16)), rect(0, 0, w, h))
        missing = []
        for l in self.layers:
            self._tiles(s, l, w, h, missing)
        self.tiles.request([k for _, k in sorted(missing, key=lambda m: m[0])])
        if self.fade or self.finds and self.finds.level == 2:
            s.append_color(rgba(int(style.back(self.tiles.dark)[1:], 16), 0.5 if self.fade else 0.6), rect(0, 0, w, h))
        self._shapes(s, w, h)
        behind = self.finds and self.finds.level == 2  # the results come first
        if behind:
            s.push_opacity(0.3)
        for e in self.extras:
            e.draw(s, w, h)
        if behind:
            s.pop()
        if self.finds:
            self.finds.draw(s, w, h)
        if self.mark:
            self.pin(s, *self.to_screen(*self.mark), style.ACCENT, 1.15)

    def pin(self, s, x, y, color, k=1.0):
        """A pin standing on a place; [k]: its size."""
        b = Gsk.PathBuilder.new()
        b.move_to(x, y)
        b.cubic_to(x - 3 * k, y - 9 * k, x - 10 * k, y - 14 * k, x - 10 * k, y - 22 * k)
        b.cubic_to(x - 10 * k, y - 35.5 * k, x + 10 * k, y - 35.5 * k, x + 10 * k, y - 22 * k)
        b.cubic_to(x + 10 * k, y - 14 * k, x + 3 * k, y - 9 * k, x, y)
        b.close()
        p = b.to_path()
        s.append_fill(p, Gsk.FillRule.WINDING, rgba(color))
        s.append_stroke(p, Gsk.Stroke.new(1.5), rgba(0x101214 if self.tiles.dark else 0xFFFFFF))
        self._disc(s, x, y - 22 * k, 3.5 * k, 0x101214 if self.tiles.dark else 0xFFFFFF)

    def _tiles(self, s, layer, w, h, missing):
        city = layer == "CITY"
        max_z = 19 if city else self._max_z(layer)
        if city:
            if not self.tiles.stores or self.zoom < 8:
                return
            # the exact size when the zoom stands on a half step, so that the drawn map stays sharp
            z, half = floor(self.zoom + 0.25), (self.zoom + 0.25) % 1 >= 0.5
            z, unit = min(z - 1, 19), 512
            size = round(512 * (2 ** 0.5 if half else 1) * self.tiles.scale)
        else:
            z, unit, size = max(0, min(max_z, round(self.zoom))), 256, 0
            if layer == "LAND" and z < 10:
                return
        n = 1 << z
        side = self.world / n
        left, top = self.x * n - w / 2 / side, self.y * n - h / 2 / side
        for ty in range(max(0, floor(top)), min(n, floor(top + h / side) + 1)):
            for tx in range(floor(left), floor(left + w / side) + 1):
                x0, y0 = round((tx - left) * side), round((ty - top) * side)
                r = rect(x0, y0, round((tx + 1 - left) * side) - x0, round((ty + 1 - top) * side) - y0)
                k = layer, z, tx % n, ty, size
                if layer in ("STREETS", "SEA") and self.zoom >= 8 and self.tiles.covered(*k[1:4]):
                    continue
                try:
                    if t := self.tiles.get(k):
                        s.append_scaled_texture(t, Gsk.ScalingFilter.LINEAR, r)
                    elif not city and layer != "LAND":
                        self._coarser(s, k, r)
                    continue
                except KeyError:
                    pass
                missing.append(((tx + 0.5 - left - w / 2 / side) ** 2 + (ty + 0.5 - top - h / 2 / side) ** 2 + (1000 if layer == "LAND" else 0), k))
                if t := self.tiles.old.get(k):
                    s.append_scaled_texture(t, Gsk.ScalingFilter.LINEAR, r)
                else:
                    self._coarser(s, k, r)

    def pixels(self, sx, sy, r):
        """For each layer that has a tile here, the top one first: the opaque pixels around a point as (red, green, blue)."""
        out = []
        for layer in reversed(self.layers):
            city = layer == "CITY"
            z = min(floor(self.zoom + 0.25) - 1, 19) if city else max(0, min(self._max_z(layer), round(self.zoom)))
            n = 1 << z
            x, y = (self.x + (sx - self.get_width() / 2) / self.world) * n, (self.y + (sy - self.get_height() / 2) / self.world) * n
            t = next((self.tiles.mem[k][0] for k in reversed(self.tiles.mem) if k[:4] == (layer, z, floor(x) % n, floor(y))), None)
            if not t:
                continue
            w, h = t.get_width(), t.get_height()
            d = Gdk.TextureDownloader.new(t)
            d.set_format(Gdk.MemoryFormat.R8G8B8A8)
            b, stride = d.download_bytes()
            b, cx, cy = b.get_data(), int((x - floor(x)) * w), int((y - floor(y)) * h)
            px = [tuple(b[j * stride + 4 * i:j * stride + 4 * i + 3]) for j in range(max(0, cy - r), min(h, cy + r + 1)) for i in range(max(0, cx - r), min(w, cx + r + 1)) if b[j * stride + 4 * i + 3] == 255]
            if px:
                out.append(px)
        return out

    def _max_z(self, layer):
        from .tiles import LAYERS
        return LAYERS[layer].max_z

    def _coarser(self, s, k, r):
        """Until a tile is there: its part of a tile above it, or the four below it."""
        layer, z, x, y, size = k
        sizes = {size, *(round(512 * f * self.tiles.scale) for f in (1, 2 ** 0.5))} if layer == "CITY" else (0,)
        ox, oy, w, h = r.origin.x, r.origin.y, r.size.width, r.size.height
        for d in range(0, 7):
            if z - d < 0:
                break
            for sz in sizes:
                t = self.tiles.mem.get((layer, z - d, x >> d, y >> d, sz))
                if t and t[0]:
                    f = 1 << d
                    s.push_clip(r)
                    s.append_scaled_texture(t[0], Gsk.ScalingFilter.LINEAR, rect(ox - (x % f) * w, oy - (y % f) * h, w * f, h * f))
                    s.pop()
                    return
        for i in range(4):
            for sz in sizes:
                t = self.tiles.mem.get((layer, z + 1, 2 * x + (i & 1), 2 * y + (i >> 1), sz))
                if t and t[0]:
                    s.append_scaled_texture(t[0], Gsk.ScalingFilter.LINEAR, rect(ox + (i & 1) * w / 2, oy + (i >> 1) * h / 2, w / 2, h / 2))
                    break

    def _path(self, line, w, h):
        """The line's visible part as a path around an origin that stays put while the map only moves a little."""
        k = id(line)
        p = self.paths.get(k)
        world = self.world
        if not p or p[1] != world or abs(p[2] - self.x) * world > w or abs(p[3] - self.y) * world > h:
            box = self.x - 1.6 * w / world, self.y - 1.6 * h / world, self.x + 1.6 * w / world, self.y + 1.6 * h / world
            b, any_ = Gsk.PathBuilder.new(), False
            for part in line.parts:
                for q in native.clip(part, box):
                    q = native.simplify(q, 0.4 / world)
                    b.move_to((q[0] - self.x) * world, (q[1] - self.y) * world)
                    for i in range(2, len(q), 2):
                        b.line_to((q[i] - self.x) * world, (q[i + 1] - self.y) * world)
                    any_ = True
            p = self.paths[k] = b.to_path() if any_ else None, world, self.x, self.y
        return p

    def _shapes(self, s, w, h):
        dark = self.tiles.dark
        world = self.world
        if self.circle:
            la, lo, m = self.circle
            x, y = self.to_screen(geo.mx(lo), geo.my(la))
            r = m / self.meters_per_px()
            b = Gsk.PathBuilder.new()
            b.add_circle(Graphene.Point().init(x, y), r)
            p = b.to_path()
            s.append_fill(p, Gsk.FillRule.WINDING, rgba(style.ACCENT, 0.10))
            s.append_stroke(p, Gsk.Stroke.new(1.5), rgba(style.ACCENT, 0.7))
        drawn = [(l, p) for l in self.lines if (p := self._path(l, w, h))[0]]
        for casing in (True, False):
            for l, (path, _, x, y) in drawn:
                if casing and not l.casing:
                    continue
                st = Gsk.Stroke.new((l.width + (3 if casing else 0)) * self.line_scale)
                st.set_line_join(Gsk.LineJoin.ROUND)
                st.set_line_cap(Gsk.LineCap.BUTT if l.dashed else Gsk.LineCap.ROUND)
                if l.dashed:
                    st.set_dash([7.0, 5.0])
                s.save()
                s.translate(Graphene.Point().init((x - self.x) * world + w / 2, (y - self.y) * world + h / 2))
                s.append_stroke(path, st, rgba(0x101214 if dark else 0xFFFFFF, 0.85) if casing else rgba(l.color, l.alpha))
                s.restore()
        taken = []
        for d in self.dots:
            if self.zoom < d.min_z:
                continue
            x, y = self.to_screen(d.x, d.y)
            if not (-60 < x < w + 60 and -30 < y < h + 30):
                continue
            self._disc(s, x, y, d.r + 1.8, d.ring)
            self._disc(s, x, y, d.r, d.color)
            if d.label:
                self._label(s, d.label, x + d.r + 5, y, taken)

    def _disc(self, s, x, y, r, color):
        rr = Gsk.RoundedRect()
        rr.init_from_rect(rect(x - r, y - r, 2 * r, 2 * r), r)
        s.push_rounded_clip(rr)
        s.append_color(rgba(color), rect(x - r, y - r, 2 * r, 2 * r))
        s.pop()

    def _label(self, s, text, x, y, taken):
        l = self.text.get(text)
        if not l:
            if len(self.text) > 400:
                self.text.clear()
            l = self.text[text] = self.create_pango_layout(text)
            l.set_font_description(Pango.FontDescription("Sans Medium 8.5"))
        w, h = l.get_pixel_size()
        box = x, y - h / 2, x + w, y + h / 2
        if any(box[0] < t[2] and box[2] > t[0] and box[1] < t[3] and box[3] > t[1] for t in taken):
            return
        taken.append(box)
        dark = self.tiles.dark
        rr = Gsk.RoundedRect()
        rr.init_from_rect(rect(x - 3, y - h / 2 - 1, w + 6, h + 2), 4)
        s.push_rounded_clip(rr)
        s.append_color(rgba(0x101214 if dark else 0xFFFFFF, 0.72), rect(x - 3, y - h / 2 - 1, w + 6, h + 2))
        s.pop()
        s.save()
        s.translate(Graphene.Point().init(x, y - h / 2))
        s.append_layout(l, rgba(0xF0F0F0 if dark else 0x1E2328))
        s.restore()


class Scale(Gtk.Widget):
    """The scale bar."""
    __gtype_name__ = "PlainMapScale"

    def __init__(self, view):
        super().__init__(halign=Gtk.Align.START, valign=Gtk.Align.END, can_target=False)
        self.view = view
        self.set_size_request(150, 22)
        view.connect("moved", lambda *_: self.queue_draw())

    def do_snapshot(self, s):
        m = self.view.meters_per_px()
        room, best = m * 120, 1
        for e in range(8):
            for k in (1, 2, 5):
                if k * 10 ** e <= room:
                    best = k * 10 ** e
        w = best / m
        dark = self.view.tiles.dark
        ink, halo = rgba(0xF0F0F0 if dark else 0x1E2328), rgba(0x101214 if dark else 0xFFFFFF, 0.6)
        s.append_color(halo, rect(0, 15, w + 2, 5))
        s.append_color(ink, rect(1, 16, w, 3))
        l = self.create_pango_layout(f"{best} m" if best < 1000 else f"{best // 1000} km")
        l.set_font_description(Pango.FontDescription("Sans 8"))
        tw, th = l.get_pixel_size()
        s.append_color(halo, rect(0, 0, tw + 6, th + 1))
        s.save()
        s.translate(Graphene.Point().init(3, 0))
        s.append_layout(l, ink)
        s.restore()
