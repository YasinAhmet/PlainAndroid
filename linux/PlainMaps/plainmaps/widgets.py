"""Building blocks of the window: rows, line badges, buttons, the elevation diagram, and work off the main thread."""
from concurrent.futures import ThreadPoolExecutor

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, GObject, Graphene, Gsk, Gtk, Pango  # noqa: E402

from . import style  # noqa: E402
from .mapview import rect, rgba  # noqa: E402

CSS = """
:root { --accent-bg-color: #E8A447; --accent-fg-color: #1a1206; }
.badge { border-radius: 6px; padding: 2px 7px; font-weight: 700; font-size: 0.92em; }
.sub { font-size: 0.9em; opacity: 0.72; }
.tiny { font-size: 0.78em; opacity: 0.8; }
.day { padding: 6px 9px; border-radius: 9px; border: 1px solid alpha(currentColor, .18); }
.day.on { border-color: var(--accent-bg-color); }
.step { min-width: 21px; min-height: 21px; border-radius: 99px; border: 1.5px solid var(--accent-bg-color); font-size: .8em; font-weight: 700; }
.head { font-size: 1.25em; font-weight: 800; }
.big { font-size: 1.15em; font-weight: 700; }
.section { font-weight: 700; font-size: 0.86em; opacity: 0.7; margin-top: 14px; margin-bottom: 2px; }
.item { padding: 7px 10px; border-radius: 9px; font-weight: normal; }
.note { opacity: 0.8; font-size: 0.95em; }
.wiki { padding: 2px 0; line-height: 1.25; }
.wiki link, .sub link, .section link { text-decoration: underline; }
.card-link { padding: 6px; font-weight: normal; }
.warn { color: var(--warning-color); }
.kinds toggle { padding: 2px 7px; min-height: 26px; font-size: .92em; }
.kinds toggle label { font-weight: normal; }
.time { font-feature-settings: "tnum"; font-weight: 600; }
.chip { padding: 2px 9px; min-height: 26px; border-radius: 99px; font-weight: normal; }
.float { background: var(--popover-bg-color); border-radius: 10px; box-shadow: 0 1px 4px rgba(0,0,0,.35); }
.float button { min-width: 36px; min-height: 36px; padding: 0; }
.detail { background: var(--popover-bg-color); border-radius: 99px; box-shadow: 0 1px 4px rgba(0,0,0,.35); padding: 2px 11px 2px 9px; min-height: 28px; font-weight: normal; }
.detail:hover { background: color-mix(in srgb, var(--popover-bg-color) 88%, var(--popover-fg-color)); }
.detail .led { min-width: 9px; min-height: 9px; border-radius: 99px; border: 1.5px solid alpha(currentColor, .55); }
.detail:checked .led { background: var(--accent-bg-color); border-color: var(--accent-bg-color); }
.detail:not(:checked) label { opacity: .6; }
.find { min-height: 34px; }
.item.lit { background: color-mix(in srgb, currentColor 9%, transparent); }
.area { background: var(--popover-bg-color); border-radius: 99px; box-shadow: 0 1px 5px rgba(0,0,0,.45); padding: 3px 14px; }
.area:hover { background: color-mix(in srgb, var(--popover-bg-color) 88%, var(--popover-fg-color)); }
.credit { background: alpha(var(--window-bg-color), .72); font-size: 0.72em; padding: 1px 6px; border-radius: 5px 0 0 0; }
.status { background: alpha(var(--window-bg-color), .8); font-size: 0.8em; padding: 2px 8px; border-radius: 6px; font-feature-settings: "tnum"; }
.card-row { background: var(--card-bg-color); border-radius: 10px; padding: 9px; }
.grid-time { font-feature-settings: "tnum"; padding: 1px 3px; }
.pick { padding: 3px; min-width: 0; min-height: 0; border-radius: 99px; border: 2px solid transparent; }
.pick.on { border-color: var(--accent-bg-color); }
.noteedit textview, .noteedit text { background: none; }
.depths { background: var(--popover-bg-color); border-radius: 6px; box-shadow: 0 1px 4px rgba(0,0,0,.35); padding: 4px 8px; }
.past { opacity: .45; }
.tag { font-size: .82em; font-weight: 700; padding: 1px 8px; border-radius: 99px; background: color-mix(in srgb, var(--accent-bg-color) 24%, transparent); }
.fork { border-top: 1px solid alpha(currentColor, .15); padding-top: 5px; margin-top: 2px; }
.card-row .item { padding: 3px 4px; }
"""

