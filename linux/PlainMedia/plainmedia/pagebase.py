"""What all pages share."""
from gi.repository import Adw, Gtk

from .lang import tr
from .widgets import TrackList, box, button


class Page(Adw.NavigationPage):
    """[self.body] is the page's vertical box. [root]: the sidebar entry it belongs to."""
    root = None

    def __init__(self, win, title):
        super().__init__(title=title or "Plain Media")
        self.win = win
        self.body = box(vertical=True, spacing=10, margin_top=14, margin_start=18, margin_end=8)
        self.set_child(self.body)
        self.lists, self.shows = [], []  # what follows the player, downloads and follows: lists, and functions to call

    def songs(self, tracks, **kw):
        lst = TrackList(self.win, tracks, **kw)
        self.lists.append(lst)
        return lst

    def refresh(self):
        for x in self.lists:
            x.refresh()
        for f in self.shows:
            f()


def head(cover, title, sub, *buttons):
    return box(cover, box(title, sub, box(*buttons, spacing=8, margin_top=8), vertical=True, spacing=4, valign=Gtk.Align.CENTER, hexpand=True),
               spacing=18, margin_end=10)


def pill(text, icon, on_click, *css):
    b = Gtk.Button(child=Adw.ButtonContent(label=text, icon_name=icon), css_classes=["pill", *css], valign=Gtk.Align.CENTER)
    b.connect("clicked", lambda *_: on_click())
    return b


def list_buttons(win, get, batch=""):
    """Play, shuffle and download for the songs [get]() returns when clicked."""
    return (pill(tr("Play", "Çal"), "media-playback-start-symbolic", lambda: win.player.play_list(get(), 0, False), "suggested-action"),
            pill(tr("Shuffle", "Karıştır"), "media-playlist-shuffle-symbolic", lambda: win.player.play_list(get(), -1, True)),
            button("folder-download-symbolic", tr("Download all", "Tümünü indir"), lambda: win.download(get(), batch), "circular"))
