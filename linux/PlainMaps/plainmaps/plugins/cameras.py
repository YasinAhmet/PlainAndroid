"""İBB's public cameras on the map: the traffic cameras of its traffic map (uym.ibb.gov.tr) and the live views of "İstanbul'u Seyret".
Pointing at one connects to it in a small card, a click keeps the card open and larger. A camera without a working stream shows
the traffic map's latest still pictures instead. While İBB sends nothing from any traffic camera, they are left off the map."""
import json
import random
import re
import threading
import time

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk  # noqa: E402

from .. import geo, net, store, style, text  # noqa: E402
from ..lang import tr  # noqa: E402
from ..mapview import rect, rgba  # noqa: E402
from ..widgets import bg, button, detail, label  # noqa: E402

LIST = "https://tkmservices.ibb.gov.tr/web/api/IntensityMap/v1/Camera"
SCENIC = "https://kamerayayin.ibb.istanbul/turistikcam/{}.stream/playlist.m3u8"
# istanbuluseyret.ibb.istanbul has no list with places, only a page for each view
VIEWS = (("Anadolu Hisarı", 41.0822, 29.0670, "anadoluhisari"), ("Beyazıt Kulesi 1", 41.0128, 28.96492, "beyazitkulesi1"), ("Beyazıt Kulesi 2", 41.0128, 28.96492, "beyazitkulesi2"),
         ("Beyazıt Meydanı", 41.01029, 28.96598, "beyazitmeydan"), ("Büyük Çamlıca", 41.02718, 29.06807, "buyukcamlica"), ("Dragos", 40.9081, 29.14418, "dragos"),
         ("Eminönü", 41.01905, 28.97017, "eminonu"), ("Emirgan", 41.10584, 29.05515, "emirgan"), ("Eyüp Sultan", 41.04704, 28.93478, "eyupsultan"),
         ("Hidiv Kasrı", 41.10548, 29.07291, "hidivkasri"), ("Kız Kulesi", 41.0211, 29.0041, "kizkulesi"), ("Pierre Loti", 41.05377, 28.93709, "pierreloti"),
         ("Salacak", 41.01736, 29.00785, "salacak"), ("Saraçhane", 41.01225, 28.95538, "sarachane"), ("Sultanahmet", 41.00681, 28.97899, "sultanahmet2"),
         ("Taksim Meydanı", 41.03797, 28.98642, "taksim"), ("Ulus Parkı", 41.05514, 29.03288, "ulusparki"))
AREA = 27.9, 40.7, 30.0, 41.7
MIN_Z, ICON_Z = 9.0, 12.5  # nothing below the first, dots up to the second
TRAFFIC, SCENE = 0x2F7DD1, 0xD9573F
SMALL, LARGE = 320, 600
WAIT = 12  # seconds for the first picture of a stream
TRIES, PAUSE = 3, 2  # how often all streams of a camera are tried, and the seconds in between: İBB's servers often answer only the second time
STEADY = 10  # a stream that broke after playing this many seconds gets all its tries again
RETRY = 300  # seconds between looks whether the traffic cameras are back


class Camera:
    def __init__(self, name, streams, images=(), scenic=False):
        self.name, self.streams, self.images, self.scenic = name, tuple(streams), tuple(images), scenic  # streams: tried in this order


class Spot:
    """A place with one or more cameras."""

    def __init__(self, lat, lon):
        self.lat, self.lon, self.x, self.y, self.cams = lat, lon, geo.mx(lon), geo.my(lat), []

    @property
    def scenic(self):
        return self.cams[0].scenic


def clean(name):
    """"02010 FİRUZKÖY BULVARI " → "Firuzköy Bulvarı"; the road names stay as they are written on the signs."""
    name = text.title(re.sub(r"^\d{5}\s+", "", " ".join(name.split())))
    return re.sub(r"\bTem\b", "TEM", name)


def _https(u):
    return isinstance(u, str) and u.startswith("https://")