_pool = ThreadPoolExecutor(4, "work")


def bg(fn, done):
    """Runs [fn] off the main thread, then [done](result, error text or None) on it."""
    def run():
        try:
            r, err = fn(), None
        except Exception as e:  # shown to the user by [done]
            r, err = None, str(e) or type(e).__name__
        GLib.idle_add(lambda: done(r, err) and False)
    _pool.submit(run)


def shutdown():
    _pool.shutdown(wait=False, cancel_futures=True)


def later(fn):
    """Runs [fn] once on the main thread; may be called from any thread."""
    GLib.idle_add(lambda: fn() and False)


_colors = set()


def _color_class(c):
    """A CSS class with this background and a readable text colour."""
    name = f"c{c & 0xFFFFFF:06x}"
    if name not in _colors:
        _colors.add(name)
        p = Gtk.CssProvider()
        p.load_from_string(f".{name} {{ background: {style.hexa(c)}; color: {style.ink(c)}; }}")
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    return name


def label(text="", *css, wrap=False, **kw):
    w = Gtk.Label(label=text, xalign=kw.pop("xalign", 0), wrap=wrap, wrap_mode=Pango.WrapMode.WORD_CHAR,
                  ellipsize=Pango.EllipsizeMode.NONE if wrap else Pango.EllipsizeMode.END, **kw)
    for c in css:
        w.add_css_class(c)
    return w


def badge(text, color):
    w = Gtk.Label(label=text, valign=Gtk.Align.CENTER, halign=Gtk.Align.START, ellipsize=Pango.EllipsizeMode.END, max_width_chars=9)
    w.add_css_class("badge")
    w.add_css_class(_color_class(color))
    return w


def dot(color, size=11):
    w = Gtk.Box(width_request=size, height_request=size, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER, css_classes=[_color_class(color)])
    p = "roundcorner"
    if p not in _colors:
        _colors.add(p)
        c = Gtk.CssProvider()
        c.load_from_string(f".{p} {{ border-radius: 99px; }}")
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), c, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    w.add_css_class(p)
    return w


def button(text=None, on_click=None, icon=None, tip=None, css=()):
    b = Gtk.Button(valign=Gtk.Align.CENTER)
    if text and icon:
        b.set_child(Adw.ButtonContent(icon_name=icon, label=text))
    elif icon:
        b.set_icon_name(icon)
    else:
        b.set_label(text)
    if tip:
        b.set_tooltip_text(tip)
        b.update_property([Gtk.AccessibleProperty.LABEL], [tip])
    for c in css:
        b.add_css_class(c)
    if on_click:
        b.connect("clicked", lambda *_: on_click())
    return b


def detail(text, tip, on, changed):
    """A button above the map that shows or hides one kind of thing; [changed](on)."""
    h = Gtk.Box(spacing=7)
    h.append(Gtk.Box(css_classes=["led"], valign=Gtk.Align.CENTER))
    h.append(Gtk.Label(label=text))
    b = Gtk.ToggleButton(child=h, active=on, css_classes=["detail"], tooltip_text=tip, focus_on_click=False)
    b.connect("toggled", lambda b: changed(b.get_active()))
    return b


def bar(*children, spacing=6):
    """Buttons side by side, wrapping onto the next line."""
    b = Adw.WrapBox(child_spacing=spacing, line_spacing=spacing, margin_top=6, margin_bottom=4)
    for c in children:
        if c:
            b.append(c)
    return b


def row(title, sub=None, start=None, end=None, on_click=None, sub_lines=2, css=(), wrap=False):
    """A line of a list; a button when it can be clicked."""
    h = Gtk.Box(spacing=10)
    if start:
        h.append(start)
    v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
    v.append(label(title, wrap=wrap))
    if sub:
        s = label(sub, "sub", wrap=True)
        s.set_lines(sub_lines)
        s.set_ellipsize(Pango.EllipsizeMode.END)
        v.append(s)
    h.append(v)
    if end:
        end.set_valign(Gtk.Align.CENTER)
        h.append(end)
    if not on_click:
        h.add_css_class("item")
        return h
    b = Gtk.Button(child=h, css_classes=["flat", "item", *css])
    b.connect("clicked", lambda *_: on_click())
    return b


