"""A line graph over the last seconds, with a crosshair under the mouse."""
import math
from bisect import bisect_left

from gi.repository import Gdk, Graphene, Gsk, Gtk, Pango

ACCENT = (0xE8 / 255, 0xA4 / 255, 0x47 / 255)
TEXT, SURFACE = (0.89, 0.89, 0.89), (0.19, 0.19, 0.19)
LEFT, RIGHT, TOP, BOTTOM = 44, 12, 10, 22


def rgba(c, alpha=1.0):
    r = Gdk.RGBA()
    r.red, r.green, r.blue, r.alpha = *c, alpha
    return r


def rect(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


def nice(v):
    """The next round step at or above [v]."""
    p = 10 ** math.floor(math.log10(v))
    return next(m * p for m in (1, 2, 2.5, 5, 10) if m * p >= v * 0.999)


class Graph(Gtk.Widget):
    def __init__(self, unit, least, cap=None, name=""):
        """[least]: the axis goes at least this high. [cap]: single spikes above it are cut off, so the rest stays readable."""
        super().__init__(hexpand=True, vexpand=True, height_request=150, overflow=Gtk.Overflow.HIDDEN)
        self.unit, self.least, self.cap = unit, least, cap
        self.points, self.end, self.span, self.mouse = [], 0, 60, None
        self.update_property([Gtk.AccessibleProperty.LABEL], [name])
        m = Gtk.EventControllerMotion()
        m.connect("motion", lambda _c, x, _y: self.hover(x))
        m.connect("leave", lambda _c: self.hover(None))
        self.add_controller(m)

    def hover(self, x):
        self.mouse = x
        self.queue_draw()

    def set_data(self, points, end, span):
        self.points, self.end, self.span = points, end, span
        self.queue_draw()

    def top(self):
        high = max((v for _, v in self.points), default=0)
        if self.cap and high > self.cap:
            vs = sorted(v for _, v in self.points)
            high = max(self.cap, vs[int(len(vs) * 0.95)] * 1.2)
        step = nice(max(high * 1.05, self.least) / 4)
        return step, step * math.ceil(max(high * 1.05, self.least) / step - 1e-9)

    def do_snapshot(self, snap):
        width, height = self.get_width(), self.get_height()
        w, h = width - LEFT - RIGHT, height - TOP - BOTTOM
        if w < 20 or h < 20:
            return
        step, top = self.top()

        def px(t):
            return LEFT + w * (1 - (self.end - t) / self.span)

        def py(v):
            return TOP + h * (1 - min(v, top) / top)

        def text(s, x, y, at=0.0, alpha=0.6):
            """[s] centred on the height [y]; [at] is the part of its width left of [x]."""
            la = self.create_pango_layout(s)
            la.set_font_description(Pango.FontDescription("Sans 8"))
            tw, th = la.get_pixel_size()
            snap.save()
            snap.translate(Graphene.Point().init(round(x - tw * at), round(y - th / 2)))
            snap.append_layout(la, rgba(TEXT, alpha))
            snap.restore()

        for i in range(round(top / step) + 1):
            y = round(py(i * step))
            snap.append_color(rgba(TEXT, 0.25 if i == 0 else 0.09), rect(LEFT, y, w, 1))
            text(f"{i * step:g}", LEFT - 8, y, 1)
        for i in range(5):
            ago = self.span * (4 - i) / 4
            s = "0" if not ago else f"−{ago:g} s" if ago < 120 else f"−{ago / 60:g} min"
            text(s, LEFT + w * i / 4, height - 9, (0, 0.5, 0.5, 0.5, 1)[i])

        if len(self.points) > 1:
            if len(self.points) > 2 * w:  # more frames than pixels: a line from lowest to highest in each, so no spike is lost
                cols = {}
                for t, v in self.points:
                    x = int(px(t))
                    a, b = cols.get(x, (v, v))
                    cols[x] = min(a, v), max(b, v)
                line, thick = [(x, py(v)) for x, ab in sorted(cols.items()) for v in ab], 1
            else:
                line, thick = [(px(t), py(v)) for t, v in self.points], 2
            b = Gsk.PathBuilder()
            b.move_to(*line[0])
            for x, y in line[1:]:
                b.line_to(x, y)
            stroke = Gsk.Stroke.new(thick)
            stroke.set_line_join(Gsk.LineJoin.ROUND)
            snap.push_clip(rect(LEFT, 0, w, height))
            snap.append_stroke(b.to_path(), stroke, rgba(ACCENT))
            snap.pop()

        if self.mouse is not None and self.points and LEFT <= self.mouse <= LEFT + w:
            t = self.end - self.span * (1 - (self.mouse - LEFT) / w)
            i = bisect_left(self.points, (t, 0))
            t, v = min(self.points[max(0, i - 1):i + 1], key=lambda p: abs(p[0] - t))
            x = px(t)
            snap.append_color(rgba(TEXT, 0.4), rect(round(x), TOP, 1, h))
            for r, col in ((6, SURFACE), (4, ACCENT)):
                b = Gsk.PathBuilder()
                b.add_circle(Graphene.Point().init(x, py(v)), r)
                snap.append_fill(b.to_path(), Gsk.FillRule.WINDING, rgba(col))
            s = f"{v:.{0 if self.unit == 'FPS' else 1}f} {self.unit}  ·  −{max(0, self.end - t):.1f} s"
            tw = self.create_pango_layout(s).get_pixel_size()[0] + 12
            bx = x + 10 if x + 10 + tw < width else x - 10 - tw
            snap.append_color(rgba((0.1, 0.1, 0.1)), rect(bx, TOP, tw, 24))
            text(s, bx + tw / 2, TOP + 12, 0.5, 1)
