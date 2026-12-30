"""Time drawn to be read at a glance: a journey's rides on a time axis, and what to take at a stop whenever one gets there."""
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GObject, Graphene, Gsk, Gtk, Pango  # noqa: E402

from . import style  # noqa: E402
from .db import Times  # noqa: E402
from .mapview import rect, rgba  # noqa: E402

STEPS = 300, 600, 900, 1800, 3600, 7200, 10_800, 21_600


def _round(x, y, w, h, r):
    b = Gsk.RoundedRect()
    b.init_from_rect(rect(x, y, w, h), min(r, w / 2, h / 2))
    return b


class _Timed(Gtk.Widget):
    """Something along a time axis from [lo] to [hi] (seconds)."""
    lo, hi, pad = 0, 1, 4

    def at(self, t):
        return self.pad + (t - self.lo) / max(1, self.hi - self.lo) * (self.get_width() - 2 * self.pad)

    def time(self, x):
        return self.lo + (x - self.pad) / max(1, self.get_width() - 2 * self.pad) * (self.hi - self.lo)

    def ticks(self, room=56):
        """The round times on the axis, not closer than [room] pixels."""
        px = (self.get_width() - 2 * self.pad) / max(1, self.hi - self.lo)
        step = next((s for s in STEPS if s * px >= room), 43_200)
        t = -(-self.lo // step) * step
        while t <= self.hi:
            yield t
            t += step

    def text(self, s, t, x, y, color, size=8, bold=False, middle=True, most=None):
        """Writes [t]; False when it is wider than [most]."""
        l = self.create_pango_layout(t)
        f = Pango.FontDescription(f"Sans {size}")
        if bold:
            f.set_weight(Pango.Weight.BOLD)
        l.set_font_description(f)
        w, h = l.get_pixel_size()
        if most is not None and w > most:
            return False
        s.save()
        s.translate(Graphene.Point().init(x - w / 2 if middle else x, y - h / 2))
        s.append_layout(l, color)
        s.restore()
        return True

    def fill(self, s, x, y, w, h, color, r=5):
        if w > 0:
            s.push_rounded_clip(_round(x, y, w, h, r))
            s.append_color(color, rect(x, y, w, h))
            s.pop()


class Axis(_Timed):
    __gtype_name__ = "PlainMapAxis"

    def __init__(self, lo, hi):
        super().__init__(hexpand=True, height_request=16)
        self.lo, self.hi = lo, hi

    def do_snapshot(self, s):
        c = self.get_color()
        c.alpha *= .7
        for t in self.ticks():
            x = self.at(t)
            if 16 < x < self.get_width() - 16:
                self.text(s, Times.clock(t), x, 8, c)


class Strip(_Timed):
    """A journey: its rides as blocks in the lines' colours, waiting as a line, walking as dots; faint at the end how much later one is there
    when a change fails."""
    __gtype_name__ = "PlainMapStrip"

    def __init__(self, j, colors, lo, hi, now=None):
        super().__init__(hexpand=True, height_request=24)
        self.j, self.colors, self.lo, self.hi, self.now = j, colors, lo, hi, now

    def do_snapshot(self, s):
        j, h = self.j, self.get_height()
        ink, faint = self.get_color(), self.get_color()
        faint.alpha = .13
        for t in self.ticks():
            s.append_color(faint, rect(self.at(t), 0, 1, h))
        faint.alpha = .4

        def dots(a, b):
            x = self.at(a) + 2
            while x < self.at(b) - 1:
                self.fill(s, x, h / 2 - 1.5, 3, 3, faint, 2)
                x += 6

        def wait(a, b):
            if self.at(b) - self.at(a) > 3:
                s.append_color(faint, rect(self.at(a) + 1, h / 2 - .5, self.at(b) - self.at(a) - 2, 1.5))
        t = j.leave
        for l, c in zip(j.legs, self.colors):
            dots(t, t + l.walk)
            wait(l.at, l.dep)
            x, w = self.at(l.dep), max(4, self.at(l.arr) - self.at(l.dep))
            self.fill(s, x, 2, w, h - 4, rgba(c, 1 if not l.about else .8))
            self.text(s, l.ref, x + w / 2, h / 2, rgba(int(style.ink(c)[1:], 16)), 8.5, True, most=w - 4)
            t = l.arr
        dots(t, j.arrive)
        if j.late > j.arrive + 60:
            a, b = self.at(j.arrive) + 2, self.at(min(j.late, self.hi))
            if b > a:
                c = rgba(0xF2A33A, .75)
                x = a
                while x < b - 2:
                    s.append_color(c, rect(x, h / 2 - 1, min(4, b - x), 2))
                    x += 7
                s.append_color(c, rect(b - 2, 6, 2, h - 12))
        if self.now is not None and self.lo <= self.now <= self.hi:
            s.append_color(ink, rect(self.at(self.now) - .75, 0, 1.5, h))


class Forks(_Timed):
    """What to take at a stop, whenever one gets there: every block ends when its ride leaves, and says when one is at the end. The handle
    is where one gets there: drag it."""
    __gtype_name__ = "PlainMapForks"
    __gsignals__ = {"at": (GObject.SignalFlags.RUN_FIRST, None, (int,))}

    def __init__(self, leg, color):
        """[color]: way → its first ride's colour."""
        super().__init__(hexpand=True, height_request=62, focusable=True, cursor=Gdk.Cursor.new_from_name("ew-resize"))
        self.leg, self.color, self.t = leg, color, leg.at
        deps = [w.by for w in leg.ways]
        self.lo = min(leg.at, deps[0]) - 300
        self.hi = max(leg.dep + 900, min(deps[min(len(deps), sum(d <= leg.dep - leg.wait for d in deps) + 4) - 1], leg.dep + 3600)) + 60
        g = Gtk.GestureDrag()
        g.connect("drag-begin", lambda g, x, y: (g.set_state(Gtk.EventSequenceState.CLAIMED), self.grab_focus(), self.move(self.time(x))))
        g.connect("drag-update", lambda g, dx, dy: self.move(self.time(g.get_start_point()[1] + dx)))
        self.add_controller(g)
        k = Gtk.EventControllerKey()
        k.connect("key-pressed", self._key)
        self.add_controller(k)

    def _key(self, _, key, *__):
        d = {Gdk.KEY_Left: -60, Gdk.KEY_Right: 60}.get(key)
        if d:
            self.move(self.t + d)
        return bool(d)

    def move(self, t):
        self.t = int(min(self.hi, max(self.lo, t)))
        self.queue_draw()
        self.emit("at", self.t)

    def do_snapshot(self, s):
        ink, faint = self.get_color(), self.get_color()
        faint.alpha = .55
        a, top, h = self.lo, 6, 34
        chosen = self.leg.best(self.t)
        for w in self.leg.ways:
            if w.by < self.lo:
                continue
            b = min(w.by, self.hi)
            x, wide = self.at(a) + 1, self.at(b) - self.at(a) - 2
            c = self.color(w)
            on = w is chosen
            self.fill(s, x, top, wide, h, rgba(c, 1 if on else .38))
            text = rgba(int(style.ink(c)[1:], 16)) if on else ink
            if self.text(s, w.legs[0].ref, x + wide / 2, top + 11, text, 9, True, most=wide - 4):
                self.text(s, ("~" if w.legs[0].about else "") + Times.clock(w.arrive), x + wide / 2, top + 24, text, 8, most=wide - 2)
            a = b
            if a >= self.hi:
                break
        for t in self.ticks():
            x = self.at(t)
            if 16 < x < self.get_width() - 16:
                self.text(s, Times.clock(t), x, top + h + 13, faint)
        x = self.at(self.leg.at)  # as planned
        s.append_color(faint, rect(x - .5, top - 3, 1, h + 6))
        x = self.at(self.t)
        s.append_color(ink, rect(x - 1, top - 4, 2, h + 8))
        self.fill(s, x - 5, top - 6, 10, 10, ink, 5)
