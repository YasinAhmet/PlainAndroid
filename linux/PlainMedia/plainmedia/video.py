"""The video window, a process of its own: `python -m plainmedia.video`. The player stays small, and closing the window frees everything.

The app writes JSON lines to stdin: {"items": [{id, title, channel, dur, at, path}], "i", "p", "volume", "speed", "region", "lang", "accent", "output"} opens a list,
{"pause": true} pauses, {"output": sink} moves the sound (null: silence, "": the system decides). This process answers on stdout: {"open": id}, {"pos": [id, seconds, duration]}, {"listen": [i, seconds]},
{"p": lines}, {"volume": v}, {"bot": id}; it ends when its window is closed.
"""
import json
import os
import sys
import tempfile
import threading

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gst", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gst, Gtk  # noqa: E402

from . import APP_ID, account, botcheck, lang, yt  # noqa: E402
from .grab import unstick  # noqa: E402
from .lang import tr  # noqa: E402
from .model import duration  # noqa: E402

SPEEDS = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)
CSS = """
window.video, .video .screen { background: #000; }
.video headerbar { background: #000; box-shadow: none; }
.video .controls { background: linear-gradient(transparent, rgba(0,0,0,.85)); color: #fff; padding: 28px 14px 10px 14px; }
.video .controls button.flat { color: #fff; }
.video scale trough highlight { background: var(--accent-color); }
.video scale trough { background: rgba(255,255,255,.3); }
"""


def tell(**msg):
    print(json.dumps(msg), flush=True)


def button(icon, tip, f):
    b = Gtk.Button(icon_name=icon, tooltip_text=tip, css_classes=["flat", "circular"], valign=Gtk.Align.CENTER, focus_on_click=False)
    b.update_property([Gtk.AccessibleProperty.LABEL], [tip])
    b.connect("clicked", lambda *_: f())
    return b