def streams(url):
    """Where a traffic camera's stream is. The list names hls.ibb.gov.tr, which often refuses everyone; the servers İBB's own app
    CepTrafik plays from have the same streams under the same numbers, without encryption."""
    url = url.strip().rstrip(";") if isinstance(url, str) else ""
    m = re.fullmatch(r"https://hls\.ibb\.gov\.tr/tkm(\d+)/hls/(\d+)\.stream/playlist\.m3u8", url)
    return ([f"http://ibb-media{m[1]}.ibb.gov.tr:1935/live/{m[2]}.stream/playlist.m3u8"] if m else []) + ([url] if _https(url) else [])


def parse(data):
    """The traffic map's list → [(id, lat, lon, Camera)]. What does not look like a camera is left out."""
    out, seen = [], set()

    def add(m):
        try:
            id, la, lo = m["ID"], float(m["YCoord"]), float(m["XCoord"])
        except (KeyError, TypeError, ValueError):
            return
        urls, images = streams(m.get("VideoURL_SSL") or m.get("VideoURL")), [i for i in m.get("Images") or () if _https(i)]
        if id not in seen and geo.inside(AREA, la, lo) and (urls or images):
            seen.add(id)
            out.append((id, la, lo, Camera(clean(str(m.get("Name") or "")), urls, images)))
    for m in data if isinstance(data, list) else ():
        if isinstance(m, dict):
            add(m)
            for g in m.get("Group") or ():
                if isinstance(g, dict):
                    add(g)
    return out


def spots(traffic):
    by = {}
    for la, lo, c in [(la, lo, Camera(n, [SCENIC.format(s)], scenic=True)) for n, la, lo, s in VIEWS] + [(la, lo, c) for _, la, lo, c in traffic]:
        by.setdefault((round(la, 4), round(lo, 4), c.scenic), Spot(la, lo)).cams.append(c)
    return list(by.values())


def load(offline):
    """The traffic cameras: asked for once a day, else what was saved."""
    file = store.CACHE / "cameras.json"
    saved = store.read(file, {})
    if saved.get("list") and (offline or time.time() - saved.get("at", 0) < 86_400):
        return parse(saved["list"])
    if offline:
        return []
    try:
        data = json.loads(net.request(LIST, timeout=20))
        if found := parse(data):
            store.write(file, {"at": int(time.time()), "list": data})
            return found
    except (OSError, ValueError):
        pass
    return parse(saved.get("list"))


def stills(cam):
    """The camera's last pictures, oldest first; none when the service answers with its "no picture" sign, the same for all of them."""
    l = [net.request(u, timeout=10) for u in reversed(cam.images)]
    return [Gdk.Texture.new_from_bytes(GLib.Bytes.new(b)) for b in l] if len(set(l)) > 1 else []


def sending(cams, n=6):
    """Whether İBB's traffic cameras send anything: a few of them are asked, as single ones are often broken."""
    for c in random.sample(cams, min(n, len(cams))):
        for u in c.streams:
            try:
                if net.request(u, timeout=8).lstrip().startswith(b"#EXTM3U"):
                    return True
            except OSError:
                pass
        try:
            if stills(c):
                return True
        except (OSError, GLib.Error):
            pass
    return False


def following(n, round, count):
    """What to try after the [n]th of [count] streams failed in this [round] (from 1): (stream, round), or None when all tries are used up."""
    return (n + 1, round) if n + 1 < count else (0, round + 1) if count and round < TRIES else None


