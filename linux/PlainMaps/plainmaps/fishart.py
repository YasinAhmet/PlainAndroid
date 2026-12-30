"""What the fishing pages are drawn with: the pictures (shared/maps/fish), how likely a fish is, and its year in twelve bars."""
import math
from collections import OrderedDict

from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk, Pango

from . import fishing
from .lang import tr
from .mapview import rect, rgba
from .store import shared
from .widgets import badge, bg, label

RED = 0xD9534F
SMALL, LARGE = 192, 1000  # pixels across: in lists, on a page
_have = {SMALL: (OrderedDict(), 160), LARGE: (OrderedDict(), 6)}


def exists(name):
    return shared(f"fish/{name}.webp").exists()


def _read(name, width):
    from PIL import Image
    with Image.open(shared(f"fish/{name}.webp")) as i:
        i = i.convert("RGBA").resize((width, width * 560 // 1200), Image.LANCZOS)
        return i.width, i.height, i.tobytes()


def picture(name, width, then):
    """Hands over a picture, at once if it is at hand, otherwise a moment later; never when it is missing."""
    have, most = _have[width]
    if name in have:
        have.move_to_end(name)
        return then(have[name])

    def done(r, err):
        if r:
            w, h, b = r
            have[name] = Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(b), w * 4)
            while len(have) > most:
                have.popitem(last=False)
            then(have[name])
    bg(lambda: _read(name, width), done)


def numbers(points, w, h, gap):
    """Where the marks' numbers go: along the upper or lower edge, whichever is nearer, at least [gap] apart. A number that would cover
    a mark there goes beside its own, to the clearest place around it."""
    x = [p[0] * w for p in points]
    for up in (True, False):
        l = sorted((i for i, p in enumerate(points) if (p[1] < .5) == up), key=lambda i: x[i])
        for k, i in enumerate(l):
            x[i] = max(x[i], x[l[k - 1]] + gap if k else gap * .6)
        for k in range(len(l) - 1, -1, -1):
            x[l[k]] = min(x[l[k]], x[l[k + 1]] - gap if k < len(l) - 1 else w - gap * .6)
    at = [(x[i], gap * .6 if p[1] < .5 else h - gap * .6) for i, p in enumerate(points)]
    dots = [(p[0] * w, p[1] * h) for p in points]
    for i in [i for i, a in enumerate(at) if any(math.dist(a, d) < gap * .6 for d in dots)]:
        (dx, dy), m = dots[i], gap * .6
        best = None
        for r in (1.5, 2.1):
            for turn in AROUND:
                a = math.radians(turn)
                q = (dx + r * gap * math.cos(a), dy + r * gap * math.sin(a) * (-1 if dy > h / 2 else 1))
                if not (m <= q[0] <= w - m and m <= q[1] <= h - m):
                    continue
                # how much room there is to the other marks and numbers, and beside the line to the mark
                room = min([math.dist(q, o) for k, o in enumerate(at) if k != i] + [math.dist(q, o) for k, o in enumerate(dots) if k != i]
                           + [2 * _aside(o, q, dots[i]) for k, o in enumerate(dots) if k != i] + [1.6 * gap])
                if best is None or room > best[0] + .01 * gap:
                    best = room, q
        if best:
            at[i] = best[1]
    return at


AROUND = (35, 145, 0, 180, 60, 120, 90)  # degrees up from the ground (down from the surface), the best first


def _aside(p, a, b):
    """How far p is from the line between a and b."""
    x, y = b[0] - a[0], b[1] - a[1]
    t = max(0, min(1, ((p[0] - a[0]) * x + (p[1] - a[1]) * y) / (x * x + y * y)))
    return math.dist(p, (a[0] + t * x, a[1] + t * y))


class Plate(Gtk.Widget):
    """A drawing on its light plate; [points]: marks (x, y, text) to number."""
    __gtype_name__ = "PlainMapPlate"

    def __init__(self, name, width=0, points=()):
        super().__init__(hexpand=not width, valign=Gtk.Align.CENTER, halign=Gtk.Align.FILL if not width else Gtk.Align.CENTER, overflow=Gtk.Overflow.HIDDEN)
        self.width, self.points, self.pic = width, points, None
        picture(name, SMALL if width else LARGE, self._got)

    def _got(self, pic):
        self.pic = pic
        self.queue_draw()

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, way, size):
        if way == Gtk.Orientation.HORIZONTAL:
            return self.width or 200, self.width or 320, -1, -1
        n = (self.width or (size if size > 0 else 320)) * 560 // 1200
        return n, n, -1, -1

    def do_snapshot(self, s):
        w, h = self.get_width(), self.get_height()
        whole, shape = rect(0, 0, w, h), Gsk.RoundedRect()
        shape.init_from_rect(whole, 6 if self.width else 10)
        s.push_rounded_clip(shape)
        s.append_color(rgba(0xC8D4DA), whole)
        if self.pic:
            s.append_texture(self.pic, whole)
        s.pop()
        # the numbers stand at the edge, each with a line to what it is about
        at = numbers(self.points, w, h, 23)
        for (x, y), (mx, my, _) in zip(at, self.points):
            b = Gsk.PathBuilder.new()
            b.move_to(x, y)
            b.line_to(mx * w, my * h)
            p = b.to_path()
            s.append_stroke(p, Gsk.Stroke.new(3.2), rgba(0xFFFFFF, .8))
            s.append_stroke(p, Gsk.Stroke.new(1.4), rgba(0x0B3A5C))
            self._disc(s, mx * w, my * h, 3.6, 0xFFFFFF)
            self._disc(s, mx * w, my * h, 2.5, 0xD9473F)
        for i, (x, y) in enumerate(at):
            self._disc(s, x, y, 10, 0xFFFFFF)
            self._disc(s, x, y, 8.6, 0x0B3A5C)
            l = self.create_pango_layout(str(i + 1))
            l.set_font_description(Pango.FontDescription("Sans Bold 8"))
            tw, th = l.get_pixel_size()
            s.save()
            s.translate(Graphene.Point().init(x - tw / 2, y - th / 2))
            s.append_layout(l, rgba(0xFFFFFF))
            s.restore()

    @staticmethod
    def _disc(s, x, y, r, color):
        q, c = rect(x - r, y - r, 2 * r, 2 * r), Gsk.RoundedRect()
        c.init_from_rect(q, r)
        s.push_rounded_clip(c)
        s.append_color(rgba(color), q)
        s.pop()