def section(text):
    return label(text, "section")


def note(text, *css):
    return label(text, "note", *css, wrap=True)


def dropdown(texts):
    """A choice among long texts, which are cut on the button and whole in the list."""
    def factory(cut):
        f = Gtk.SignalListItemFactory()
        f.connect("setup", lambda _, i: i.set_child(label("", max_width_chars=20 if cut else -1, wrap=not cut)))
        f.connect("bind", lambda _, i: i.get_child().set_label(i.get_item().get_string()))
        return f
    return Gtk.DropDown(model=Gtk.StringList.new(texts), factory=factory(True), list_factory=factory(False))


def spinner(text):
    b = Gtk.Box(spacing=10, margin_top=12, margin_start=8)
    b.append(Adw.Spinner())
    b.append(label(text, "note"))
    return b


class Profile(Gtk.Widget):
    """The elevation diagram of a trail. Pointing at it shows the place on the map."""
    __gtype_name__ = "PlainMapProfile"
    __gsignals__ = {"at": (GObject.SignalFlags.RUN_FIRST, None, (object,))}  # (metres, elevation, lat, lon) or None

    def __init__(self):
        super().__init__(hexpand=True, height_request=110)
        self.pts, self.x = [], None
        m = Gtk.EventControllerMotion()
        m.connect("motion", lambda c, x, y: self._point(x))
        m.connect("leave", lambda *_: self._point(None))
        self.add_controller(m)

    L, R, T, B = 46, 10, 8, 18

    def set(self, pts):
        self.pts, self.x = pts, None
        self.queue_draw()

    def _point(self, x):
        self.x = x
        self.queue_draw()
        self.emit("at", self._nearest())

    def _nearest(self):
        if self.x is None or len(self.pts) < 2:
            return None
        d = (self.x - self.L) / max(1, self.get_width() - self.L - self.R) * self.pts[-1][0]
        return min(self.pts, key=lambda p: abs(p[0] - d))

    def do_snapshot(self, s):
        w, h = self.get_width(), self.get_height()
        if len(self.pts) < 2 or w < 100:
            return
        ink = self.get_color()
        faint = ink.copy()
        faint.alpha = 0.18
        lo, hi = min(p[1] for p in self.pts), max(p[1] for p in self.pts)
        if hi - lo < 40:
            lo, hi = (lo + hi) / 2 - 20, (lo + hi) / 2 + 20
        total = self.pts[-1][0] or 1
        iw, ih = w - self.L - self.R, h - self.T - self.B

        def xy(p):
            return self.L + p[0] / total * iw, self.T + (hi - p[1]) / (hi - lo) * ih

        def text(t, x, y, right=False):
            l = self.create_pango_layout(t)
            l.set_font_description(Pango.FontDescription("Sans 8"))
            s.save()
            tw, th = l.get_pixel_size()
            s.translate(Graphene.Point().init(x - tw if right else x, y - th / 2))
            s.append_layout(l, ink)
            s.restore()

        for e in (hi, (lo + hi) / 2, lo):
            y = xy((0, e))[1]
            s.append_color(faint, rect(self.L, y, iw, 1))
            text(f"{round(e)} m", self.L - 5, y, True)
        text("0", self.L, h - 7)
        text(f"{total / 1000:.1f} km", w - self.R, h - 7, True)
        step = max(1, len(self.pts) // max(1, iw))
        pts = self.pts[::step] + [self.pts[-1]]
        line, area = Gsk.PathBuilder.new(), Gsk.PathBuilder.new()
        area.move_to(self.L, h - self.B)
        for i, p in enumerate(pts):
            x, y = xy(p)
            (line.line_to if i else line.move_to)(x, y)
            area.line_to(x, y)
        area.line_to(self.L + iw, h - self.B)
        area.close()
        s.append_fill(area.to_path(), Gsk.FillRule.WINDING, rgba(style.ACCENT, 0.25))
        s.append_stroke(line.to_path(), Gsk.Stroke.new(2), rgba(style.ACCENT))
        if p := self._nearest():
            x, y = xy(p)
            s.append_color(ink, rect(x, self.T, 1, ih))
            t = f"{p[0] / 1000:.2f} km · {round(p[1])} m"
            text(t, min(x + 6, w - 110), self.T + 5)