class Stream:
    """Plays a live stream, always without sound. [frame](texture) and [failed](text) are called on the main thread."""

    def __init__(self, url, frame, failed):
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
        Gst.init(None)
        self.Gst, self.frame, self.failed, self.latest = Gst, frame, failed, None
        self.lock = threading.Lock()
        self.pipe = Gst.ElementFactory.make("playbin3")
        if not self.pipe:
            raise OSError(tr("GStreamer's playback plugins are missing", "GStreamer oynatma eklentileri eksik"))
        self.pipe.set_property("flags", 1)  # GstPlayFlags: only the picture, the sound is not even decoded
        self.pipe.set_property("uri", url)
        sink = Gst.parse_bin_from_description("videoconvertscale ! video/x-raw,format=RGBA,width=960,pixel-aspect-ratio=1/1 ! appsink name=out emit-signals=true max-buffers=2 drop=true", True)
        sink.get_by_name("out").connect("new-sample", self._sample)
        self.pipe.set_property("video-sink", sink)
        self.bus = self.pipe.get_bus()
        self.bus.add_signal_watch()
        self.bus.connect("message::error", lambda _, m: self._fail(m.parse_error()[0].message))
        self.bus.connect("message::eos", lambda *_: self._fail(tr("The stream ended", "Yayın bitti")))
        self.pipe.set_state(Gst.State.PLAYING)

    def _sample(self, sink):
        s = sink.emit("pull-sample")
        if s:
            c, b = s.get_caps().get_structure(0), s.get_buffer()
            w, h = c.get_value("width"), c.get_value("height")
            t = Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(b.extract_dup(0, b.get_size())), b.get_size() // h)
            with self.lock:
                waiting, self.latest = self.latest, t
            if not waiting:
                GLib.idle_add(self._show)
        return self.Gst.FlowReturn.OK

    def _show(self):
        with self.lock:
            t, self.latest = self.latest, None
        if self.pipe and t:
            self.frame(t)
        return False

    def _fail(self, message):
        if self.pipe:
            self.stop()
            self.failed(message)

    def stop(self):
        pipe, self.pipe = self.pipe, None
        if pipe:
            self.bus.remove_signal_watch()
            # closing the connections may take a moment
            threading.Thread(target=pipe.set_state, args=(self.Gst.State.NULL,), daemon=True).start()


