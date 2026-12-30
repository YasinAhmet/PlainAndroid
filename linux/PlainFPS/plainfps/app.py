import csv
import locale
import os
import shlex
import subprocess
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import ring  # noqa: E402
from .grab import unstick  # noqa: E402
from .graph import Graph  # noqa: E402

APP_ID = "app.plain.Fps"
RUN = os.path.join(os.path.dirname(os.path.realpath(__file__)), "run.sh")
RANGES = (10, 30, 60, 300, 600)

TR = {
    "Average": "Ortalama", "1% low": "%1 en düşük", "0.1% low": "%0,1 en düşük", "Worst frame": "En kötü kare",
    "Now": "Şimdi", "Frames per second": "Saniyedeki kare", "Frame time": "Kare süresi", "Run…": "Çalıştır…", "Run": "Çalıştır",
    "Cancel": "Vazgeç", "Freeze": "Dondur", "Save as CSV": "CSV olarak kaydet", "Game": "Oyun", "Time range": "Zaman aralığı",
    "No game running": "Çalışan oyun yok",
    "Start a program with “Run…”, or put this into the game's launch options in Steam and start the game:":
        "“Çalıştır…” ile bir program aç ya da şunu Steam'de oyunun başlatma seçeneklerine yazıp oyunu başlat:",
    "Copy": "Kopyala", "Copied": "Kopyalandı", "Run a game": "Oyun çalıştır", "Command to start it with": "Başlatma komutu",
    "Saved": "Kaydedildi", "s": "sn", "min": "dk",
}
_tr = (locale.setlocale(locale.LC_MESSAGES, "") or "").startswith("tr") if not os.environ.get("PLAINFPS_LANG") else os.environ["PLAINFPS_LANG"] == "tr"


def L(s):
    return TR[s] if _tr else s