class Video:
    def __init__(self, app, job):
        self.app, self.items, self.i = app, [], 0
        self.info, self.run, self.start_at, self.ready, self.playing, self.tex = None, 0, 0, False, True, None
        self.aim, self.lock = None, threading.Lock()  # aim: where a jump that is still running goes
        self.dragging = self.hide_id = 0
        self.p, self.speed, self.volume, self.region, self.dub = job["p"], job["speed"], job["volume"], job["region"], ""
        self.output = job.get("output", "")
        self.mpd = tempfile.NamedTemporaryFile(prefix="plainmedia-", suffix=".mpd")
        self.av1 = any(Gst.ElementFactory.find(e) for e in ("dav1ddec", "av1dec", "avdec_av1", "vaav1dec", "nvav1dec"))
        self._pipeline()
        self._window()
        self.open(job)
        GLib.timeout_add(500, self._tick)
        GLib.timeout_add_seconds(5, self._report)

    # ---- window ----

    def _window(self):
        self.pic = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, hexpand=True, vexpand=True, css_classes=["screen"])
        self.spin = Adw.Spinner(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, width_request=48, height_request=48)
        self.note = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, visible=False)
        self.b_play = button("media-playback-pause-symbolic", tr("Play / pause (Space)", "Çal / duraklat (Boşluk)"), self.toggle)
        self.b_prev = button("media-skip-backward-symbolic", tr("Previous video (P)", "Önceki video (P)"), lambda: self.step(-1))
        self.b_next = button("media-skip-forward-symbolic", tr("Next video (N)", "Sonraki video (N)"), lambda: self.step(1))
        self.now, self.total = Gtk.Label(css_classes=["numeric"]), Gtk.Label(css_classes=["numeric"])
        self.seek = Gtk.Scale(hexpand=True, draw_value=False, adjustment=Gtk.Adjustment(upper=1, step_increment=5, page_increment=10))
        self.seek.connect("change-value", self._drag)
        self.vol = Gtk.Scale(width_request=90, draw_value=False, valign=Gtk.Align.CENTER, adjustment=Gtk.Adjustment(upper=1, step_increment=0.05, page_increment=0.1))
        self.vol.set_value(self.volume)
        self.vol.connect("value-changed", lambda s: self.set_volume(s.get_value()))
        self.opts = Gtk.MenuButton(icon_name="emblem-system-symbolic", tooltip_text=tr("Quality, speed, audio", "Kalite, hız, ses"), css_classes=["flat", "circular"],
                                   direction=Gtk.ArrowType.UP, valign=Gtk.Align.CENTER, focus_on_click=False)
        self.opts.set_create_popup_func(self._menu)
        self.b_full = button("view-fullscreen-symbolic", tr("Full screen (F)", "Tam ekran (F)"), self.full)
        top, low = Gtk.Box(spacing=8), Gtk.Box(spacing=4)
        for w in (self.now, self.seek, self.total):
            top.append(w)
        for w in (self.b_prev, button("media-seek-backward-symbolic", tr("Back 10 s (←)", "10 sn geri (←)"), lambda: self.skip(-10)), self.b_play,
                  button("media-seek-forward-symbolic", tr("Forward 10 s (→)", "10 sn ileri (→)"), lambda: self.skip(10)), self.b_next,
                  Gtk.Image(icon_name="audio-volume-high-symbolic", margin_start=8), self.vol, Gtk.Box(hexpand=True),
                  button("audio-headphones-symbolic", tr("Listen only (L)", "Yalnızca dinle (L)"), self.listen), self.opts, self.b_full):
            low.append(w)
        self.controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.END, css_classes=["controls"])
        self.controls.append(top)
        self.controls.append(low)
        self.fade = Gtk.Revealer(child=self.controls, reveal_child=True, transition_type=Gtk.RevealerTransitionType.CROSSFADE, valign=Gtk.Align.END)
        over = Gtk.Overlay(child=self.pic)
        for w in (self.spin, self.note, self.fade):
            over.add_overlay(w)
        self.title = Adw.WindowTitle()
        self.view = Adw.ToolbarView(content=over)
        self.view.add_top_bar(Adw.HeaderBar(title_widget=self.title))
        w = self.win = Adw.ApplicationWindow(application=self.app, content=self.view, default_width=1000, default_height=620, css_classes=["video"], width_request=480, height_request=320)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        w.add_controller(keys)
        move = Gtk.EventControllerMotion()
        move.connect("motion", self._moved)
        w.add_controller(move)
        click = Gtk.GestureClick(button=1)
        click.connect("pressed", lambda _g, n, _x, _y: self.full() if n == 2 else self.toggle())
        self.pic.add_controller(click)
        unstick(w)
        w.connect("close-request", self._close)
        w.connect("notify::fullscreened", self._fulled)

    def _fulled(self, *_):
        f = self.win.is_fullscreen()
        self.view.set_reveal_top_bars(not f)
        self.b_full.set_icon_name("view-restore-symbolic" if f else "view-fullscreen-symbolic")

    def full(self):
        self.win.unfullscreen() if self.win.is_fullscreen() else self.win.fullscreen()

    def _moved(self, _c, x, y):
        if (x, y) != getattr(self, "mouse", None):  # GTK also reports a resting mouse when the picture under it changes
            self.mouse = (x, y)
            self._show()

    def _show(self):
        self.fade.set_reveal_child(True)
        self.win.set_cursor(None)
        if self.hide_id:
            GLib.source_remove(self.hide_id)
        self.hide_id = GLib.timeout_add(2600, self._hide)

    def _hide(self):
        self.hide_id = 0
        pop = self.opts.get_popover()
        if self.playing and self.ready and not (pop and pop.get_mapped()):
            self.fade.set_reveal_child(False)
            if self.win.is_fullscreen():
                self.win.set_cursor(Gdk.Cursor.new_from_name("none"))
        return GLib.SOURCE_REMOVE

    def _key(self, _c, key, _code, mods):
        if mods & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            if key in (Gdk.KEY_w, Gdk.KEY_q):
                self.win.close()
                return True
            return False
        n = Gdk.keyval_name(Gdk.keyval_to_lower(key)) or ""
        f = {"space": self.toggle, "k": self.toggle, "left": lambda: self.skip(-10), "right": lambda: self.skip(10), "j": lambda: self.skip(-10),
             "up": lambda: self.vol.set_value(self.volume + 0.05), "down": lambda: self.vol.set_value(self.volume - 0.05), "f": self.full, "f11": self.full,
             "m": lambda: self.vol.set_value(0 if self.volume else 0.8), "n": lambda: self.step(1), "p": lambda: self.step(-1), "l": self.listen,
             "home": lambda: self.go(0), "escape": lambda: self.win.is_fullscreen() and self.full()}.get(n.lower())
        if f:
            f()
            self._show()
        return bool(f)

    def _menu(self, _):
        g, m = Gio.SimpleActionGroup(), Gio.Menu()

        def choice(name, title, vals, now, put):
            a = Gio.SimpleAction.new_stateful(name, GLib.VariantType("s"), GLib.Variant("s", str(now)))
            a.connect("activate", lambda _a, v: put(v.get_string()))
            g.add_action(a)
            sub = Gio.Menu()
            for v, t in vals:
                sub.append(t, f"m.{name}::{v}")
            m.append_submenu(title, sub)
        if self.info:
            cs = yt.video_choices(self.info.formats, self.av1)
            now = yt.closest(cs, self.p)
            choice("p", tr("Quality", "Kalite") + (f" ({now[0]}p)" if now else ""), [(c[0], f"{c[0]}p{c[2] if c[2] > 30 else ''}") for c in cs], now and now[0], self.set_quality)
            ls = yt.languages(self.info.formats)
            if ls:
                choice("dub", tr("Audio language", "Ses dili"), [(c, n + (tr(" (original)", " (özgün)") if o else "")) for c, n, o in ls], self.dub or ls[0][0], self.set_dub)
        choice("speed", tr(f"Speed ({self.speed:g}×)", f"Hız ({self.speed:g}×)"), [(v, f"{v:g}×") for v in SPEEDS], self.speed, self.set_speed)
        pop = Gtk.PopoverMenu(menu_model=m)
        pop.insert_action_group("m", g)
        self.opts.set_popover(pop)

    # ---- pipeline ----

    def _pipeline(self):
        self.bin = Gst.ElementFactory.make("playbin3", None)
        self.bin.set_property("flags", 0x1 | 0x2 | 0x10)
        self.bin.set_property("audio-filter", Gst.ElementFactory.make("scaletempo", None))
        out = Gst.parse_bin_from_description("videoconvert name=c ! appsink name=v sync=true max-buffers=2 drop=true emit-signals=true caps=video/x-raw,format=(string){I420,NV12}", True)
        self.sink = out.get_by_name("v")
        self.sink.connect("new-sample", lambda s: self._frame(s.emit("pull-sample")))
        self.sink.connect("new-preroll", lambda s: self._frame(s.emit("pull-preroll")))
        self.bin.set_property("video-sink", out)
        sink = os.environ.get("PLAINMEDIA_SINK")
        if sink:
            self.bin.set_property("audio-sink", Gst.parse_bin_from_description(sink, True))
        self.audio = None if sink else Gst.ElementFactory.make("pulsesink", None)
        if self.audio:
            self.bin.set_property("audio-sink", self.audio)
        bus = self.bin.get_bus()
        bus.add_signal_watch()
        bus.connect("message::eos", lambda *_: self._ended())
        bus.connect("message::error", lambda _b, m: self._failed(m.parse_error()[0].message))
        bus.connect("message::async-done", self._loaded)
        bus.connect("message::buffering", self._buffering)
        self.set_output(self.output)
        self.colors = {}

    def _frame(self, sample):
        """Streaming thread: the decoder's planes go to GTK as they are; the graphics card turns them into colours."""
        s, buf = sample.get_caps().get_structure(0), sample.get_buffer()
        w, h = s.get_value("width"), s.get_value("height")
        ys, hh = (w + 3) & ~3, (h + 1) & ~1
        planar = s.get_value("format") == "I420"
        cs = ((((w + 1) & ~1) // 2) + 3) & ~3
        b = Gdk.MemoryTextureBuilder()
        b.set_bytes(GLib.Bytes.new(buf.extract_dup(0, buf.get_size())))
        b.set_width(w)
        b.set_height(h)
        b.set_format(Gdk.MemoryFormat.G8_B8_R8_420 if planar else Gdk.MemoryFormat.G8_B8R8_420)
        b.set_offset(0, 0)
        b.set_stride_for_plane(0, ys)
        b.set_offset(1, ys * hh)
        b.set_stride_for_plane(1, cs if planar else ys)
        if planar:
            b.set_offset(2, ys * hh + cs * hh // 2)
            b.set_stride_for_plane(2, cs)
        b.set_color_state(self._color(s.get_string("colorimetry") or "", h))
        tex = b.build()
        with self.lock:
            first, self.tex = self.tex is None, tex
        if first:  # else the one waiting to be drawn is replaced
            GLib.idle_add(self._draw, priority=GLib.PRIORITY_DEFAULT)
        return Gst.FlowReturn.OK

    def _color(self, name, h):
        old = "601" in name or not name and h < 720
        if old not in self.colors:
            p = Gdk.CicpParams()
            p.set_color_primaries(6 if old else 1)
            p.set_transfer_function(13)
            p.set_matrix_coefficients(6 if old else 1)
            p.set_range(Gdk.CicpRange.NARROW)
            self.colors[old] = p.build_color_state()
        return self.colors[old]

    def _draw(self):
        with self.lock:
            tex, self.tex = self.tex, None
        self.pic.set_paintable(tex)
        return GLib.SOURCE_REMOVE

    # ---- what plays ----

    @property
    def it(self):
        return self.items[self.i]

    def open(self, job):
        self._report()
        self.items, self.i, self.playing = job["items"], job["i"], True
        self.load(self.it.get("at") or 0)
        self.win.present()

    def load(self, at=0):
        self.run += 1
        run, it = self.run, self.it
        self._stop()
        self.info, self.start_at, self.dub = None, at, ""
        self.spin.set_visible(True)
        self.note.set_visible(False)
        self.pic.set_paintable(None)
        self.title.set_title(it["title"])
        self.title.set_subtitle(it.get("channel", ""))
        self.win.set_title(it["title"])
        self.b_prev.set_sensitive(self.i > 0)
        self.b_next.set_sensitive(self.i + 1 < len(self.items))
        self._show()
        tell(open=it["id"])
        if it.get("path"):
            self._uri(GLib.filename_to_uri(it["path"], None))
            return

        def work():
            try:
                r = yt.info(it["id"], alt_region=self.region)
                GLib.idle_add(lambda: run == self.run and self._got(r) and False)
            except Exception as e:
                if getattr(e, "bot", False):
                    tell(bot=it["id"])
                text = str(e) or type(e).__name__
                GLib.idle_add(lambda: run == self.run and self._failed(text) and False)
        threading.Thread(target=work, daemon=True).start()

    def _got(self, info):
        self.info = info
        got = yt.closest(yt.video_choices(info.formats, self.av1), self.p)
        v, a = got and yt.pick_video(info.formats, got[0], got[1]), yt.pick_audio(info.formats, lang=self.dub or None)
        if not v or not v.get("indexRange") or not a.get("indexRange"):
            self._failed(tr("YouTube offers no picture for this video", "YouTube bu video için görüntü sunmuyor"))
            return
        self.mpd.seek(0)
        self.mpd.truncate()
        self.mpd.write(yt.manifest(v, a, info.dur).encode())
        self.mpd.flush()
        self._uri("file://" + self.mpd.name)

    def _stop(self):
        self.bin.set_state(Gst.State.NULL)
        bus = self.bin.get_bus()
        bus.set_flushing(True)  # what the old video still had to say is not about the next one
        bus.set_flushing(False)
        self.ready, self.aim = False, None

    def _uri(self, uri):
        self._stop()
        self.bin.set_property("uri", uri)
        self.bin.set_state(Gst.State.PAUSED)
        self._icon()

    def _loaded(self, *_):
        self.aim = None
        if not self.ready:
            self.ready = True
            if self.start_at or self.speed != 1:
                at, self.start_at = self.start_at, 0
                self._seek(at)
            if self.playing:
                self.bin.set_state(Gst.State.PLAYING)
        self.spin.set_visible(False)
        self._icon()

    def _buffering(self, _b, m):
        pct = m.parse_buffering()
        if self.ready and self.playing:
            self.spin.set_visible(pct < 100)
            self.bin.set_state(Gst.State.PAUSED if pct < 100 else Gst.State.PLAYING)

    def _failed(self, text):
        self.bin.set_state(Gst.State.NULL)
        self.ready = False
        self.spin.set_visible(False)
        self.note.set_label(text)
        self.note.set_visible(True)
        self.fade.set_reveal_child(True)

    def _ended(self):
        tell(pos=[self.it["id"], self.length(), self.length()])
        if self.i + 1 < len(self.items):
            self.step(1)
        else:
            self.playing = False
            self.bin.set_state(Gst.State.PAUSED)
            self._icon()
            self._show()

    def step(self, d):
        if 0 <= self.i + d < len(self.items):
            self._report()
            self.i += d
            self.playing = True
            self.load(self.it.get("at") or 0)

    # ---- transport ----

    def _icon(self):
        self.b_play.set_icon_name(f"media-playback-{'pause' if self.playing else 'start'}-symbolic")
        busy = self.playing and self.ready
        if busy and not getattr(self, "awake", 0):
            self.awake = self.app.inhibit(self.win, Gtk.ApplicationInhibitFlags.IDLE, "video")
        elif not busy and getattr(self, "awake", 0):
            self.app.uninhibit(self.awake)
            self.awake = 0

    def toggle(self):
        self.playing = not self.playing
        if self.ready:
            if self.playing and self.length() - self.position() < 1:
                self._seek(0)
            self.bin.set_state(Gst.State.PLAYING if self.playing else Gst.State.PAUSED)
        self._icon()
        self._show()

    def position(self):
        if self.aim is not None:
            return float(self.aim)
        ok, ns = self.bin.query_position(Gst.Format.TIME) if self.ready else (False, 0)
        return ns / Gst.SECOND if ok else float(self.start_at)

    def length(self):
        ok, ns = self.bin.query_duration(Gst.Format.TIME) if self.ready else (False, 0)
        return ns / Gst.SECOND if ok and ns > 0 else float(self.it.get("dur") or 0) if self.items else 0.0

    def _seek(self, sec):
        self.aim = max(sec, 0)
        self.bin.seek(self.speed, Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT | Gst.SeekFlags.SNAP_NEAREST,
                      Gst.SeekType.SET, int(max(sec, 0) * Gst.SECOND), Gst.SeekType.NONE, 0)

    def go(self, sec):
        if self.ready:
            self._seek(min(sec, max(self.length() - 1, 0)))
        self._time(sec)

    def skip(self, d):
        self.go(max(0, self.position() + d))

    def _drag(self, _s, _how, v):
        if self.dragging:
            GLib.source_remove(self.dragging)
        v = max(0, min(v, self.length()))
        self._time(v)

        def go():
            self.dragging = 0
            self.go(v)
            return GLib.SOURCE_REMOVE
        self.dragging = GLib.timeout_add(150, go)
        self._show()
        return False

    def _time(self, v):
        self.now.set_label(duration(int(v)) or "0:00")

    def _tick(self):
        n = self.length()
        if not self.dragging and self.fade.get_reveal_child():
            self.seek.get_adjustment().set_upper(max(n, 1))
            self.seek.set_value(self.position())
            self._time(self.position())
            self.total.set_label(duration(int(n)) or "0:00")
        return GLib.SOURCE_CONTINUE

    def set_output(self, name):
        self.output = name
        if name and self.audio and self.audio.get_property("device") != name:
            self.audio.set_property("device", name)
        self._loudness()

    def _loudness(self):
        """With no device to play on the picture goes on in silence."""
        self.bin.set_property("volume", 0.0 if self.output is None else self.volume ** 3)

    def set_volume(self, v):
        self.volume = max(0.0, min(v, 1.0))
        self._loudness()
        tell(volume=round(self.volume, 3))

    def set_speed(self, v):
        self.speed = float(v)
        if self.ready:
            self._seek(self.position())

    def set_quality(self, v):
        self.p = int(v)
        tell(p=self.p)
        self._again()

    def set_dub(self, v):
        self.dub = v
        self._again()

    def _again(self):
        if self.info:
            self.start_at = self.position()
            self.spin.set_visible(True)
            self._got(self.info)

    def listen(self):
        at, i = self.position(), self.i
        self.win.close()
        tell(listen=[i, at])

    def _report(self):
        if self.items and self.ready:
            at, n = self.position(), self.length()
            self.it["at"] = at if n - at > 15 else 0
            tell(pos=[self.it["id"], at, n])
        return GLib.SOURCE_CONTINUE

    def _close(self, *_):
        self._report()
        self.win.set_visible(False)
        self.bin.set_state(Gst.State.NULL)
        GLib.timeout_add(150, self.app.quit)
        return True


class App(Adw.Application):
    def __init__(self, job):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.job, self.v = job, None

    def do_activate(self):
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        css = Gtk.CssProvider()
        css.load_from_string(f":root {{ --accent-color: {self.job['accent']}; }}" + CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.v = Video(self, self.job)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in sys.stdin:
            GLib.idle_add(self._got, json.loads(line))
        GLib.idle_add(self.v.win.close)  # the app is gone

    def _got(self, m):
        if "items" in m:
            self.v.open(m)
        elif "output" in m:
            self.v.set_output(m["output"])
        elif m.get("pause") and self.v.playing:
            self.v.toggle()
        return GLib.SOURCE_REMOVE


def main():
    job = json.loads(sys.stdin.readline())
    lang.init(job.get("lang", "system"))
    Gst.init(None)
    GLib.set_prgname(APP_ID)
    a, b = account.Account(), botcheck.BotCheck()
    yt.hooks.update(members=a.info, bot=b.met, **{"pass": b.current})
    App(job).run([])
    os._exit(0)


if __name__ == "__main__":
    main()