class Card(Gtk.Box):
    """The picture of a spot's camera, next to its icon."""

    def __init__(self, plugin, spot, pinned):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["camera"], halign=Gtk.Align.START, valign=Gtk.Align.START, overflow=Gtk.Overflow.HIDDEN)
        self.plugin, self.spot, self.pinned = plugin, spot, False
        self.stream, self.timers, self.token, self.closed, self.size = None, [], 0, False, 60.0
        self.head = Gtk.Box(spacing=6, margin_start=10, margin_end=4, margin_top=4, margin_bottom=4)
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.name = label("", "big", max_width_chars=1)
        self.sub = label(tr("Live view", "Canlı manzara") + " · İstanbul'u Seyret" if spot.scenic else tr("Traffic camera", "Trafik kamerası") + " · İBB", "sub", max_width_chars=1)
        v.append(self.name)
        v.append(self.sub)
        self.head.append(v)
        if len(spot.cams) > 1:
            self.pick = Adw.ToggleGroup(valign=Gtk.Align.CENTER)
            for i in range(len(spot.cams)):
                self.pick.add(Adw.Toggle(name=str(i), label=str(i + 1), tooltip=spot.cams[i].name))
            self.pick.connect("notify::active", lambda *_: self.play(self.pick.get_active()))
            self.head.append(self.pick)
        self.close = button(icon="window-close-symbolic", tip=tr("Close", "Kapat"), on_click=lambda: plugin.close(), css=("flat", "circular"))
        self.head.append(self.close)
        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True)
        self.note = label("", "note", wrap=True, xalign=0.5, justify=Gtk.Justification.CENTER)
        self.spin = Adw.Spinner(width_request=28, height_request=28)
        self.again = button(tr("Try again", "Yeniden dene"), on_click=lambda: self.play(self.at), css=("pill",))
        self.again.set_halign(Gtk.Align.CENTER)
        self.wait = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, margin_start=16, margin_end=16)
        for w in (self.spin, self.note, self.again):
            self.wait.append(w)
        self.live = Gtk.Label(css_classes=["live"], halign=Gtk.Align.START, valign=Gtk.Align.START, margin_start=8, margin_top=8)
        self.room = Gtk.Box()  # gives the size: a picture asks for its own
        self.over = Gtk.Overlay(child=self.room, css_classes=["screen"], overflow=Gtk.Overflow.HIDDEN)
        self.over.add_overlay(self.picture)
        self.over.add_overlay(self.wait)
        self.over.add_overlay(self.live)
        self.append(self.over)
        self.append(self.head)
        self.anim = None
        self.pin(pinned)
        self.play(0)

    # ---- size and place
    def pin(self, on):
        self.pinned = on
        self.set_can_target(on)  # while only pointed at, the map below keeps the pointer
        self.close.set_visible(on)
        if len(self.spot.cams) > 1:
            self.pick.set_visible(on)
        self.again.set_visible(on and self.failed)
        goal = min(LARGE if on else SMALL, max(200, self.plugin.view.get_width() - 24), max(200, (self.plugin.view.get_height() - 90) * 16 / 9))
        if self.anim:
            self.anim.pause()
        self.anim = Adw.TimedAnimation.new(self.plugin.view, self.size, goal, 200, Adw.CallbackAnimationTarget.new(self._grow))
        self.anim.play()

    failed, at, since = False, 0, 0.0

    def _grow(self, w):
        self.size = w
        self.room.set_size_request(round(w), round(w * 9 / 16))
        self.place()

    def place(self):
        """Above its icon, or below when there is no room; always whole inside the map."""
        view = self.plugin.view
        x, y = view.to_screen(self.spot.x, self.spot.y)
        w, h = round(self.size), round(self.size * 9 / 16) + max(46, self.head.measure(Gtk.Orientation.VERTICAL, -1)[1] + 8)
        top = y - 18 - h if y - 18 - h >= 8 else y + 18
        self.set_margin_start(int(max(8, min(x - w / 2, view.get_width() - w - 8))))
        self.set_margin_top(int(max(8, min(top, view.get_height() - h - 8))))

    # ---- pictures
    def _stop(self):
        self.token += 1
        for t in self.timers:
            GLib.source_remove(t)
        self.timers = []
        if self.stream:
            self.stream.stop()
            self.stream = None

    def leave(self):
        self.closed = True
        self._stop()
        if self.anim:
            self.anim.pause()

    def _after(self, ms, fn, repeat=False):
        def run():
            if not repeat:
                self.timers.remove(id)
            fn()
            return repeat
        id = GLib.timeout_add(ms, run)
        self.timers.append(id)

    def _say(self, words, busy=False):
        self.failed = not busy and bool(words)
        self.wait.set_visible(bool(words))
        self.spin.set_visible(busy)
        self.note.set_label(words)
        self.again.set_visible(self.failed and self.pinned)

    def play(self, i):
        self._stop()
        self.at, cam = i, self.spot.cams[i]
        self.name.set_label(cam.name)
        self.picture.set_paintable(None)
        self.live.set_visible(False)
        if self.plugin.win.settings["offline"]:
            self._say(tr("Offline mode is on (Settings)", "Çevrimdışı kip açık (Ayarlar)"))
            return
        self._waiting(1)
        self._connect(cam, 0) if cam.streams else self._stills(cam)

    def _connect(self, cam, n, round=1):
        """The camera's [n]th stream. All are tried a few times, then its still pictures are shown."""
        self._stop()
        self._waiting(round)
        t = self.token
        try:
            self.stream = Stream(cam.streams[n], lambda p: t == self.token and self._frame(p), lambda _: t == self.token and self._broke(cam, n, round))
        except (ImportError, ValueError, OSError, GLib.Error):
            self._stills(cam, tr("Live pictures need GStreamer: sudo apt install gir1.2-gstreamer-1.0 gstreamer1.0-plugins-good gstreamer1.0-libav",
                                 "Canlı görüntü için GStreamer gerekli: sudo apt install gir1.2-gstreamer-1.0 gstreamer1.0-plugins-good gstreamer1.0-libav"))
            return
        self._after(WAIT * 1000, lambda: None if self.live.get_visible() else self._broke(cam, n, round))

    def _waiting(self, round):
        self.live.set_visible(False)
        self.picture.set_paintable(None)
        self._say(tr("Connecting…", "Bağlanıyor…") if round == 1 else tr("Trying again…", "Tekrar deneniyor…") + f" ({round}/{TRIES})", True)

    def _broke(self, cam, n, round):
        steady = self.live.get_visible() and time.monotonic() - self.since >= STEADY
        self._stop()
        go = (0, 1) if steady else following(n, round, len(cam.streams))
        if not go:
            self._stills(cam)
        elif go[0]:
            self._connect(cam, *go)
        else:
            self._waiting(go[1])
            self._after(PAUSE * 1000, lambda: self._connect(cam, *go))

    def _frame(self, texture):
        self.picture.set_paintable(texture)
        if not self.live.get_visible():
            self.since = time.monotonic()
            self._say("")
            self._badge(tr("LIVE", "CANLI"), True)

    def _badge(self, words, live):
        self.live.set_label(words)
        (self.live.add_css_class if live else self.live.remove_css_class)("on")
        self.live.set_visible(True)

    def _stills(self, cam, problem=None):
        self._stop()
        t, none = self.token, problem or tr("The camera is not working. Try again later.", "Kamera çalışmıyor. Sonra tekrar deneyin.")

        def done(l, err):
            if t != self.token:
                return
            if not l:
                self.live.set_visible(False)
                self.picture.set_paintable(None)
                self._say(none)
                if not self.spot.scenic:
                    self.plugin.check()  # only this one, or all of them?
                return
            self._say("")
            self._badge(tr("PICTURES", "FOTOĞRAF"), False)
            n = [0]

            def next_():
                self.picture.set_paintable(l[n[0] % len(l)])
                n[0] += 1
            next_()
            self._after(900, next_, True)
            self._after(60_000, lambda: self._stills(cam, problem))  # the service takes new ones every minute
        bg(lambda: stills(cam), done)