def _verdict(big, small, color):
    v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, width_request=66, valign=Gtk.Align.CENTER)
    b = badge(big, color)
    b.set_halign(Gtk.Align.CENTER)
    v.append(b)
    v.append(label(small, "tiny", xalign=0.5))
    return v


def score(n, now=False):
    """The percentage in its colour with the word for it below."""
    return _verdict(fishing.percent(n), fishing.word(n) + (tr(" now", "") if now else ""), fishing.color(n))


def shut():
    return _verdict("⛔", tr("closed", "yasak"), RED)


def stay():
    """Weather nobody should go out in."""
    return _verdict("⚠", tr("don't go", "gitmeyin"), RED)


class Months(Gtk.Widget):
    """Twelve bars, how good each month is; pointing at one says it in words. [now] is 1 … 12. [closed]: which are in the closed season."""
    __gtype_name__ = "PlainMapMonths"

    def __init__(self, value, closed, now):
        super().__init__(hexpand=True, height_request=94, margin_top=4, has_tooltip=True)
        self.value, self.closed, self.now = value, closed, now
        self.connect("query-tooltip", self._tip)
        self.update_property([Gtk.AccessibleProperty.LABEL], [", ".join(self._words(i) for i in range(12))])

    def _words(self, i):
        return f"{tr(*fishing.MONTHS[i])}: " + (tr("closed season", "av yasağı") if self.closed[i] else f"{fishing.percent(self.value[i])}, {fishing.word(self.value[i])}")

    def _tip(self, _, x, y, keys, tip):
        tip.set_text(self._words(min(11, max(0, int(x * 12 / max(1, self.get_width()))))))
        return True

    def do_snapshot(self, s):
        w, h, ink = self.get_width(), self.get_height(), self.get_color()
        cw, base, top = w / 12, h - 19, 4

        def fill(x, y, wide, high, color):
            q, c = rect(x, y, wide, high), Gsk.RoundedRect()
            c.init_from_rect(q, min(3.5, high / 2))
            s.push_rounded_clip(c)
            s.append_color(color, q)
            s.pop()
        for i in range(12):
            on = i + 1 == self.now
            back = ink.copy()
            back.alpha = .2 if on else .07
            fill(i * cw + 2, top, cw - 4, base - top, back)
            high = max(3, (base - top) * self.value[i] / 100)
            fill(i * cw + 2, base - high, cw - 4, high, rgba(RED if self.closed[i] else fishing.color(self.value[i])))
            l = self.create_pango_layout(tr(*fishing.MONTHS[i])[:3])
            l.set_font_description(Pango.FontDescription(f"Sans {'Bold ' if on else ''}7"))
            tw, th = l.get_pixel_size()
            c = ink.copy()
            c.alpha = 1 if on else .7
            s.save()
            s.translate(Graphene.Point().init(i * cw + (cw - tw) / 2, h - th - 1))
            s.append_layout(l, c)
            s.restore()
