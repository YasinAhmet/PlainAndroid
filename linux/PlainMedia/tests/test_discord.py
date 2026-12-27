"""The Discord status against a stand-in for the Discord app: a local socket that speaks its protocol."""
import json
import os
import socket
import struct
import tempfile
import time
import unittest
from unittest import mock

import test_core  # noqa: F401  first: it points the data folder to a temporary one

from gi.repository import GLib, GObject  # noqa: E402

from plainmedia import discord  # noqa: E402
from plainmedia.model import Track  # noqa: E402

ID = "123456789012345678"
SONG = Track("a" * 11, "Şımarık", "Tarkan", "Karma", 200, "https://lh3.googleusercontent.com/x=w60-h60")


class Player(GObject.Object):
    __gsignals__ = {n: (GObject.SignalFlags.RUN_FIRST, None, ()) for n in ("track", "state", "seeked")}

    def __init__(self):
        super().__init__()
        self.track, self.playing, self.loading, self.speed, self.at = None, False, False, 1.0, 0.0

    def position(self):
        return self.at

    def length(self):
        return float(self.track.dur)

    def put(self, sig="state", **kw):
        for k, v in kw.items():
            setattr(self, k, v)
        self.emit(sig)


class Texts(unittest.TestCase):
    def test_activity(self):
        a = discord.activity(SONG, 50, 200, 1, 1000)
        self.assertEqual((a["type"], a["details"], a["state"], a["timestamps"]), (2, "Şımarık", "Tarkan", {"start": 950, "end": 1150}))
        self.assertEqual(a["assets"], {"large_image": "https://lh3.googleusercontent.com/x=w512-h512-p-l90-rj", "large_text": "Karma"})
        self.assertEqual(discord.activity(SONG, 50, 200, 2, 1000)["timestamps"], {"start": 975, "end": 1075})

    def test_what_discord_would_refuse(self):
        a = discord.activity(Track("/m/x.mp3", "X", "y" * 200, thumb="/home/me/cover.jpg"), 0, 0, 1, 1000)
        self.assertEqual((len(a["details"]), len(a["state"])), (2, 128))
        self.assertNotIn("assets", a)
        self.assertNotIn("end", a["timestamps"])
        self.assertNotIn("/home/me", json.dumps(a))

    def test_same(self):
        a, b, c = (discord.activity(SONG, p, 200, 1, 1000) for p in (50, 51, 90))
        self.assertTrue(discord.same(a, b))
        self.assertFalse(discord.same(a, c))
        self.assertFalse(discord.same(a, None))
        self.assertTrue(discord.same(None, None))


class Connection(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for p in (mock.patch.dict(os.environ, XDG_RUNTIME_DIR=self.dir.name), mock.patch.multiple(discord, SETTLE=0.02, GAP=0.05, RETRY=0.1)):
            p.start()
            self.addCleanup(p.stop)
        self.p, self.s = Player(), {"discord": True, "discord_id": ID}
        self.d = discord.Discord(self.p, self.s)
        self.addCleanup(self.d.close)
        self.con = self.server = None

    def run_for(self, sec):
        end, ctx = time.monotonic() + sec, GLib.MainContext.default()
        while time.monotonic() < end:
            ctx.iteration(False) or time.sleep(0.002)

    def until(self, f):
        for _ in range(300):
            self.run_for(0.01)
            v = f()
            if v:
                return v
        self.fail("nothing happened")

    def listen(self):
        self.server = socket.socket(socket.AF_UNIX)
        self.addCleanup(self.server.close)
        self.server.bind(os.path.join(self.dir.name, "discord-ipc-0"))
        self.server.listen()
        self.server.setblocking(False)

    def accept(self):
        def f():
            try:
                return self.server.accept()[0]
            except BlockingIOError:
                return None
        self.con = self.until(f)
        self.addCleanup(self.con.close)
        self.con.setblocking(False)
        self.assertEqual(self.get(), (0, {"v": 1, "client_id": ID}))

    def get(self, wait=True):
        def f():
            try:
                return self.con.recv(65536)
            except BlockingIOError:
                return None
        if not wait:
            self.run_for(0.2)
        d = self.until(f) if wait else f()
        if not d:
            return None
        op, n = struct.unpack_from("<II", d)
        self.assertEqual(len(d), 8 + n)  # one message at a time
        return op, json.loads(d[8:])

    def put(self, op, m, cut=None):
        d = json.dumps(m).encode()
        d = struct.pack("<II", op, len(d)) + d
        self.con.sendall(d[:cut])
        if cut:
            self.run_for(0.03)
            self.con.sendall(d[cut:])

    def ready(self, **kw):
        self.put(1, {"cmd": "DISPATCH", "evt": "READY", "data": {"v": 1}}, **kw)

    def shown(self):
        op, m = self.get()
        self.assertEqual((op, m["cmd"], m["args"]["pid"]), (1, "SET_ACTIVITY", os.getpid()))
        return m["args"]["activity"]

    def test_plays_pauses_and_closes(self):
        self.listen()
        self.p.put("track", track=SONG, playing=True, loading=True)
        self.run_for(0.1)
        self.assertIsNone(self.d.sock)  # nothing is said before the sound starts
        self.p.put(loading=False)
        self.accept()
        self.ready(cut=5)
        self.assertEqual(self.shown()["details"], "Şımarık")
        self.assertEqual(self.d.status(), "Connected")
        self.p.put()
        self.assertIsNone(self.get(wait=False))  # nothing new: not sent again
        self.p.put("seeked", at=100.0)
        self.assertAlmostEqual(self.shown()["timestamps"]["start"], time.time() - 100, delta=2)
        self.put(3, {"x": 1})
        self.assertEqual(self.get(), (4, {"x": 1}))
        self.p.put(playing=False)
        self.assertIsNone(self.shown())
        self.s["discord"] = False
        self.d.changed()
        self.assertEqual(self.con.recv(10), b"")
        self.p.put(playing=True)
        self.run_for(0.1)
        self.assertIsNone(self.d.sock)

    def test_only_the_last_of_many(self):
        self.listen()
        self.p.put(track=SONG, playing=True)
        self.accept()
        self.ready()
        self.shown()
        for i in range(9):
            self.p.put("track", track=Track(f"{i}" * 11, f"song {i}"))
        self.assertEqual(self.shown()["details"], "song 8")
        self.assertIsNone(self.get(wait=False))

    def test_discord_started_later_and_restarted(self):
        self.p.put(track=SONG, playing=True)
        self.until(lambda: self.d.missing)
        self.listen()
        for _ in range(2):
            self.accept()
            self.ready()
            self.assertEqual(self.shown()["details"], "Şımarık")
            self.con.close()

    def test_unknown_id(self):
        self.listen()
        self.p.put(track=SONG, playing=True)
        self.accept()
        self.put(2, {"code": 4000, "message": "Invalid Client ID"})
        self.until(lambda: self.d.refused)
        self.p.put()
        self.run_for(0.2)
        self.assertIsNone(self.d.sock)
        self.d.changed()
        self.accept()

    def test_off_by_default(self):
        from plainmedia.store import DEFAULTS
        self.assertFalse(DEFAULTS["discord"])


if __name__ == "__main__":
    unittest.main()
