"""Discord status: "Listening to <song>" on the user's profile, told to the Discord app on this computer through its local socket.

Discord wants to know which app is speaking: an application id, made once at https://discord.com/developers/applications.
Off until it is turned on in the settings. Paused, stopped or closed, nothing is shown.
"""
import json
import os
import socket
import struct
import sys
import tempfile
import time
import uuid

from gi.repository import GLib

from .lang import tr
from .remix import sized

HANDSHAKE, FRAME, CLOSE, PING, PONG = range(5)
LISTENING, SHOW_DETAILS = 2, 2  # activity type; the short status line names the song instead of the app
BAD_ID = 4000                   # the close code for an unknown application id
SETTLE, GAP = 1, 4              # seconds: skipping through songs sends only the last; Discord takes 5 updates in 20 s
RETRY = 30                      # seconds between looks for a Discord that isn't running
SEEKED = 2                      # seconds: smaller differences of the start time are rounding, not a jump


def sockets():
    """Where Discord listens: installed normally, as a Flatpak or as a Snap."""
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return [os.path.join(base, d, f"discord-ipc-{n}") for d in ("", "app/com.discordapp.Discord", "app/dev.vencord.Vesktop", "snap.discord") for n in range(10)]


def _line(s):
    """Discord refuses the whole status over a text shorter than 2 or longer than 128 characters."""
    s = s.strip()
    return s[:127] + "…" if len(s) > 128 else s.ljust(2, "\u2800") if s else ""


def activity(t, pos, length, speed, now):
    a = {"type": LISTENING, "status_display_type": SHOW_DETAILS, "details": _line(t.title) or "?"}
    if _line(t.artist):
        a["state"] = _line(t.artist)
    start = now - pos / speed
    a["timestamps"] = {"start": int(start)}
    if length > 0:
        a["timestamps"]["end"] = int(start + length / speed)
    img = {}
    if t.thumb.startswith("https://"):  # a cover on this disk stays here
        url = sized(t.thumb, 512)
        if len(url) <= 256:
            img["large_image"] = url
            if _line(t.album):
                img["large_text"] = _line(t.album)
    if img:
        a["assets"] = img
    return a


def same(a, b):
    """The same status, but for the rounding of its times."""
    if not a or not b:
        return a == b
    x, y = a["timestamps"], b["timestamps"]
    return {**a, "timestamps": 0} == {**b, "timestamps": 0} and x.keys() == y.keys() and all(abs(x[k] - y[k]) <= SEEKED for k in x)


class Discord:
    def __init__(self, player, settings):
        self.p, self.settings = player, settings
        self.sock, self.watch, self.buf, self.ready = None, 0, b"", False
        self.timer = 0
        self.sent, self.shown = 0.0, None  # when the last update went out, and what it said
        self.refused = ""                  # an application id Discord doesn't know: not tried again
        self.missing = False               # the last look found no Discord
        self.on_status = None              # set by the settings while they are open
        for sig in ("track", "state", "seeked"):
            player.connect(sig, lambda *_: self._soon())

    # ---- settings ----

    def changed(self):
        """The switch or the application id was changed."""
        self.close()
        self.refused, self.missing = "", False
        self._soon()
        self._say()

    def status(self):
        s = self.settings
        if not s["discord"]:
            return ""
        if not s["discord_id"]:
            return tr("Enter an application ID below", "Aşağıya bir uygulama kimliği gir")
        if self.refused:
            return tr("Discord doesn't know this application ID", "Discord bu uygulama kimliğini tanımıyor")
        if self.ready:
            return tr("Connected", "Bağlı")
        if self.missing:
            return tr("Discord isn't running on this computer", "Discord bu bilgisayarda açık değil")
        return tr("Connects when a song plays", "Şarkı çalınca bağlanır")

    def _say(self):
        if self.on_status:
            self.on_status(self.status())

    # ---- what to show ----

    def _soon(self, wait=SETTLE):
        if self.settings["discord"] and self.settings["discord_id"] and not self.refused and not self.timer:
            wait = max(wait, self.sent + GAP - time.monotonic())
            self.timer = GLib.timeout_add(int(wait * 1000), self._update)

    def _update(self):
        self.timer = 0
        p = self.p
        if p.playing and p.loading:
            return GLib.SOURCE_REMOVE  # the player says when the sound starts
        want = activity(p.track, p.position(), p.length(), p.speed, time.time()) if p.playing and p.track else None
        if self.ready:
            if not same(want, self.shown):
                self.shown, self.sent = want, time.monotonic()
                self._send(FRAME, {"cmd": "SET_ACTIVITY", "args": {"pid": os.getpid(), "activity": want}, "nonce": uuid.uuid4().hex})
        elif want and not self.sock and not self._connect():
            self._soon(RETRY)
        return GLib.SOURCE_REMOVE

    # ---- the socket ----

    def _connect(self):
        for path in sockets():
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.setblocking(False)
            try:
                s.connect(path)
            except OSError:
                s.close()
                continue
            self.sock, self.buf, self.missing = s, b"", False
            self.watch = GLib.io_add_watch(s.fileno(), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR, self._read)
            self._send(HANDSHAKE, {"v": 1, "client_id": self.settings["discord_id"]})
            return bool(self.sock)
        self.missing = True
        self._say()
        return False

    def _send(self, op, msg):
        body = json.dumps(msg).encode()
        try:
            self.sock.sendall(struct.pack("<II", op, len(body)) + body)
        except OSError:
            self._lost()

    def _read(self, *_):
        try:
            got = self.sock.recv(65536)
        except BlockingIOError:
            return GLib.SOURCE_CONTINUE
        except OSError:
            got = b""
        self.buf += got
        while self.sock and len(self.buf) >= 8:
            op, n = struct.unpack_from("<II", self.buf)
            if len(self.buf) < 8 + n:
                break
            body, self.buf = self.buf[8:8 + n], self.buf[8 + n:]
            try:
                self._got(op, json.loads(body or b"{}"))
            except ValueError:
                self._lost()
        if self.sock and not got:
            self._lost()
        return GLib.SOURCE_CONTINUE if self.sock else GLib.SOURCE_REMOVE

    def _got(self, op, m):
        if op == PING:
            self._send(PONG, m)
        elif op == CLOSE:
            if m.get("code") == BAD_ID:
                self.refused = self.settings["discord_id"]
            self._lost()
        elif op == FRAME and m.get("evt") == "READY":
            self.ready = True
            self._say()
            self._soon(0)
        elif op == FRAME and m.get("evt") == "ERROR":
            print("Discord:", (m.get("data") or {}).get("message"), file=sys.stderr)

    def _lost(self):
        """Discord was closed, or doesn't want us: look again later."""
        self.close()
        self._soon(RETRY)
        self._say()

    def close(self):
        """Discord takes the status away by itself when the connection ends."""
        for id_ in (self.timer, self.watch):
            if id_:
                GLib.source_remove(id_)
        if self.sock:
            self.sock.close()
        self.sock, self.timer, self.watch, self.ready, self.shown, self.buf = None, 0, 0, False, None, b""
