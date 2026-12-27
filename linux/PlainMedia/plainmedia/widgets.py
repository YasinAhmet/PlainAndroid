"""Building blocks of the window: covers, song lists, card grids and the loading / error / empty states."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import ctypes
import gc
import hashlib
import os
import urllib.request

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Graphene, Gtk, Pango  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

from .feeds import ago, local_info  # noqa: E402
from .lang import tr  # noqa: E402
from .model import duration, local_words  # noqa: E402
from .remix import sized  # noqa: E402
from .store import CACHE  # noqa: E402

# The colours come from theme.css(), which is put in front of this.
CSS = """
dialog sheet { background: var(--dialog-bg-color); }
dialog headerbar { background: transparent; border: none; }
window, .plain-bg { background: var(--window-bg-color); color: var(--window-fg-color); }
headerbar { background: var(--window-bg-color); box-shadow: none; border-bottom: 1px solid var(--plain-line); }
listview, gridview, list { background: transparent; }
.sidebar-box { border-right: 1px solid var(--plain-line); }
.queue-box { border-left: 1px solid var(--plain-line); }
.player-bar { border-top: 1px solid var(--plain-line); padding: 8px 14px; background: var(--window-bg-color); }
.track-row { padding: 3px 6px; }
listview.tracks > row { border-radius: 8px; padding: 1px 4px; }
gridview.cards > child { border-radius: 10px; padding: 10px; }
.dim { color: var(--plain-dim); }
.label-dim { color: var(--plain-label); font-size: 0.9em; }
.now .t-title { color: var(--accent-color); }
.cover { background: var(--plain-surface); border-radius: 5px; color: var(--plain-faint); }
.cover.round { border-radius: 9999px; }
.page-title { font-size: 1.7em; font-weight: 800; }
.play-main { background: var(--accent-bg-color); color: var(--accent-fg-color); min-width: 38px; min-height: 38px; }
.play-main:hover { background: var(--plain-accent-hover); }
button.on { color: var(--plain-mark); }
scale.seek { padding: 4px 0; }
scale trough highlight { background: var(--plain-mark); }
scale slider { min-width: 12px; min-height: 12px; margin: -5px; }
.thumb-time { background: rgba(0,0,0,.8); color: #fff; font-size: 0.8em; border-radius: 4px; padding: 0 4px; margin: 4px; }
.watched .t-title { color: var(--plain-label); }
.bulk { background: var(--plain-surface); border-radius: 10px; padding: 6px 10px; margin: 6px 10px 8px 0; }
.strip > row { border-radius: 10px; padding: 6px; }
.strip { background: transparent; }
progressbar.thin trough, progressbar.thin progress { min-height: 3px; }
progressbar.thin progress { background: var(--plain-mark); }
.drop-above { box-shadow: inset 0 2px var(--plain-mark); }
"""


# ---- background work ----

try:
    _libc = ctypes.CDLL("libc.so.6")
    _libc.malloc_trim
except (OSError, AttributeError):  # not glibc
    _libc = None

_pool = ThreadPoolExecutor(6, "work")


def bg(fn, done):
    """Run [fn] off the main thread, then [done](result, error text or None) on it."""
    def run():
        try:
            r, err = fn(), None
        except Exception as e:  # shown to the user by [done]
            r, err = None, str(e) or type(e).__name__
        GLib.idle_add(lambda: done(r, err) and False)
    _pool.submit(run)


def free_memory():
    """Give the memory of closed pages back to the system instead of keeping it for later."""
    gc.collect()
    if _libc:
        _libc.malloc_trim(0)
    return GLib.SOURCE_REMOVE


def shutdown():
    _pool.shutdown(wait=False, cancel_futures=True)
    Images.pool.shutdown(wait=False, cancel_futures=True)


# ---- covers ----

class Images:
    """Covers, scaled and cropped to the size drawn. Downloads are kept in CACHE/img; textures in a 12 MB LRU."""
    LIMIT = 12 << 20
    pool = ThreadPoolExecutor(4, "img")
    mem, bytes = OrderedDict(), 0
    waiting = {}
    DIR = CACHE / "img"

    @classmethod
    def get(cls, url, w, h, cb):
        """[cb](texture) at once when it is in memory, else later on the main thread (never called on failure)."""
        k = (url, w, h)
        if k in cls.mem:
            cls.mem.move_to_end(k)
            cb(cls.mem[k])
        elif k in cls.waiting:
            cls.waiting[k].append(cb)
        else:
            cls.waiting[k] = [cb]
            cls.pool.submit(cls._load, k)

    @classmethod
    def _load(cls, k):
        try:
            tex = cls._texture(*k)
        except Exception:  # no cover: the placeholder stays
            tex = None
        GLib.idle_add(cls._loaded, k, tex)

    @classmethod
    def file(cls, url, w):
        """Where the picture is on this computer; fetched first if needed. Not on the main thread."""
        path = url
        if not url.startswith("/"):
            u = sized(url, w)
            path = cls.DIR / hashlib.sha1(u.encode()).hexdigest()
            if not path.exists():
                with urllib.request.urlopen(u, timeout=15) as r:
                    b = r.read(6 << 20)
                cls.DIR.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(f".{os.getpid()}.{w}.tmp")
                tmp.write_bytes(b)
                os.replace(tmp, path)
        return path

    @classmethod
    def _texture(cls, url, w, h):
        path = cls.file(url, w)
        # Pillow instead of GdkPixbuf: newer GdkPixbufs start a sandboxed helper process for every single picture
        with Image.open(path) as im:
            im.draft("RGB", (w, h))
            im = ImageOps.fit(im.convert("RGB"), (w, h), Image.Resampling.BILINEAR)
            return Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(im.tobytes()), w * 3)

    @classmethod
    def _loaded(cls, k, tex):
        cbs = cls.waiting.pop(k, [])
        if tex:
            cls.mem[k] = tex
            cls.bytes += k[1] * k[2] * 3
            while cls.bytes > cls.LIMIT:
                (_, w, h), _t = cls.mem.popitem(last=False)
                cls.bytes -= w * h * 3
            for cb in cbs:
                cb(tex)
        return GLib.SOURCE_REMOVE

    @classmethod
    def trim_disk(cls, limit=60 << 20):
        fs = sorted(((p.stat().st_mtime, p.stat().st_size, p) for p in cls.DIR.glob("*")), reverse=True)
        total = 0
        for _, size, p in fs:
            total += size
            if total > limit:
                p.unlink(missing_ok=True)


class Cover(Gtk.Image):
    """Fetches its picture when it is first drawn: a list keeps about 200 rows ready, but only a dozen are seen."""

    def __init__(self, size, icon="folder-music-symbolic", round_=False, height=None):
        self.size, self.height = size, height or size
        super().__init__(width_request=size, height_request=self.height, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, overflow=Gtk.Overflow.HIDDEN)
        self.icon, self.url, self.wanted, self.tex = icon, None, False, None
        self.set_pixel_size(self.height * 2 // 5)
        self.add_css_class("cover")
        if round_:
            self.add_css_class("round")
        self.set("")

    def set(self, url, icon=None):
        self.icon = icon or self.icon
        self.set_from_icon_name(self.icon)
        if url == self.url:
            return
        self.url, self.tex = url, None
        self.wanted = bool(url)
        self.queue_draw()

    def do_snapshot(self, snapshot):
        if self.wanted:
            self.wanted = False
            GLib.idle_add(self._load, self.url)  # not now: a widget can't change its picture while it is drawn
        if self.tex:
            snapshot.append_texture(self.tex, Graphene.Rect().init(0, 0, self.size, self.height))
        else:
            Gtk.Image.do_snapshot(self, snapshot)

    def _load(self, url):
        if url and url == self.url:
            k = self.get_scale_factor()
            Images.get(url, self.size * k, self.height * k, lambda tex: self._show(url, tex))
        return GLib.SOURCE_REMOVE

    def _show(self, url, tex):
        if url == self.url:  # the row may show another song by now
            self.tex = tex
            self.queue_draw()


# ---- small helpers ----

def label(text="", *css, **kw):
    kw.setdefault("xalign", 0)
    whole = kw.get("wrap") and "lines" not in kw  # a text of several lines is shown completely
    w = Gtk.Label(label=text, ellipsize=Pango.EllipsizeMode.NONE if whole else Pango.EllipsizeMode.END, **kw)
    for c in css:
        w.add_css_class(c)
    return w


def button(icon, tip, on_click, *css):
    b = Gtk.Button(icon_name=icon, tooltip_text=tip, valign=Gtk.Align.CENTER)
    b.update_property([Gtk.AccessibleProperty.LABEL], [tip])
    for c in css or ("flat", "circular"):
        b.add_css_class(c)
    b.connect("clicked", lambda *_: on_click())
    return b


def toggles(names, active, on_change):
    """A segmented switch. [names]: [(id, text)]."""
    g = Adw.ToggleGroup(halign=Gtk.Align.START)
    for id_, text in names:
        g.add(Adw.Toggle(name=id_, label=text))
    g.set_active_name(active)
    g.connect("notify::active-name", lambda *_: on_change(g.get_active_name()))
    return g


def box(*children, vertical=False, spacing=0, **kw):
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=spacing, **kw)
    for c in children:
        b.append(c)
    return b


class Menu:
    """A popup menu made of functions: add(text, f), section(), sub(text)."""

    def __init__(self):
        self.group, self.model, self.n = Gio.SimpleActionGroup(), Gio.Menu(), 0
        self.part = None

    def section(self):
        self.part = None

    def add(self, text, f, to=None, on=None):
        """[on]: True / False makes it a check mark."""
        self.n += 1
        a = Gio.SimpleAction(name=f"a{self.n}") if on is None else Gio.SimpleAction.new_stateful(f"a{self.n}", None, GLib.Variant("b", on))
        a.connect("activate", lambda *_: f())
        self.group.add_action(a)
        (to if to is not None else self._part()).append(text.replace("_", "__"), f"m.a{self.n}")

    def sub(self, text):
        m = Gio.Menu()
        self._part().append_submenu(text, m)
        return m

    def _part(self):
        if self.part is None:
            self.part = Gio.Menu()
            self.model.append_section(None, self.part)
        return self.part

    def popup(self, parent, at=None):
        pop = Gtk.PopoverMenu(menu_model=self.model, has_arrow=False, halign=Gtk.Align.START)
        pop.insert_action_group("m", self.group)
        pop.set_parent(parent)
        if at:
            r = Gdk.Rectangle()
            r.x, r.y, r.width, r.height = int(at[0]), int(at[1]), 1, 1
            pop.set_pointing_to(r)
        else:
            pop.set_halign(Gtk.Align.END)
        pop.connect("closed", lambda *_: GLib.idle_add(lambda: pop.unparent() and False))  # after the chosen action ran
        pop.popup()


def menu_button(icon, tip, build):
    """[build](Menu) fills the menu each time it is opened."""
    def go():
        m = Menu()
        build(m)
        m.popup(b)
    b = button(icon, tip, go, "circular")
    return b


def filter_button(rows, f, default, changed):
    """A button with the switches and choices of a list. [rows]: (key, title) for a switch, (key, title, [(value, text)]) for a choice.
    [f]: the values, changed in place; the button lights up while something is filtered."""
    b = Gtk.MenuButton(icon_name="view-sort-descending-symbolic", tooltip_text=tr("Filter", "Süz"), css_classes=["flat", "circular"], valign=Gtk.Align.CENTER)

    def mark():
        (b.add_css_class if any(f[k] != default[k] for k in f) else b.remove_css_class)("accent")

    def fill(_):
        g = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        for key, title, *more in rows:
            if more:
                vals = more[0]
                r = Adw.ComboRow(title=title, model=Gtk.StringList.new([t for _, t in vals]), selected=next((i for i, (v, _) in enumerate(vals) if v == f[key]), 0))
                r.connect("notify::selected", lambda r_, _p, k=key, v=vals: put(k, v[r_.get_selected()][0]))
            else:
                r = Adw.SwitchRow(title=title, active=bool(f[key]))
                r.connect("notify::active", lambda r_, _p, k=key: put(k, r_.get_active()))
            g.append(r)
        b.set_popover(Gtk.Popover(child=Gtk.ScrolledWindow(child=g, propagate_natural_height=True, max_content_height=460, width_request=340, hscrollbar_policy=Gtk.PolicyType.NEVER)))

    def put(k, v):
        if f[k] != v:
            f[k] = v
            mark()
            changed(k)
    b.set_create_popup_func(fill)
    mark()
    return b


class Loader(Gtk.Stack):
    """Shows a spinner while [fn] runs, then its widget, an empty note or the error with a retry button."""

    def __init__(self):
        super().__init__(vexpand=True, hexpand=True)
        self.add_named(Adw.Spinner(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, width_request=32, height_request=32), "wait")
        self.note = label("", "dim", wrap=True, justify=Gtk.Justification.CENTER, xalign=0.5)
        self.retry = Gtk.Button(label=tr("Try again", "Yeniden dene"), halign=Gtk.Align.CENTER, css_classes=["pill"])
        self.retry.connect("clicked", lambda *_: self.load(*self.job))
        self.add_named(box(self.note, self.retry, vertical=True, spacing=14, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER), "note")
        self.job, self.run = None, 0

    def load(self, fn, build):
        """[build](result) returns the widget to show, or a text when there is nothing."""
        self.job = (fn, build)
        self.run += 1
        run = self.run
        self.set_visible_child_name("wait")

        def done(r, err):
            if run != self.run:
                return
            if err:
                self.message(err, retry=True)
            else:
                self.show(build(r))
        bg(fn, done)

    def show(self, w):
        if isinstance(w, str):
            self.message(w)
            return
        old = self.get_child_by_name("body")
        if old is not w:
            if old:
                self.remove(old)
            self.add_named(w, "body")
        self.set_visible_child(w)

    @property
    def body(self):
        return self.get_child_by_name("body")

    def message(self, text, retry=False):
        self.note.set_label(text)
        self.retry.set_visible(retry)
        self.set_visible_child_name("note")


# ---- songs ----

class TrackObj(GObject.Object):
    def __init__(self, t):
        super().__init__()
        self.t = t


def mark_state(mark, s):
    icon, tip = {None: (None, None), "local": (None, None), "saved": ("folder-download-symbolic", tr("Downloaded", "İndirildi")),
                 "queued": ("content-loading-symbolic", tr("Waiting to download", "İndirme sırasında")),
                 "running": ("view-refresh-symbolic", tr("Downloading", "İndiriliyor"))}.get(s, ("dialog-warning-symbolic", s))
    mark.set_from_icon_name(icon)
    mark.set_tooltip_text(tip)


class RowList(Gtk.Box):
    """A virtualised list: only the rows on screen exist, so thousands of entries cost next to nothing. Rows can be ticked for bulk actions."""

    def __init__(self, win, **kw):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, vexpand=True, **kw)
        self.win, self.rows, self.sel, self.bar, self.on_end = win, set(), None, None, None
        self.store = Gio.ListStore(item_type=TrackObj)
        f = Gtk.SignalListItemFactory()
        f.connect("setup", self._setup)
        f.connect("bind", self._bind)
        f.connect("unbind", self._unbind)
        self.view = Gtk.ListView(model=Gtk.NoSelection(model=self.store), factory=f, single_click_activate=True, css_classes=["tracks"])
        self.view.connect("activate", self._activated)
        self.scroll = Gtk.ScrolledWindow(child=self.view, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.scroll.get_vadjustment().connect("changed", self._near_end)
        self.scroll.get_vadjustment().connect("value-changed", self._near_end)
        self.append_child(self.scroll)

    def append_child(self, w):
        Gtk.Box.append(self, w)

    @staticmethod
    def key(t):
        return t.key

    @property
    def tracks(self):
        return [o.t for o in self.store]

    def set_tracks(self, tracks):
        self.store.splice(0, self.store.get_n_items(), [TrackObj(t) for t in tracks])
        if self.sel is not None:
            self.sel &= {self.key(t) for t in tracks}
            self._count()

    def append(self, tracks):
        self.store.splice(self.store.get_n_items(), 0, [TrackObj(t) for t in tracks])

    def _near_end(self, a):
        """Asks for more while the end is less than two screens away."""
        if self.on_end and a.get_page_size() > 0 and a.get_upper() - a.get_value() < 3 * a.get_page_size():
            GLib.idle_add(lambda: self.on_end and self.on_end() and False)

    def refresh(self):
        for r in self.rows:
            self._state(r)

    def show_row(self, i):
        """Scroll so that row [i] is visible (only if it isn't)."""
        if 0 <= i < self.store.get_n_items():
            self.view.scroll_to(i, Gtk.ListScrollFlags.NONE, None)

    # -- ticking rows --

    def select(self, key=None):
        """Start ticking (with [key] ticked), or stop when it is on."""
        self.sel = {key} if key and self.sel is None else set() if self.sel is None else None
        if not self.bar:
            self.count = label("", hexpand=True)
            self.acts = box(spacing=2)
            self.bar = box(self.count, Gtk.Button(label=tr("All", "Tümü"), css_classes=["flat"]), self.acts,
                           button("window-close-symbolic", tr("Done", "Bitti"), self.select), spacing=8, css_classes=["bulk"])
            self.count.get_next_sibling().connect("clicked", lambda *_: self._all())
            for icon, tip, f in self.bulk():
                b = button(icon, tip, lambda: None)
                b.connect("clicked", lambda b_, f_=f: self.sel and f_(self.chosen, b_))
                self.acts.append(b)
            self.append_child(self.bar)
        self.bar.set_visible(self.sel is not None)
        self._count()
        self.refresh()

    @property
    def chosen(self):
        return [t for t in self.tracks if self.key(t) in self.sel]

    def bulk(self):
        """[(icon, tooltip, f(ticked rows, button))]"""
        return []

    def _all(self):
        all_ = {self.key(t) for t in self.tracks}
        self.sel = set() if self.sel == all_ else all_
        self._count()
        self.refresh()

    def _count(self):
        if self.bar:
            n = len(self.sel or ())
            self.count.set_label(tr(f"{n} selected", f"{n} seçili"))
            self.acts.set_sensitive(n > 0)

    def _activated(self, _, i):
        if self.sel is None:
            self.activate_row(i)
            return
        self.sel ^= {self.key(self.store.get_item(i).t)}
        self._count()
        self.refresh()

    def _unbind(self, _, item):
        self.rows.discard(item.get_child())

    def _tick(self, r):
        r.tick.set_visible(self.sel is not None)
        r.tick.set_active(self.sel is not None and self.key(r.t) in self.sel)


def tick():
    return Gtk.CheckButton(visible=False, can_target=False, can_focus=False, valign=Gtk.Align.CENTER)


class TrackList(RowList):
    """Songs.

    [playlist]: id of the user's own list shown here (rows can be removed and dragged).
    [queue]: this is the queue panel (compact rows; activating jumps instead of replacing the queue).
    [extra]: extra(Menu, track) adds entries to a song's menu.
    """

    def __init__(self, win, tracks=(), playlist=None, queue=False, numbers=False, album=True, extra=None):
        self.playlist, self.queue, self.numbers, self.album, self.extra = playlist, queue, numbers, album, extra
        super().__init__(win, hexpand=not queue)
        self.set_tracks(tracks)

    def activate_row(self, i):
        if self.queue:
            self.win.player.jump(i)
        else:
            self.win.player.play_list(self.tracks, i)

    def bulk(self):
        return self.win.bulk_tracks(self.playlist)

    def _setup(self, _, item):
        r = Gtk.Box(spacing=10, css_classes=["track-row"])
        r.item, r.t = item, None
        r.num = label("", "label-dim", xalign=1, width_chars=3)
        r.cover = Cover(36 if self.queue else 40)
        r.title = label("", "t-title")
        r.artist = label("", "label-dim")
        r.album = label("", "label-dim", width_chars=22, max_width_chars=22)
        r.mark = Gtk.Image(css_classes=["dim"], pixel_size=14)
        r.dur = label("", "label-dim", "numeric", xalign=1, width_chars=6)
        r.tick = tick()
        r.append(r.tick)
        if self.numbers:
            r.append(r.num)
        r.append(r.cover)
        r.append(box(r.title, r.artist, vertical=True, valign=Gtk.Align.CENTER, hexpand=True))
        if self.queue:
            r.append(button("window-close-symbolic", tr("Remove from queue", "Sıradan çıkar"), lambda: self.win.player.remove_at(item.get_position())))
        else:
            if self.album:
                r.append(r.album)
            r.append(r.mark)
            r.append(r.dur)
            r.append(button("view-more-symbolic", tr("More", "Diğer"), lambda: self._menu(r, None)))
        g = Gtk.GestureClick(button=3)
        g.connect("pressed", lambda g_, _n, x, y: self._menu(r, (x, y)))
        r.add_controller(g)
        if self.queue or self.playlist:
            self._draggable(r)
        item.set_child(r)

    def _bind(self, _, item):
        r, t = item.get_child(), item.get_item().t
        r.t = t
        r.num.set_label(str(item.get_position() + 1))
        r.cover.set(t.thumb)
        r.title.set_label(t.title)
        r.artist.set_label(t.artist)
        r.album.set_label(t.album)
        r.dur.set_label(duration(t.dur))
        self.rows.add(r)
        self._state(r)

    def _state(self, r):
        now = self.win.player.q.pos == r.item.get_position() if self.queue else self.win.player.track and self.win.player.track.key == r.t.key
        (r.add_css_class if now else r.remove_css_class)("now")
        self._tick(r)
        if not self.queue:
            s = "local" if r.t.local else self.win.app.downloader.state(r.t.key)
            mark_state(r.mark, s)

    def _menu(self, r, at):
        self.win.track_menu(r, r.t, at, self.playlist, r.item.get_position() if self.queue else None, None if self.queue else self, self.extra)

    def _draggable(self, r):
        src = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        src.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(r.item.get_position()))
        src.connect("drag-begin", lambda s, _d: s.set_icon(Gtk.WidgetPaintable.new(r), 20, 20))
        r.add_controller(src)
        dst = Gtk.DropTarget.new(int, Gdk.DragAction.MOVE)
        dst.connect("enter", lambda *_: r.add_css_class("drop-above") or Gdk.DragAction.MOVE)
        dst.connect("leave", lambda *_: r.remove_css_class("drop-above"))
        dst.connect("drop", self._drop, r)
        r.add_controller(dst)

    def _drop(self, _t, a, _x, _y, r):
        r.remove_css_class("drop-above")
        b = r.item.get_position()
        b = b - 1 if a < b else b  # "above this row", counted after the dragged one is taken out
        if a != b:
            if self.queue:
                self.win.player.move(a, b)
            else:
                self.win.app.playlists.move(self.playlist, a, b)
        return True


# ---- YouTube's videos, channels and playlists ----

def item_info(i):
    """The grey line of a row."""
    if i.kind == "channel":
        parts = (i.handle, local_info(i.count))
    elif i.kind == "playlist":
        parts = (i.channel, local_info(i.count))
    else:
        parts = (i.channel, local_info(i.views), ago(i.published) if i.published else local_info(i.age))
    return " • ".join(p for p in parts if p)


class ItemList(RowList):
    """[extra]: extra(Menu, item) adds entries to a row's menu."""
    W, H = 128, 72

    def __init__(self, win, items=(), extra=None, channel_bulk=None):
        self.extra, self.channel_bulk = extra, channel_bulk
        super().__init__(win, hexpand=True)
        self.set_tracks(items)

    @staticmethod
    def key(i):
        return i.id

    def activate_row(self, i):
        self.win.open_item(self.tracks, i)

    def bulk(self):
        return self.channel_bulk or self.win.bulk_items()

    def _setup(self, _, item):
        r = Gtk.Box(spacing=12, css_classes=["track-row"])
        r.item, r.t, r.tick = item, None, tick()
        r.cover = Cover(self.W, "video-x-generic-symbolic", height=self.H)
        r.face = Cover(56, "avatar-default-symbolic", round_=True)
        r.time = Gtk.Label(css_classes=["thumb-time", "numeric"], halign=Gtk.Align.END, valign=Gtk.Align.END)
        r.bar = Gtk.ProgressBar(css_classes=["thin"], valign=Gtk.Align.END, visible=False)
        r.pic = Gtk.Overlay(child=r.cover, valign=Gtk.Align.CENTER)
        r.pic.add_overlay(r.time)
        r.pic.add_overlay(r.bar)
        r.title = label("", "t-title", wrap=True, lines=2)
        r.info = label("", "label-dim")
        r.badge = label("", "label-dim", "accent", visible=False)
        r.mark = Gtk.Image(css_classes=["dim"], pixel_size=14)
        r.follow = Gtk.Button(valign=Gtk.Align.CENTER, css_classes=["pill"])
        r.follow.connect("clicked", lambda *_: self.win.follow(r.t.id, r.t.title))
        for w in (r.tick, r.pic, r.face, box(r.title, r.info, r.badge, vertical=True, spacing=2, valign=Gtk.Align.CENTER, hexpand=True), r.follow, r.mark,
                  button("view-more-symbolic", tr("More", "Diğer"), lambda: self._menu(r, None))):
            r.append(w)
        g = Gtk.GestureClick(button=3)
        g.connect("pressed", lambda g_, _n, x, y: self._menu(r, (x, y)))
        r.add_controller(g)
        item.set_child(r)

    def _bind(self, _, item):
        r, i = item.get_child(), item.get_item().t
        r.t, chan = i, i.kind == "channel"
        r.pic.set_visible(not chan)
        r.face.set_visible(chan)
        r.follow.set_visible(chan)
        (r.face if chan else r.cover).set(i.picture)
        r.time.set_label(duration(i.dur) or (tr("LIVE", "CANLI") if i.live else "Shorts" if i.kind == "short" else ""))
        r.time.set_visible(bool(r.time.get_label()))
        r.title.set_label(i.title)
        r.info.set_label(item_info(i))
        r.info.set_visible(bool(r.info.get_label()))
        r.badge.set_label(tr("Members only", "Üyelere özel") if i.members else "")
        r.badge.set_visible(i.members)
        self.rows.add(r)
        self._state(r)

    def _state(self, r):
        i, app = r.t, self.win.app
        self._tick(r)
        if i.kind == "channel":
            on = app.follows.has(i.id)
            r.follow.set_label(tr("Following", "Takipte") if on else tr("Follow", "Takip et"))
            (r.follow.remove_css_class if on else r.follow.add_css_class)("suggested-action")
        if not i.is_video:
            r.mark.set_from_icon_name(None)
            return
        now = self.win.player.track and self.win.player.track.key == i.id
        (r.add_css_class if now else r.remove_css_class)("now")
        (r.add_css_class if app.resume.watched(i.id) else r.remove_css_class)("watched")
        at = app.resume.at.get(i.id)
        r.bar.set_visible(bool(at and at[1]))
        if at and at[1]:
            r.bar.set_fraction(min(at[0] / at[1], 1))
        mark_state(r.mark, app.downloader.state(i.id + ":V") or app.downloader.state(i.id))

    def _menu(self, r, at):
        self.win.item_menu(r, r.t, at, self, self.extra)


class Strip(Gtk.ScrolledWindow):
    """A row of videos or songs to scroll sideways."""

    def __init__(self, win, items, on_open):
        super().__init__(vscrollbar_policy=Gtk.PolicyType.NEVER, hexpand=True)
        self.win, song = win, bool(items) and not hasattr(items[0], "kind")
        w, h = (112, 112) if song else (176, 99)
        store = Gio.ListStore(item_type=TrackObj)
        store.splice(0, 0, [TrackObj(i) for i in items])

        def setup(_, item):
            b = box(vertical=True, spacing=3, width_request=w)
            b.cover, b.title, b.sub = Cover(w, height=h), label("", "t-title", max_width_chars=1, hexpand=True), label("", "label-dim", max_width_chars=1, hexpand=True)
            for x in (b.cover, b.title, b.sub):
                b.append(x)
            b.t = None
            g = Gtk.GestureClick(button=3)
            g.connect("pressed", lambda _g, _n, x, y: win.track_menu(b, b.t, (x, y)) if song else win.item_menu(b, b.t, (x, y)))
            b.add_controller(g)
            item.set_child(b)

        def bind(_, item):
            b, t = item.get_child(), item.get_item().t
            b.t = t
            b.cover.set(t.thumb if song else t.picture)
            b.title.set_label(t.title)
            b.title.set_tooltip_text(t.title)
            b.sub.set_label(t.artist if song else item_info(t))
        f = Gtk.SignalListItemFactory()
        f.connect("setup", setup)
        f.connect("bind", bind)
        v = Gtk.ListView(model=Gtk.NoSelection(model=store), factory=f, single_click_activate=True, orientation=Gtk.Orientation.HORIZONTAL, css_classes=["strip"])
        v.connect("activate", lambda _, i: on_open(items, i))
        self.set_child(v)


# ---- albums, artists, playlists ----

class CardObj(GObject.Object):
    def __init__(self, c):
        super().__init__()
        self.c = c


class CardGrid(Gtk.ScrolledWindow):
    ICONS = {"artist": "avatar-default-symbolic", "album": "media-optical-symbolic", "playlist": "view-list-symbolic", "genre": "folder-music-symbolic", "folder": "folder-symbolic"}

    def __init__(self, cards, on_open):
        super().__init__(vexpand=True, hexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        store = Gio.ListStore(item_type=CardObj)
        store.splice(0, 0, [CardObj(c) for c in cards])
        f = Gtk.SignalListItemFactory()
        f.connect("setup", self._setup)
        f.connect("bind", self._bind)
        v = Gtk.GridView(model=Gtk.NoSelection(model=store), factory=f, single_click_activate=True, min_columns=2, max_columns=12, css_classes=["cards"])
        v.connect("activate", lambda _, i: on_open(store.get_item(i).c))
        self.set_child(v)

    def _setup(self, _, item):
        b = box(vertical=True, spacing=4, width_request=140)
        b.cover = Cover(136)
        b.title = label("", max_width_chars=1, hexpand=True)
        b.sub = label("", "label-dim", max_width_chars=1, hexpand=True)
        for w in (b.cover, b.title, b.sub):
            b.append(w)
        item.set_child(b)

    def _bind(self, _, item):
        b, c = item.get_child(), item.get_item().c
        (b.cover.add_css_class if c.kind == "artist" else b.cover.remove_css_class)("round")
        b.cover.set(c.thumb, self.ICONS[c.kind])
        b.title.set_label(c.title)
        b.title.set_tooltip_text(c.title)
        b.sub.set_label(local_words(c.subtitle))
