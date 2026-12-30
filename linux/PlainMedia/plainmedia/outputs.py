"""Where the sound goes. Automatic: a connected headphone or other external device, else the monitor, else nowhere (music pauses).

The devices come from `pactl` (PulseAudio or PipeWire); without it the system decides, as for any other app.
"""
from dataclasses import dataclass
import json
import os
import subprocess
import threading
import time

from gi.repository import GLib

EXTERNAL, MONITOR, BUILTIN, OTHER = "external", "monitor", "builtin", "other"
AUTO, SYSTEM = "auto", "system"      # settings["output"]; anything else is the name of a sink
ENV = {**os.environ, "LC_ALL": "C.UTF-8"}


@dataclass
class Out:
    name: str
    title: str
    kind: str
    rank: int = 0        # among external ones: Bluetooth, then headphones, then the rest
    prio: int = 0
    mic: bool = False    # a USB device that also records and doesn't say it is a headset: often a microphone with a headphone jack


def parse(sinks, sources=()):
    """What `pactl -f json list sinks / sources` says -> the outputs something is connected to."""
    mics = {s.get("properties", {}).get("device.name") for s in sources if s.get("properties", {}).get("device.class") != "monitor"} - {None}
    out = []
    for s in sinks:
        p = s.get("properties") or {}
        port = next((x for x in s.get("ports") or [] if x.get("name") == s.get("active_port")), {})
        type_, there = port.get("type", ""), port.get("availability", "")
        if there == "not available":
            continue
        bus, form = p.get("device.bus", ""), p.get("device.form_factor", "")
        head = type_ in ("Headphones", "Headset") or form in ("headphone", "headset")
        title = p.get("device.description") or s.get("description") or s["name"]
        rank, mic = 1 if head else 2, False
        if type_ in ("HDMI", "TV"):
            kind = MONITOR
            title = p.get("alsa.name") or p.get("node.nick") or title  # the monitor's own name, not the graphics card's
        elif bus == "bluetooth" or p.get("device.api") == "bluez5":
            kind, rank = EXTERNAL, 0
        elif bus == "usb":
            kind, mic = EXTERNAL, not head and p.get("device.name") in mics
        elif there == "available" and (head or type_ == "Line"):
            kind = EXTERNAL
        else:
            kind = BUILTIN if p.get("device.api") == "alsa" else OTHER
        try:
            prio = int(p.get("priority.session") or 0)
        except ValueError:
            prio = 0
        out.append(Out(s["name"], title, kind, rank, prio, mic))
    return sorted(out, key=lambda o: ((EXTERNAL, MONITOR, BUILTIN, OTHER).index(o.kind), o.rank, -o.prio))


def allowed(o, use):
    """May the automatic choice take it? [use]: {name: bool}, what the user switched."""
    return o.kind == MONITOR or o.kind == EXTERNAL and use.get(o.name, not o.mic)


def choose(outs, mode, use, default=""):
    """-> the sink's name, or None: nowhere. A chosen device that isn't connected counts as automatic."""
    if mode == SYSTEM:
        return default
    if any(o.name == mode for o in outs):
        return mode
    return next((o.name for o in outs if allowed(o, use)), None)  # [outs] is in order


def _pactl(*args):
    return subprocess.run(["pactl", *args], env=ENV, capture_output=True, text=True, timeout=3, check=True).stdout


def _scan():
    """-> (outputs, the system's default sink), or None when there is no sound server to ask."""
    try:
        outs = parse(json.loads(_pactl("-f", "json", "list", "sinks")), json.loads(_pactl("-f", "json", "list", "sources")))
        return outs, _pactl("get-default-sink").strip()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        return None


class Outputs:
    """[target]: a sink's name, None = nowhere, "" = leave it to the system. [listeners] hear of every change, on the main thread."""

    def __init__(self, settings):
        self.settings, self.listeners = settings, []
        self.outs, self.default, self.target = [], "", ""
        self.proc, self.closed, self.timer = None, False, 0
        if os.environ.get("PLAINMEDIA_SINK"):
            return
        self._got(_scan())  # at once: a song may start right away
        threading.Thread(target=self._watch, daemon=True, name="outputs").start()

    def title(self, name):
        return next((o.title for o in self.outs if o.name == name), "")

    def pick(self, mode):
        self.settings["output"] = mode
        if self.title(mode):
            self.settings["output_title"] = self.title(mode)  # to name it while it isn't connected
        self._tell()

    def use(self, name, on):
        self.settings["output_use"] = {**self.settings["output_use"], name: on}
        self._tell()

    def _got(self, r):
        if not self.closed:
            self.known = r is not None
            self.outs, self.default = r or ([], "")
            self._tell()
        return GLib.SOURCE_REMOVE

    def _tell(self):
        self.target = choose(self.outs, self.settings["output"], self.settings["output_use"], self.default) if self.known else ""
        for f in list(self.listeners):
            f()

    known = False

    def _watch(self):
        """Its own thread: `pactl subscribe` prints a line when a device comes, goes or changes."""
        while not self.closed:
            try:
                p = self.proc = subprocess.Popen(["pactl", "subscribe"], env=ENV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            except OSError:
                return
            if self.closed:
                p.terminate()
            GLib.idle_add(self._soon)
            for line in p.stdout:
                if any(x in line for x in (" on sink #", " on card #", " on server")):
                    GLib.idle_add(self._soon)
            p.wait()
            if not self.closed:
                time.sleep(3)  # the sound server restarts

    def _soon(self):
        """Changes come in bursts: one look for all of them."""
        if not self.timer and not self.closed:
            self.timer = GLib.timeout_add(150, self._look)
        return GLib.SOURCE_REMOVE

    def _look(self):
        self.timer = 0
        threading.Thread(target=lambda: GLib.idle_add(self._got, _scan()), daemon=True).start()
        return GLib.SOURCE_REMOVE

    def close(self):
        self.closed = True
        if self.proc:
            self.proc.terminate()
