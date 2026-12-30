"""Sees the frames of every X11 game, also ones that were already running: no root, nothing loaded into the game.

A game shows a frame by sending the X server a "Present" request (Vulkan, OpenGL and Proton all do under Xwayland). The server's
RECORD extension passes a copy of those requests on, and only of those: no keys, no contents of windows. This speaks the X
protocol itself, so nothing has to be installed for it. No GTK in here."""
import collections
import os
import re
import socket
import struct
import threading
import time

from . import proc
from .ring import Frames

PIXMAP, SYNCED = 1, 5  # the Present requests that show a frame
WITH_TIME = 2  # RECORD puts the server's time before each request


def pad(b):
    return b + bytes(-len(b) % 4)


def cookie(number):
    """(name, data) of the login for display [number]."""
    path, found = os.environ.get("XAUTHORITY") or os.path.expanduser("~/.Xauthority"), []
    try:
        with open(path, "rb") as f:
            d = f.read()
    except OSError:
        return b"", b""
    i = 0
    while i + 4 <= len(d):
        i, parts = i + 2, []
        for _ in range(4):  # address, display number, name, data
            n = int.from_bytes(d[i:i + 2], "big")
            parts.append(d[i + 2:i + 2 + n])
            i += 2 + n
        if parts[2] == b"MIT-MAGIC-COOKIE-1":
            found.append(parts)
    # A display reached through a link has another number in the file: then take what there is.
    best = [p for p in found if p[1] in (b"", number.encode())] or found
    return (best[0][2], best[0][3]) if best else (b"", b"")


