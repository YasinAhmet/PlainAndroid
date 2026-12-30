"""What all pages share."""
from gi.repository import Adw, Gtk

from .lang import tr
from .widgets import TrackList, box, button, wrap


class Page(Adw.NavigationPage):
    """[self.body] is the page's vertical box. [root]: the sidebar entry it belongs to."""
    root = None
    NARROW = 560  # below this width (it grows with the text size) lists and headers use their tight layout

    def __init__(self, win, title):
        super().__init__(title=title or "Plain Media")
        self.win = win
        self.body = box(vertical=True, spacing=10, margin_top=14, margin_start=18, margin_end=8)
        self.narrow, self.fits = False, []
        view = Adw.BreakpointBin(child=self.body, width_request=240, height_request=100)
        b = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(f"max-width: {self.NARROW}sp"))
        b.connect("apply", lambda *_: self._fit(True))
        b.connect("unapply", lambda *_: self._fit(False))
        view.add_breakpoint(b)
        self.set_child(view)
        self.lists, self.shows = [], []  # what follows the player, downloads and follows: lists, and functions to call

    def _fit(self, narrow):
        self.narrow = narrow
        (self.body.add_css_class if narrow else self.body.remove_css_class)("narrow")
        for f in self.fits:
            f(narrow)

    def fit(self, f):
        """[f](narrow) now and whenever the page gets narrow or wide."""
        self.fits.append(f)
        f(self.narrow)

    def add_list(self, lst):
        self.lists.append(lst)
        self.fit(lst.set_narrow)

    def songs(self, tracks, **kw):
        lst = TrackList(self.win, tracks, **kw)
        self.add_list(lst)
        return lst

    def refresh(self):
        for x in self.lists:
            x.refresh()
        for f in self.shows:
            f()


def head(page, cover, title, sub, *buttons):
    """The top of a page. [cover] may be None. On a narrow page the cover is small and the buttons get the whole width below it."""
    acts = wrap(*buttons, margin_top=8)
    texts = box(title, sub, acts, vertical=True, spacing=4, valign=Gtk.Align.CENTER, hexpand=True)
    if not cover:
        texts.set_margin_end(10)
        return texts
    top, size = box(cover, texts, spacing=18), cover.size
    h = box(top, vertical=True, spacing=4, margin_end=10)

    def fit(narrow):
        cover.resize(min(size, 72) if narrow else size)
        top.set_spacing(12 if narrow else 18)
        to = h if narrow else texts
        if acts.get_parent() is not to:
            acts.get_parent().remove(acts)
            to.append(acts)
    page.fit(fit)
    return h


def end(page, field, *more):
    """[field] and the buttons after it at the right end of a wrap(); on a narrow page the field fills its line."""
    b = box(field, *more, spacing=8, hexpand=True)

    def fit(narrow):
        field.set_hexpand(narrow)
        b.set_halign(Gtk.Align.FILL if narrow else Gtk.Align.END)
    page.fit(fit)
    return b


def pill(text, icon, on_click, *css):
    b = Gtk.Button(child=Adw.ButtonContent(label=text, icon_name=icon, can_shrink=True), css_classes=["pill", *css], valign=Gtk.Align.CENTER)
    b.connect("clicked", lambda *_: on_click())
    return b


def list_buttons(win, get, batch=""):
    """Play, shuffle and download for the songs [get]() returns when clicked."""
    return (pill(tr("Play", "Çal"), "media-playback-start-symbolic", lambda: win.player.play_list(get(), 0, False), "suggested-action"),
            pill(tr("Shuffle", "Karıştır"), "media-playlist-shuffle-symbolic", lambda: win.player.play_list(get(), -1, True)),
            button("folder-download-symbolic", tr("Download all", "Tümünü indir"), lambda: win.download(get(), batch), "circular"))
