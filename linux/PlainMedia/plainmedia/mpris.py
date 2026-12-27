"""MPRIS: media keys, headset buttons, and the player card of the desktop's notification area and lock screen."""
from gi.repository import Gio, GLib

from .playqueue import ALL, OFF, ONE
from .widgets import Images, bg

NAME = "org.mpris.MediaPlayer2.plainmedia"
PATH = "/org/mpris/MediaPlayer2"
ROOT, PLAYER = "org.mpris.MediaPlayer2", "org.mpris.MediaPlayer2.Player"
XML = f"""<node>
<interface name="{ROOT}"><method name="Raise"/><method name="Quit"/>
{"".join(f'<property name="{n}" type="{t}" access="read"/>' for n, t in (("CanQuit", "b"), ("CanRaise", "b"), ("HasTrackList", "b"),
    ("Identity", "s"), ("DesktopEntry", "s"), ("SupportedUriSchemes", "as"), ("SupportedMimeTypes", "as")))}
</interface>
<interface name="{PLAYER}">
<method name="Next"/><method name="Previous"/><method name="Pause"/><method name="PlayPause"/><method name="Stop"/><method name="Play"/>
<method name="Seek"><arg direction="in" type="x"/></method>
<method name="SetPosition"><arg direction="in" type="o"/><arg direction="in" type="x"/></method>
<method name="OpenUri"><arg direction="in" type="s"/></method>
<signal name="Seeked"><arg type="x"/></signal>
{"".join(f'<property name="{n}" type="{t}" access="{a}"/>' for n, t, a in (("PlaybackStatus", "s", "read"), ("LoopStatus", "s", "readwrite"),
    ("Rate", "d", "readwrite"), ("Shuffle", "b", "readwrite"), ("Metadata", "a{sv}", "read"), ("Volume", "d", "readwrite"),
    ("Position", "x", "read"), ("MinimumRate", "d", "read"), ("MaximumRate", "d", "read"), ("CanGoNext", "b", "read"),
    ("CanGoPrevious", "b", "read"), ("CanPlay", "b", "read"), ("CanPause", "b", "read"), ("CanSeek", "b", "read"), ("CanControl", "b", "read")))}
</interface></node>"""
LOOPS = {OFF: "None", ALL: "Playlist", ONE: "Track"}


class Mpris:
    def __init__(self, player, app_id, raise_, quit_, set_volume):
        self.p, self.app_id, self.raise_, self.quit_, self.set_volume = player, app_id, raise_, quit_, set_volume
        self.con = None
        self.art = "", ""  # an address and the file it was fetched to
        self.owner = Gio.bus_own_name(Gio.BusType.SESSION, NAME, Gio.BusNameOwnerFlags.NONE, self._acquired, None, None)
        player.connect("track", lambda *_: self.changed("Metadata", "PlaybackStatus", "CanGoNext", "CanGoPrevious", "CanPlay", "CanPause", "CanSeek"))
        player.connect("track", lambda *_: self._fetch_art())
        player.connect("state", lambda *_: self.changed("PlaybackStatus"))
        player.connect("queue", lambda *_: self.changed("LoopStatus", "Shuffle", "CanGoNext", "CanGoPrevious"))
        player.connect("seeked", self._seeked)

    def _fetch_art(self):
        """The cover as a file: the desktop doesn't download it again, and the background widget only reads files."""
        url = self.p.track.thumb if self.p.track else ""
        if not url.startswith("https://") or url == self.art[0]:
            return

        def done(path, _error):
            if path and self.p.track and self.p.track.thumb == url:  # no cover: the address stays
                self.art = url, str(path)
                self.changed("Metadata")

        bg(lambda: Images.file(url, 288), done)

    def _acquired(self, con, _name):
        self.con = con
        self._fetch_art()  # of the song from the last session
        for i in Gio.DBusNodeInfo.new_for_xml(XML).interfaces:
            con.register_object(PATH, i, self._call, self._get, self._set)

    def _call(self, _c, _sender, _path, _iface, method, args, inv):
        p = self.p
        a = args.unpack()
        if method == "Seek":
            p.seek(p.position() + a[0] / 1e6)
        elif method == "SetPosition":
            if a[0] == self._id():
                p.seek(a[1] / 1e6)
        else:
            f = {"Raise": self.raise_, "Quit": self.quit_, "Next": p.next, "Previous": p.prev, "Pause": p.pause,
                 "PlayPause": p.toggle, "Stop": p.pause, "Play": p.play}.get(method)
            if f:
                f()
        inv.return_value(None)

    def _id(self):
        t = self.p.track
        return "/app/plain/media/" + ("".join(f"_{b:02x}" for b in t.key.encode()) if t else "none")

    def _value(self, name):
        p, t = self.p, self.p.track
        if name == "Metadata":
            m = {"mpris:trackid": GLib.Variant("o", self._id())}
            if t:
                m["xesam:title"] = GLib.Variant("s", t.title)
                m["mpris:length"] = GLib.Variant("x", int(t.dur * 1e6))
                if t.artist:
                    m["xesam:artist"] = GLib.Variant("as", t.artist.split(", "))
                if t.album:
                    m["xesam:album"] = GLib.Variant("s", t.album)
                if t.thumb:
                    art = self.art[1] if t.thumb == self.art[0] else t.thumb
                    m["mpris:artUrl"] = GLib.Variant("s", art if art.startswith("https://") else GLib.filename_to_uri(art, None))
            return GLib.Variant("a{sv}", m)
        on = t is not None
        kind, v = {
            "CanQuit": ("b", True), "CanRaise": ("b", True), "HasTrackList": ("b", False), "Identity": ("s", "Plain Media"),
            "DesktopEntry": ("s", self.app_id), "SupportedUriSchemes": ("as", []), "SupportedMimeTypes": ("as", []),
            "PlaybackStatus": ("s", "Playing" if p.playing else "Paused" if on else "Stopped"),
            "LoopStatus": ("s", LOOPS[p.q.repeat]), "Rate": ("d", p.speed), "Shuffle": ("b", p.q.shuffle), "Volume": ("d", p.volume),
            "Position": ("x", int(p.position() * 1e6)), "MinimumRate": ("d", 0.5), "MaximumRate": ("d", 2.0),
            "CanGoNext": ("b", p.q.peek_next(False) is not None), "CanGoPrevious": ("b", on), "CanPlay": ("b", on), "CanPause": ("b", on),
            "CanSeek": ("b", on), "CanControl": ("b", True)}[name]
        return GLib.Variant(kind, v)

    def _get(self, _c, _sender, _path, _iface, name):
        return self._value(name)

    def _set(self, _c, _sender, _path, _iface, name, value):
        v = value.unpack()
        if name == "Shuffle":
            self.p.set_shuffle(v)
        elif name == "LoopStatus":
            self.p.set_repeat(next((k for k, x in LOOPS.items() if x == v), OFF))
        elif name == "Volume":
            self.set_volume(v)
        elif name == "Rate" and v > 0:
            self.p.set_speed(max(0.5, min(v, 2.0)))
        return True

    def changed(self, *names):
        if self.con:
            self.con.emit_signal(None, PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                 GLib.Variant("(sa{sv}as)", (PLAYER, {n: self._value(n) for n in names}, [])))

    def _seeked(self, *_):
        if self.con:
            self.con.emit_signal(None, PATH, PLAYER, "Seeked", GLib.Variant("(x)", (int(self.p.position() * 1e6),)))