class Conn:
    def __init__(self, display):
        m = re.fullmatch(r"(?:unix)?:(\d+)(?:\.\d+)?", display or "")
        if not m:
            raise OSError(f"no local X display ({display or 'DISPLAY is not set'})")
        self.sock, self.seq, self.ids = socket.socket(socket.AF_UNIX), 0, 0
        self.sock.settimeout(2)
        try:
            self.sock.connect(f"/tmp/.X11-unix/X{m[1]}")
            name, data = cookie(m[1])
            self.sock.sendall(struct.pack("<BxHHHHxx", 0x6C, 11, 0, len(name), len(data)) + pad(name) + pad(data))
            ok, _, _, _, n = struct.unpack("<BBHHH", self.read(8))
            d = self.read(n * 4)
            if ok != 1:
                raise OSError("the X server refused the connection")
        except BaseException:
            self.sock.close()
            raise
        self.base = struct.unpack_from("<I", d, 4)[0]
        vendor, formats = struct.unpack_from("<H", d, 16)[0], d[21]
        self.root = struct.unpack_from("<I", d, 32 + vendor + -vendor % 4 + 8 * formats)[0]

    def read(self, n):
        b = bytearray()
        while len(b) < n:
            got = self.sock.recv(n - len(b))
            if not got:
                raise OSError("the X server closed the connection")
            b += got
        return bytes(b)

    def new_id(self):
        self.ids += 1
        return self.base + self.ids

    def send(self, op, detail, body=b""):
        self.sock.sendall(struct.pack("<BBH", op, detail, 1 + len(body) // 4) + body)
        self.seq = self.seq + 1 & 0xFFFF

    def packet(self):
        """The next reply, or None for an error. Events are skipped."""
        while True:
            h = self.read(32)
            kind = h[0] & 127
            if kind == 0:
                return None
            more = self.read(4 * struct.unpack_from("<I", h, 4)[0]) if kind in (1, 35) else b""
            if kind == 1:
                return h + more

    def ask(self, op, detail, body=b""):
        self.send(op, detail, body)
        while True:
            r = self.packet()
            if r is None or struct.unpack_from("<H", r, 2)[0] == self.seq:
                return r

    def extension(self, name):
        r = self.ask(98, 0, struct.pack("<Hxx", len(name)) + pad(name))
        if not r or not r[8]:
            raise OSError(f"the X server has no {name.decode()} extension")
        return r[9]

    def atom(self, name):
        r = self.ask(16, 0, struct.pack("<Hxx", len(name)) + pad(name))
        return struct.unpack_from("<I", r, 8)[0] if r else 0

    def text(self, window, atom):
        r = self.ask(20, 0, struct.pack("<IIIII", window, atom, 0, 0, 64))
        if not r or r[1] != 8:
            return ""
        return r[32:32 + struct.unpack_from("<I", r, 16)[0]].decode(errors="replace").split("\0")[0].strip()

    def parent(self, window):
        r = self.ask(15, 0, struct.pack("<I", window))
        return struct.unpack_from("<I", r, 12)[0] if r else 0

    def close(self):
        self.sock.close()


class Source(Frames):
    """One program that shows frames."""

    def __init__(self, pid, title):
        super().__init__()
        self.pid, self.window = pid, 0
        self.name, self.rank = proc.describe(pid, title)
        self.label = self.name

    def frame(self, window, t):
        # A program with more windows is counted by one of them, or its frames would add up. A new window takes over from an old one.
        if self.times and window != self.window and t - self.last < 0.5:
            return
        self.window = window
        self.add(t)

    def poll(self):
        pass


def stamp(now, server_ms):
    """The time of a frame in seconds, from the server's clock: it counts whole milliseconds, but the copies arrive up to a screen
    refresh late. It is the monotonic clock too, only cut to 32 bits, which start over every 49 days; [now] gives the rest."""
    ms = int(now * 1000)
    return (ms - ((ms - server_ms + 0x80000000 & 0xFFFFFFFF) - 0x80000000)) / 1000


def frames(data, header, server_ms, present):
    """[(window, server time)] of the frames in one RECORD reply."""
    i, out = 0, []
    while i + 8 <= len(data):
        if header & WITH_TIME:
            server_ms = struct.unpack_from("<I", data, i)[0]
            i += 4
        op, minor, size = struct.unpack_from("<BBH", data, i)
        if op == present and minor in (PIXMAP, SYNCED):
            out.append((struct.unpack_from("<I", data, i + 4)[0], server_ms))
        if not size:
            break
        i += size * 4
    return out


class Watcher:
    """Collects the frames in a thread of its own; [problem] says why it can't."""

    def __init__(self, display=None):
        self.display = display or os.environ.get("DISPLAY")
        self.queue, self.pids, self.problem = collections.deque(), {}, None
        self.x = self.data = None
        self.stopped = False
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while not self.stopped:
            x = data = None
            try:
                x = Conn(self.display)
                self.data = data = Conn(self.display)
                present, record = x.extension(b"Present"), x.extension(b"RECORD")
                self.res, self.net_name = x.extension(b"X-Resource"), x.atom(b"_NET_WM_NAME")
                x.ask(record, 0, struct.pack("<HH", 1, 13))
                context = x.new_id()
                wanted = struct.pack("<4xBBHH", present, present, PIXMAP, SYNCED).ljust(24, b"\0")
                x.send(record, 1, struct.pack("<IBxxxIII", context, WITH_TIME, 1, 1, 3) + wanted)  # 3: all programs, also later ones
                x.atom(b"_NET_WM_NAME")  # wait until the server has done that
                data.send(record, 5, struct.pack("<I", context))
                data.sock.settimeout(None)
                self.x, self.problem = x, None
                while not self.stopped:
                    r = data.packet()
                    if r is None:
                        raise OSError("the X server doesn't allow RECORD")
                    now = time.monotonic()
                    client, ms = struct.unpack_from("<II", r, 12)
                    if r[1] == 1 and not r[9]:  # requests, of a program with our byte order
                        for window, at in frames(r[32:], r[8], ms, present):
                            self.queue.append((client, window, stamp(now, at)))
                    elif r[1] == 3:  # the program is gone; its number can be given to another
                        self.queue.append((client, 0, 0))
            except (OSError, struct.error, IndexError) as e:
                self.problem = str(e)
            self.x = None
            for c in (x, data):
                if c:
                    c.close()
            if not self.stopped:
                time.sleep(3)

    def drop(self):
        """End the connection; run() then makes a new one."""
        try:
            self.data.sock.shutdown(socket.SHUT_RDWR)
        except (AttributeError, OSError):
            pass

    def stop(self):
        self.stopped = True
        self.drop()

    def pid(self, client):
        r = self.x.ask(self.res, 4, struct.pack("<III", 1, client, 2))
        return struct.unpack_from("<I", r, 44)[0] if r and len(r) >= 48 else 0

    def title(self, window):
        """The title of the window or of one around it: games often draw into an inner one."""
        x = self.x
        while window and window != x.root:
            s = x.text(window, self.net_name) or x.text(window, 39)
            if s:
                return s
            window = x.parent(window)
        return ""

    def poll(self, known):
        """Give the new frames to their sources in [known] (key -> source); new programs are added."""
        while self.queue:
            client, window, t = self.queue.popleft()
            if not window:
                self.pids.pop(client, None)
                continue
            if client not in self.pids:
                try:
                    pid = self.pid(client)
                    if pid and ("x11", pid) not in known:
                        known["x11", pid] = Source(pid, self.title(window))
                    self.pids[client] = pid
                except (AttributeError, OSError, struct.error):  # no connection just now
                    self.drop()
                    continue
            s = known.get(("x11", self.pids[client]))
            if s:
                s.frame(window, t)
