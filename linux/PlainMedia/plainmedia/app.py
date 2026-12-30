"""Application: owns the services, the window and the session."""
import os
import signal

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, lang, theme, widgets, yt  # noqa: E402
from .account import Account  # noqa: E402
from .botcheck import BotCheck  # noqa: E402
from .discord import Discord  # noqa: E402
from .downloads import Downloader  # noqa: E402
from .feeds import CustomFeeds, Feed, Follows, Resume  # noqa: E402
from .library import VIDEO, Library  # noqa: E402
from .model import Track  # noqa: E402
from .mpris import Mpris  # noqa: E402
from .outputs import Outputs  # noqa: E402
from .phonesync import PhoneSync  # noqa: E402
from .player import Player  # noqa: E402
from .spotify import Sync  # noqa: E402
from .store import Downloads, History, Playlists, Settings  # noqa: E402
from .stream import Streams  # noqa: E402
from .web import Item  # noqa: E402
from .window import Window  # noqa: E402
from .ytsync import AccountSync  # noqa: E402

IDLE_QUIT = 15 * 60  # hidden and paused this long: quit (the session is saved)


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.win = None
        self.idle = 0

    def do_startup(self):
        Adw.Application.do_startup(self)
        self.settings = Settings()
        lang.init(self.settings["lang"])
        GLib.set_application_name("Plain Media")
        self.playlists, self.history, self.downloads = Playlists(), History(), Downloads()
        self.streams = Streams(self.settings)
        self.streams.cleanup()
        root = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_MUSIC) or os.path.expanduser("~/Music")
        self.library = Library(root, self.downloads)
        self.videos = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS) or os.path.expanduser("~/Videos")
        self.downloader = Downloader(self.streams, self.downloads, self.settings, root, self.videos, lambda: GLib.idle_add(self._downloads_changed))
        self.follows, self.feed, self.custom, self.resume = Follows(), Feed("feed.json"), CustomFeeds(), Resume()
        self.account, self.botcheck = Account(), BotCheck()
        yt.hooks.update(members=self.account.info, bot=self._bot, **{"pass": self.botcheck.current})
        def post(f, *a):
            GLib.idle_add(lambda: f(*a) and False)
        self.spotify = Sync(self.playlists, post, self._save_synced)
        self.ytsync = AccountSync(self.account, self.follows, self.playlists, self.settings, post)
        self.spotify.listeners.append(self._watch_idle)
        self.phone = PhoneSync(self.library, self.downloads, self.settings, post, self._phone_songs)
        if self.settings["phone"]:
            self.phone.start()
        self.player = Player(self.streams, self.downloads, self.history, self.settings)
        self.player.busy_downloads = lambda: [j.t["key"] for j in list(self.downloader.live.values())]
        self.player.resume = self.resume
        self.player.connect("state", self._watch_idle)
        self.outputs = Outputs(self.settings)
        self.outputs.listeners.append(self._output_changed)
        self._output_changed()
        self.discord = Discord(self.player, self.settings)
        quit_ = Gio.SimpleAction(name="quit")
        quit_.connect("activate", lambda *_: self.quit())
        self.add_action(quit_)
        self.css = Gtk.CssProvider()
        self.restyle()
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        for s in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, s, self.quit)

    def _output_changed(self):
        self.player.set_output(self.outputs.target)
        if self.win:
            self.win.output_changed()

    def restyle(self):
        """Bring the window to the theme in the settings; open windows change at once."""
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK if theme.is_dark(self.settings) else Adw.ColorScheme.FORCE_LIGHT)
        self.css.load_from_string(theme.css(self.settings) + widgets.CSS)

    def do_activate(self):
        if not self.win:
            self.win = Window(self)
            self.player.restore()
            self.mpris = Mpris(self.player, APP_ID, self.activate, self.quit, self.win.set_volume)
            widgets.bg(widgets.Images.trim_disk, lambda *_: None)
            self.downloader.resume()
            GLib.timeout_add_seconds(5, lambda: self._auto_sync() and False)
            GLib.timeout_add_seconds(300, self._auto_sync)
        self.win.present()
        self._watch_idle()

    def do_open(self, files, _n, _hint):
        """Songs and videos opened from the file manager, and YouTube or Spotify links."""
        self.do_activate()
        songs = []
        for f in files:
            if f.get_uri_scheme() in ("http", "https", "spotify"):
                self.win.do_search(f.get_uri())
                return
            if f.get_path():
                songs.append(f.get_path())

        def read():
            from . import tags
            saved, out = self.downloads.by_path(), []
            for p in songs:
                i = tags.read(p) or {} if p not in saved else None
                out.append(saved[p][0] if i is None else Track(p, i.get("title") or os.path.splitext(os.path.basename(p))[0], i.get("artist", ""), i.get("album", ""), i.get("dur", 0), i.get("thumb", "")))
            return out
        vids = [p for p in songs if os.path.splitext(p)[1].lower() in VIDEO]
        if vids:
            self.win.watch([Item("video", p, os.path.splitext(os.path.basename(p))[0]) for p in vids], 0)
        elif songs:
            widgets.bg(read, lambda ts, err: self.win.toast(err) if err else self.player.play_list(ts))

    def _auto_sync(self):
        if self.ytsync.due():
            self.ytsync.start(auto=True)
        return GLib.SOURCE_CONTINUE

    def _save_synced(self, tracks, name):
        return self.downloader.add(tracks, name, {"kind": "audio"}) if self.settings["sp_download"] else 0

    def _phone_songs(self):
        """Songs came from the phone, or are listed under other names now."""
        if self.win:
            self.win.reload_page("library")
            self.win.reload_page("home")

    def _bot(self, vid):
        """Worker threads: YouTube's "not a bot" answer came up for [vid], or (None) a video worked again."""
        if vid:
            self.botcheck.met(vid)
            GLib.idle_add(lambda: self.win and self.win.bot_toast() and False)

    def _downloads_changed(self):
        if self.win:
            self.win.downloads_changed()
        self._watch_idle()
        return GLib.SOURCE_REMOVE

    def busy(self):
        """Work that goes on when the window is closed."""
        return bool(self.downloader.busy or self.spotify.running or self.phone.active or self.win.video_open)

    def _watch_idle(self, *_):
        """No invisible process is left behind: one timer, only while hidden, paused and not downloading."""
        rest = bool(self.win) and not self.win.get_visible() and not self.player.playing and not self.busy()
        if rest and not self.idle:
            self.idle = GLib.timeout_add_seconds(IDLE_QUIT, self.quit)
        elif not rest and self.idle:
            GLib.source_remove(self.idle)
            self.idle = 0

    def quit(self, *_):
        self.idle = 0
        if self.win:
            self.settings["volume"] = round(self.player.volume, 3)
            self.win.close_video()
        self.spotify.stop()
        self.discord.close()
        self.outputs.close()
        self.phone.close()
        self.player.shutdown()
        self.downloader.stop()
        self.streams.cancel_except(())
        widgets.shutdown()
        Adw.Application.quit(self)
        return GLib.SOURCE_REMOVE


def main(argv):
    code = App().run(argv)
    # a worker thread may still wait for the network; everything is saved, so don't make the user wait for it
    os._exit(code)
