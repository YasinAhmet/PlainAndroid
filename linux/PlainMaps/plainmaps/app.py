"""The application: one window; GPX, KML and KMZ files open in it as trails."""
import os
import sys

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, lang  # noqa: E402
from .store import Settings  # noqa: E402


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.win = None

    def do_activate(self):
        if not self.win:
            settings = Settings()
            lang.init(settings["lang"])
            from .widgets import CSS
            from .window import Window, set_scheme
            css = Gtk.CssProvider()
            css.load_from_string(CSS)
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            set_scheme(settings)
            self.win = Window(self, settings)
        self.win.present()

    def do_open(self, files, n, hint):
        self.activate()
        self.win.trek.open_files(files)


def main():
    GLib.set_prgname(APP_ID)
    GLib.set_application_name("Plain Maps")
    code = App().run(sys.argv)
    sys.stdout.flush()
    os._exit(code)  # the loading threads may be waiting for a server