CSS = """
.camera { background: var(--popover-bg-color); border-radius: 12px; box-shadow: 0 3px 14px rgba(0,0,0,.45); }
.camera .screen { background: #101214; color: #f0f0f0; }
.camera .live { background: rgba(0,0,0,.6); color: white; font-size: .72em; font-weight: 800; padding: 1px 7px; border-radius: 5px; }
.camera .live.on { background: #d3302f; }
"""


def _icon():
    """A video camera around (0, 0)."""
    b = Gsk.PathBuilder.new()
    r = Gsk.RoundedRect()
    r.init_from_rect(rect(-6.5, -4, 8.5, 8), 1.8)
    b.add_rounded_rect(r)
    b.move_to(3, -0.8)
    b.line_to(6.5, -3.4)
    b.line_to(6.5, 3.4)
    b.line_to(3, 0.8)
    b.close()
    return b.to_path()


class Plugin:
    TITLE = tr("İBB cameras", "İBB kameraları")
    SUBTITLE = tr("İstanbul's public traffic cameras and live views on the map", "İstanbul'un herkese açık trafik kameraları ve canlı manzaraları haritada")
    css = False

    def __init__(self, win):
        self.win, self.view, self.card, self.over_spot, self.timer = win, win.view, None, None, 0
        self.spots, self.icon, self.loading, self.tried = spots([]), _icon(), False, 0
        self.up, self.checking, self.gone = False, False, False  # up: the traffic cameras send pictures; not shown before that is known
        if not Plugin.css:
            Plugin.css = True
            p = Gtk.CssProvider()
            p.load_from_string(CSS)
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.toggle = detail(tr("Cameras", "Kameralar"), Plugin.SUBTITLE, win.settings["cameras"], self._toggled)
        win.details.append(self.toggle)
        self.moved = self.view.connect("moved", self._moved)
        self.again = GLib.timeout_add_seconds(RETRY, self._retry)
        self.mode_changed()

    def stop(self):
        self.gone = True
        GLib.source_remove(self.again)
        self.close()
        self.view.disconnect(self.moved)
        self.win.details.remove(self.toggle)

    def _toggled(self, on):
        self.win.settings["cameras"] = on
        self.close()
        self._fetch()
        self.view.queue_draw()

    def mode_changed(self):
        self.close()
        self._fetch()

    @property
    def shown(self):
        return self.toggle.get_active() and not self.win.trekking and self.view.zoom >= MIN_Z

    def _fetch(self):
        """The list, once the map shows İstanbul; after a failure again in a minute at the earliest."""
        w, s, e, n = self.view.bbox()
        if self.loading or not self.shown or w > AREA[2] or e < AREA[0] or s > AREA[3] or n < AREA[1] or time.monotonic() < self.tried:
            return
        self.loading = True

        def done(l, err):
            self.loading, self.tried = False, time.monotonic() + (3600 if l else 60)
            if l:
                self.spots = spots(l)
                self.check()
                self.view.queue_draw()
        off = self.win.settings["offline"]
        bg(lambda: load(off), done)

    @property
    def seen(self):
        """The spots that are on the map now."""
        return self.spots if self.up else [s for s in self.spots if s.scenic]

    def _retry(self):
        if self.shown and not self.up:
            self.check()
        return GLib.SOURCE_CONTINUE

    def check(self):
        """Looks whether the traffic cameras send pictures, and shows or hides them."""
        cams = [c for s in self.spots if not s.scenic for c in s.cams]
        if self.checking or not cams or self.win.settings["offline"]:
            return
        self.checking = True

        def done(up, err):
            self.checking = False
            if self.gone:
                return
            self.up = bool(up)
            self.toggle.set_tooltip_text(Plugin.SUBTITLE if up else tr("Cameras. İBB is not sending the traffic cameras right now; they come back by themselves.",
                                                                                 "Kameralar. İBB şu anda trafik kameralarını yayınlamıyor; yayın dönünce kendiliğinden gelirler."))
            self.view.queue_draw()
        bg(lambda: sending(cams), done)

    def _moved(self, *_):
        self._fetch()
        if self.card:
            if self.shown:
                self.card.place()
            else:
                self.close()

    # ---- the card
    def close(self):
        self._cancel()
        self.over_spot = None
        if self.card:
            c, self.card = self.card, None
            c.leave()
            self.win.over.remove_overlay(c)
            self.view.queue_draw()

    def escape(self):
        """Esc closes the open card."""
        had = self.card is not None
        self.close()
        return had

    def _cancel(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def _open(self, spot, pinned):
        if self.card and self.card.spot is spot:
            if pinned:
                self.card.pin(True)
            return
        self.close()
        self.over_spot = spot
        self.card = Card(self, spot, pinned)
        self.win.over.add_overlay(self.card)
        self.view.queue_draw()

    # ---- the map
    def _near(self, x, y):
        if not self.shown or x is None:
            return None
        reach = 13 if self.view.zoom >= ICON_Z else 7
        best, bd = None, reach ** 2
        for s in self.seen:
            sx, sy = self.view.to_screen(s.x, s.y)
            if (d := (sx - x) ** 2 + (sy - y) ** 2) <= bd:
                best, bd = s, d
        return best

    def tap(self, x, y):
        if self.win.city.picking:
            return False
        s = self._near(x, y)
        if s:
            self._cancel()
            self._open(s, True)
            return True
        if self.card:  # a click beside the open card only closes it
            self.close()
            return True
        return False

    def hover(self, x, y):
        s = self._near(x, y)
        if s is self.over_spot or self.card and self.card.pinned:
            return
        self.view.set_cursor_from_name("pointer" if s else None)
        self.close()
        self.over_spot = s
        if s:  # not for every icon the pointer only crosses
            def open_():
                self.timer = 0
                self._open(s, False)
                return False
            self.timer = GLib.timeout_add(250, open_)

    def draw(self, s, w, h):
        if not self.shown:
            return
        big, dark = self.view.zoom >= ICON_Z, self.view.tiles.dark
        r, ring = (11, 0x101214 if dark else 0xFFFFFF) if big else (3.5, 0xFFFFFF)
        for c in reversed(self.seen):  # the views last, on top
            x, y = self.view.to_screen(c.x, c.y)
            if not (-r < x < w + r and -r < y < h + r):
                continue
            k = r + 3 if self.card and self.card.spot is c else r
            self.view._disc(s, x, y, k + 1.5, ring)
            self.view._disc(s, x, y, k, SCENE if c.scenic else TRAFFIC)
            if big:
                s.save()
                s.translate(Graphene.Point().init(x, y))
                s.append_fill(self.icon, Gsk.FillRule.WINDING, rgba(0xFFFFFF))
                s.restore()