CSS = """
.tile { background: #303030; border-radius: 12px; padding: 10px 14px; }
.tile .value { font-size: 22px; font-weight: 600; }
.graph { background: #303030; border-radius: 12px; padding: 12px 8px 4px; }
.graph > label { margin-left: 8px; }
"""


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Plain FPS", default_width=820, default_height=640)
        self.sources, self.current, self.shown, self.frozen = {}, None, [], None

        self.games = Gtk.DropDown.new_from_strings([])
        self.games.set_tooltip_text(L("Game"))
        self.games.connect("notify::selected", self.picked)
        self.range = Gtk.DropDown.new_from_strings([f"{r} {L('s')}" if r <= 60 else f"{r // 60} {L('min')}" for r in RANGES])
        self.range.set_selected(2)
        self.range.set_tooltip_text(L("Time range"))
        self.range.connect("notify::selected", lambda *_: self.draw())
        run = Gtk.Button(label=L("Run…"))
        run.connect("clicked", self.ask)
        self.freeze = Gtk.ToggleButton(icon_name="media-playback-pause-symbolic", tooltip_text=L("Freeze"))
        self.freeze.connect("toggled", self.toggle)
        self.save = Gtk.Button(icon_name="document-save-symbolic", tooltip_text=L("Save as CSV"))
        self.save.connect("clicked", self.export)
        bar = Adw.HeaderBar()
        for b in (run, self.games):
            bar.pack_start(b)
        for b in (self.save, self.freeze, self.range):
            bar.pack_end(b)

        self.values = {}
        tiles = Gtk.Box(spacing=10, homogeneous=True)
        for key, name in (("now", "Now"), ("avg", "Average"), ("low1", "1% low"), ("low01", "0.1% low"), ("worst", "Worst frame")):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["tile"])
            self.values[key] = Gtk.Label(xalign=0, css_classes=["value"])
            box.append(Gtk.Label(label=L(name), xalign=0, css_classes=["dim-label"]))
            box.append(self.values[key])
            tiles.append(box)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=6, margin_bottom=12, margin_start=12, margin_end=12)
        body.append(tiles)
        self.fps = Graph("FPS", 60, name=L("Frames per second"))
        self.ms = Graph("ms", 20, 100, name=L("Frame time"))
        for g, name in ((self.fps, L("Frames per second")), (self.ms, L("Frame time") + " (ms)")):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["graph"])
            box.append(Gtk.Label(label=name, xalign=0, css_classes=["heading"]))
            box.append(g)
            body.append(box)

        option = f"{self.command()} %command%"
        copy = Gtk.Button(label=L("Copy"), css_classes=["pill"], halign=Gtk.Align.CENTER)
        copy.connect("clicked", lambda *_: (self.get_clipboard().set(option), self.toast(L("Copied"))))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.append(Gtk.Label(label=option, selectable=True, wrap=True, css_classes=["monospace"], justify=Gtk.Justification.CENTER))
        box.append(copy)
        empty = Adw.StatusPage(title=L("No game running"), child=box, description=GLib.markup_escape_text(
            L("Start a program with “Run…”, or put this into the game's launch options in Steam and start the game:")))
        self.stack = Gtk.Stack()
        self.stack.add_named(empty, "empty")
        self.stack.add_named(body, "graphs")
        self.toasts = Adw.ToastOverlay(child=self.stack)
        view = Adw.ToolbarView(content=self.toasts)
        view.add_top_bar(bar)
        self.set_content(view)
        unstick(self)
        self.ticks = 0
        self.tick()
        self.timer = GLib.timeout_add(250, self.tick)
        self.connect("close-request", lambda *_: GLib.source_remove(self.timer) and False)

    @staticmethod
    def command():
        """The installed command, or the script itself when run from the source folder."""
        return shlex.quote(os.environ.get("PLAINFPS_BIN") or RUN)

    def toast(self, s):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(s), timeout=3))

    def tick(self):
        if self.ticks % 4 == 0:
            ring.scan(self.sources)
        self.ticks += 1
        for s in self.sources.values():
            s.poll()
        now = time.monotonic()
        live = [s for s in self.sources.values() if s.last > now - 3]
        gone = self.current not in self.sources.values()
        # Follow the game that shows the most frames; stay with a chosen one for as long as it runs.
        if not self.freeze.get_active() and live and (gone or self.current not in live):
            self.current = max(live, key=lambda s: len(ring.since(s.times, now - 1)))
        elif gone and not self.freeze.get_active():
            self.current = None
        names = [s for s in self.sources.values() if s.times and (s in live or s is self.current)]
        if names != self.shown:
            self.shown = []  # so that picked() ignores the changes made here
            self.games.set_model(Gtk.StringList.new([s.label for s in names]))
            if self.current in names:
                self.games.set_selected(names.index(self.current))
            self.shown = names
        self.games.set_visible(bool(names))
        # Long ranges hold very many frames and hardly move: once a second is enough.
        if not self.freeze.get_active() and (RANGES[self.range.get_selected()] <= 60 or self.ticks % 4 == 0):
            self.draw()
        return GLib.SOURCE_CONTINUE

    def picked(self, *_):
        i = self.games.get_selected()
        if i < len(self.shown):
            self.current = self.shown[i]
            self.freeze.set_active(False)
            self.draw()

    def toggle(self, *_):
        self.frozen = (time.monotonic(), list(self.current.times)) if self.freeze.get_active() and self.current else None
        self.draw()

    def data(self):
        """(the time at the right edge, the frames in the chosen range)"""
        now, times = self.frozen or (time.monotonic(), self.current.times)
        if not self.frozen and times and now - times[-1] > 3:
            now = times[-1]  # the game has ended: its last graph stays
        return now, ring.since(times, now - RANGES[self.range.get_selected()])

    def draw(self):
        on = bool(self.current and self.current.times)
        self.stack.set_visible_child_name("graphs" if on else "empty")
        for w in (self.freeze, self.save, self.range):
            w.set_sensitive(on)
        if not on:
            return
        now, times = self.data()
        span = RANGES[self.range.get_selected()]
        for k, v in ring.stats(times, now).items():
            self.values[k].set_label("–" if v is None else f"{v:.1f} ms" if k == "worst" else f"{v:.0f}")
        self.fps.set_data(ring.per_second(times, now - span, now, 0.5 if span <= 60 else 1 if span <= 300 else 2), now, span)
        self.ms.set_data(ring.gaps(times), now, span)

    def ask(self, *_):
        d = Adw.AlertDialog(heading=L("Run a game"), body=L("Command to start it with"))
        e = Gtk.Entry(activates_default=True, placeholder_text="supertuxkart")
        d.set_extra_child(e)
        d.add_response("no", L("Cancel"))
        d.add_response("run", L("Run"))
        d.set_response_appearance("run", Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("run")
        d.connect("response", lambda _d, r: r == "run" and self.launch(e.get_text()))
        d.present(self)
        e.grab_focus()

    def launch(self, line):
        env = {k: v for k, v in os.environ.items() if k not in ("GSK_RENDERER", "GDK_DISABLE", "PYTHONPATH", "PLAINFPS_BIN")}
        try:
            cmd = shlex.split(line)
            if not cmd:
                return
            cmd[0] = os.path.expanduser(cmd[0])
            if not GLib.find_program_in_path(cmd[0]):
                raise FileNotFoundError(f"{cmd[0]}: not found")
            p = subprocess.Popen([RUN, *cmd], env=env, start_new_session=True, cwd=os.path.expanduser("~"))
            GLib.child_watch_add(GLib.PRIORITY_DEFAULT, p.pid, lambda *_: None)
        except (OSError, ValueError) as x:
            self.toast(str(x))

    def export(self, *_):
        _, times = self.data()
        d = Gtk.FileDialog(initial_name=f"{self.current.name}-{time.strftime('%Y%m%d-%H%M%S')}.csv".replace("/", "_"))

        def done(_d, res):
            try:
                path = d.save_finish(res).get_path()
                with open(path, "w", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["seconds", "frame_ms"])
                    w.writerows((f"{t - times[0]:.6f}", f"{m:.3f}") for t, m in ring.gaps(times))
                self.toast(L("Saved"))
            except GLib.Error:
                pass  # cancelled
            except OSError as x:
                self.toast(str(x))
        d.save(self, None, done)


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_startup(self):
        Adw.Application.do_startup(self)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        css = Gtk.CssProvider()
        css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_activate(self):
        (self.get_active_window() or Window(self)).present()


def main(argv):
    GLib.set_application_name("Plain FPS")
    return App().run(argv)
