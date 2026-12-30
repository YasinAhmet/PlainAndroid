"""The player: a PlayQueue on top of GStreamer's playbin3 (audio only, gapless, speed with kept pitch)."""
import os
import time

import gi
gi.require_version("Gst", "1.0")
from gi.repository import GLib, GObject, Gst  # noqa: E402

from .lang import tr  # noqa: E402
from .model import Track  # noqa: E402
from .playqueue import PlayQueue  # noqa: E402
from .store import DATA, read, write  # noqa: E402

FLAG_AUDIO, FLAG_SOFT_VOLUME = 0x2, 0x10


class Player(GObject.Object):
    __gsignals__ = {
        "track": (GObject.SignalFlags.RUN_FIRST, None, ()),       # another song, or none
        "state": (GObject.SignalFlags.RUN_FIRST, None, ()),       # playing / paused / loading
        "queue": (GObject.SignalFlags.RUN_FIRST, None, ()),       # contents, order, shuffle or repeat
        "seeked": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "failed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, streams, downloads, history, settings):
        super().__init__()
        Gst.init(None)
        self.streams, self.downloads, self.history, self.settings = streams, downloads, history, settings
        self.q = PlayQueue()
        self.track = None
        self.playing = self.loading = False
        self.loaded = False           # the pipeline holds [track]
        self.start_at = 0             # position (s) to seek to once the pipeline is ready
        self.remote = False           # playing from the local stream server, not from a file
        self.seek_wait = 0            # timer: a seek waiting for the song to be complete
        self.gapless = None           # queue position already handed to playbin
        self.failures = 0
        self.listened, self.since, self.counted = 0.0, None, False
        self.stop_after = False       # sleep timer: end of song
        self.sleep_id, self.sleep_until = 0, 0
        self.fade = 1.0               # < 1 in the last seconds of the sleep timer
        self.resume = None            # feeds.Resume, set by the app: where long ones were left
        faad = Gst.ElementFactory.find("faad")
        if faad:  # the same AAC without loading all of FFmpeg
            faad.set_rank(Gst.Rank.PRIMARY + 10)
        self.bin = Gst.ElementFactory.make("playbin3", None)
        self.bin.set_property("flags", FLAG_AUDIO | FLAG_SOFT_VOLUME)
        self.bin.set_property("audio-filter", Gst.ElementFactory.make("scaletempo", None))
        sink = os.environ.get("PLAINMEDIA_SINK")  # tests: "fakesink sync=true" plays without a sound
        if sink:
            self.bin.set_property("audio-sink", Gst.parse_bin_from_description(sink, True))
        self.sink = None if sink else Gst.ElementFactory.make("pulsesink", None)  # by name: it can move to another device while it plays
        if self.sink:
            self.bin.set_property("audio-sink", self.sink)
        self.mute = False             # no device to play on
        self.bin.connect("about-to-finish", self._about_to_finish)
        self.bin.connect("source-setup", self._source_setup)
        bus = self.bin.get_bus()
        bus.add_signal_watch()
        for sig, f in (("eos", self._eos), ("error", self._error), ("stream-start", self._stream_start),
                       ("async-done", self._async_done), ("buffering", self._buffering)):
            bus.connect("message::" + sig, f)
        self.set_volume(settings["volume"])
        self.speed = settings["speed"]

    # ---- queue ----

    def play_list(self, tracks, start=0, shuffle=None):
        """Replace the queue and play. [shuffle]: None keeps the current mode; start -1 = random first song."""
        tracks = list(tracks)
        if not tracks:
            return
        on = self.q.shuffle if shuffle is None else shuffle
        if start < 0:
            start = self.q.rnd.randrange(len(tracks))
        self.q.set(tracks, start, on)
        self._load(True)
        self.emit("queue")

    def play_next(self, tracks):
        self._enqueue(self.q.play_next, tracks)

    def add_to_queue(self, tracks):
        self._enqueue(self.q.add_to_end, tracks)

    def _enqueue(self, how, tracks):
        empty = self.q.current() is None
        how(tracks)
        if empty and self.q.current():
            self._load(True)
        self._queue_changed()

    def _queue_changed(self):
        """What follows may be another song now: a next one already handed to playbin is taken back."""
        if self.gapless is not None:
            self.gapless = None
            self._load(self.playing, self.position())
        self.emit("queue")

    def remove_at(self, p):
        cur = p == self.q.pos
        self.q.remove_at(p)
        if cur:
            if self.q.current():
                self._load(self.playing)
            else:
                self.stop()
        self._queue_changed()

    def move(self, a, b):
        self.q.move(a, b)
        self._queue_changed()

    def clear_upcoming(self):
        self.q.clear_after_current()
        self._queue_changed()

    def set_shuffle(self, on):
        self.q.set_shuffle(on)
        self._queue_changed()

    def set_repeat(self, mode):
        self.q.repeat = mode
        self._queue_changed()

    def jump(self, p):
        self.q.jump(p)
        self._load(True)
        self.emit("queue")

    # ---- transport ----

    def _uri(self, t):
        if t.local:
            return GLib.filename_to_uri(t.key, None)
        saved = self.downloads.file(t.key)
        return GLib.filename_to_uri(saved, None) if saved else self.streams.uri(t.key)

    def _load(self, play, at=0):
        """Put the queue's current song in the pipeline. Paused: only remembered, nothing is fetched until play."""
        self._listen_stop()
        play = play and self._can_play()
        t = self.q.current()
        changed = t is not self.track
        if changed:
            self._remember()
            if self.resume and t and not at:
                at = self.resume.get(t.key, True)
        self.bin.set_state(Gst.State.NULL)
        self.track, self.loaded, self.gapless, self.start_at = t, False, None, at
        if self.seek_wait:
            GLib.source_remove(self.seek_wait)
            self.seek_wait = 0
        if changed:
            self.listened, self.counted = 0.0, False
        self.playing = bool(t and play)
        self.loading = self.playing
        if self.playing:
            self.streams.cancel_except(self._wanted())
            uri = self._uri(t)
            self.remote = uri.startswith("http:")
            self.bin.set_property("uri", uri)
            self.loaded = True
            # with a start position or another speed the first seek comes before any sound
            self.bin.set_state(Gst.State.PAUSED if at or self.speed != 1 else Gst.State.PLAYING)
        self.emit("track")
        self.emit("state")
        return True

    def _remember(self):
        """Keep the place in a long one (10 minutes and more)."""
        t = self.track
        if self.resume and t and self.length() >= self.resume.LONG:
            self.resume.put(t.key, self.position(), self.length())

    def _wanted(self):
        """Fetches worth keeping when the song changes: this one, the next one and running downloads."""
        n = self.q.peek_next(False)
        keep = {self.track.key} | ({self.q.at(n).key} if n is not None else set())
        return keep | set(self.busy_downloads())

    busy_downloads = staticmethod(lambda: ())  # set by the app

    def play(self):
        if not self.track or self.playing:
            return
        if not self.loaded:
            self._load(True, self.start_at)
            return
        if not self._can_play():
            return
        self.playing = True
        self.bin.set_state(Gst.State.PLAYING)
        self._listen_start()
        self.emit("state")

    def pause(self):
        if not self.playing:
            return
        self._listen_stop()
        self.playing = self.loading = False
        self.bin.set_state(Gst.State.PAUSED)
        self._remember()
        self.save()
        self.emit("state")

    def toggle(self):
        self.pause() if self.playing else self.play()

    def next(self, auto=False):
        n = self.q.peek_next(auto)
        if n is None:
            if auto:  # the end of the list: back to its start, paused
                self.q.jump(0)
                self._load(False)
                self.emit("queue")
            return
        self.jump(n)

    def prev(self):
        if self.position() > 3:
            self.seek(0)
        elif self.q.peek_prev() is not None:
            self.jump(self.q.peek_prev())

    def stop(self):
        self._listen_stop()
        self.bin.set_state(Gst.State.NULL)
        self.track, self.loaded, self.playing, self.loading, self.gapless = None, False, False, False, None
        self.emit("track")
        self.emit("state")

    def position(self):
        """Seconds."""
        if self.loaded and not self.start_at and not self.seek_wait:
            ok, ns = self.bin.query_position(Gst.Format.TIME)
            if ok:
                return ns / Gst.SECOND
        return float(self.start_at)

    def length(self):
        if self.loaded:
            ok, ns = self.bin.query_duration(Gst.Format.TIME)
            if ok and ns > 0:
                return ns / Gst.SECOND
        return float(self.track.dur) if self.track else 0.0

    def seek(self, sec):
        sec = max(0.0, min(sec, max(self.length() - 1, 0)) if self.length() else sec)
        if not self.loaded or self.start_at:
            self.start_at = sec
        else:
            self._seek(sec)
        self.emit("seeked")

    def _seek(self, sec):
        if self.remote:
            self._seek_file(sec)
            return
        self.bin.seek(self.speed, Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
                      Gst.SeekType.SET, int(sec * Gst.SECOND), Gst.SeekType.NONE, 0)

    def _seek_file(self, sec):
        """YouTube's fragmented MP4 only seeks in a real file: go on from the cached one, there within a second or two."""
        self.start_at = sec
        if self.streams.cached(self.track.key):
            self._load(self.playing, sec)
        elif not self.seek_wait:
            self.loading = self.playing
            self.bin.set_state(Gst.State.PAUSED)
            self.seek_wait = GLib.timeout_add(100, self._seek_ready)
            self.emit("state")

    def _seek_ready(self):
        if not self.streams.cached(self.track.key) and not self.streams.error(self.track.key):
            return GLib.SOURCE_CONTINUE
        self.seek_wait = 0
        self._load(self.playing, self.start_at)
        return GLib.SOURCE_REMOVE

    def set_speed(self, v):
        self.speed = self.settings["speed"] = v
        if self.loaded and not self.start_at:
            self._seek(self.position())
        self.emit("seeked")

    def set_output(self, name):
        """[name]: a sink, None = nowhere: pause until the user plays again, "" = as it is."""
        self.mute = name is None
        if name and self.sink and self.sink.get_property("device") != name:
            self.sink.set_property("device", name)
        if self.mute and self.playing:
            self.pause()
            self._can_play()

    def _can_play(self):
        if self.mute:
            self.emit("failed", tr("No headphones or monitor to play on (Settings → Sound output)", "Çalacak kulaklık ya da monitör yok (Ayarlar → Ses çıkışı)"))
        return not self.mute

    def set_volume(self, v):
        """[v] 0..1 as heard; the cube makes the slider feel even."""
        self.volume = max(0.0, min(v, 1.0))
        self.bin.set_property("volume", self.volume ** 3 * self.fade)

    # ---- sleep timer ----

    def sleep(self, minutes=None, end_of_song=False):
        """Pause after [minutes], or at the end of this song; neither = off."""
        if self.sleep_id:
            GLib.source_remove(self.sleep_id)
        self.sleep_id, self.stop_after, self.sleep_until = 0, end_of_song, 0
        self._fade(1.0)
        if minutes:
            self.sleep_until = time.time() + minutes * 60
            self.sleep_id = GLib.timeout_add_seconds(max(minutes * 60 - self.FADE, 0), self._sleep_soon)

    FADE = 30  # seconds: the timer's end is quiet, not sudden

    def _sleep_soon(self):
        self.sleep_id = GLib.timeout_add(500, self._sleep_step)
        return GLib.SOURCE_REMOVE

    def _sleep_step(self):
        left = self.sleep_until - time.time()
        if left > 0 and self.playing:
            self._fade(left / self.FADE)
            return GLib.SOURCE_CONTINUE
        self.sleep_id = self.sleep_until = 0
        self.pause()
        self._fade(1.0)
        return GLib.SOURCE_REMOVE

    def _fade(self, v):
        self.fade = max(0.0, min(v, 1.0))
        self.set_volume(self.volume)

    # ---- listening history: a play counts after 30 s or half the song ----

    def _listen_start(self):
        if self.since is None and self.playing and not self.loading:
            self.since = time.monotonic()

    def _listen_stop(self):
        if self.since is not None:
            self.listened += time.monotonic() - self.since
            self.since = None
        if self.track and not self.counted and self.listened >= min(30, (self.track.dur or 60) / 2):
            self.counted = True
            self.history.played(self.track)

    # ---- pipeline messages ----

    def _source_setup(self, _, src):
        if src.find_property("timeout"):
            src.set_property("timeout", 90)  # the local server may wait for a slow network
        if src.find_property("proxy"):
            src.set_property("proxy", "")    # 127.0.0.1 must never go through a system proxy

    def _about_to_finish(self, _):
        """Streaming thread, a few seconds before the end: hand over the next song so there is no gap."""
        n = self.q.peek_next(True)
        if n is None or self.stop_after or self.speed != 1:
            return
        self.gapless = n
        uri = self._uri(self.q.at(n))
        self.next_remote = uri.startswith("http:")
        self.bin.set_property("uri", uri)

    def _stream_start(self, *_):
        if self.gapless is None:
            return
        self._listen_stop()
        n, self.gapless = self.gapless, None
        self.remote = self.next_remote
        self.q.jump(n)
        self.track, self.listened, self.counted = self.q.current(), 0.0, False
        self._listen_start()
        self.emit("track")
        self.emit("queue")
        self._prefetch()

    def _async_done(self, *_):
        if self.seek_wait:
            return
        if self.start_at or (self.loading and self.speed != 1):
            at, self.start_at = self.start_at, 0
            self.loading = False
            self._seek(at)
            if self.remote:
                return
            if self.playing:
                self.bin.set_state(Gst.State.PLAYING)
        if self.loaded:
            self.loading = False
            self.failures = 0
            self._listen_start()
            self.emit("state")
            self._prefetch()

    def _buffering(self, _, m):
        """Hold playback while playbin refills, as GStreamer asks of network sources."""
        pct = m.parse_buffering()
        if not self.playing or self.start_at or self.seek_wait:
            return
        busy = pct < 100
        if busy != self.loading:
            self.loading = busy
            self.bin.set_state(Gst.State.PAUSED if busy else Gst.State.PLAYING)
            self._listen_stop() if busy else self._listen_start()
            self.emit("state")

    def _prefetch(self):
        """The next song starts at once when it is already here."""
        n = self.q.peek_next(True)
        t = self.q.at(n) if n is not None else None
        if self.playing and t and not t.local and not self.downloads.file(t.key) and not self.streams.cached(t.key):
            self.streams.fetch(t.key)

    def _eos(self, *_):
        self._listen_stop()
        if self.resume and self.track:
            self.resume.clear(self.track.key)
        if self.stop_after:
            self.stop_after = False
            n = self.q.peek_next(False)
            self.q.jump(n if n is not None else 0)
            self._load(False)
            self.emit("queue")
        else:
            self.next(auto=True)

    def _error(self, _, m):
        t = self.track
        if self.gapless is not None:  # it is the following song that failed
            self.q.jump(self.gapless)
            t = self.q.current()
            self.track = t
        text = t and not t.local and self.streams.error(t.key) or m.parse_error()[0].message
        self.failures += 1
        self._listen_stop()
        self.bin.set_state(Gst.State.NULL)
        self.loaded = False
        self.emit("failed", f"{t.title}: {text}" if t else text)
        if self.playing and self.failures < 4 and len(self.q) > 1 and self.q.peek_next(False) is not None:
            self.jump(self.q.peek_next(False))  # skip it; a few in a row mean the network is gone
        else:
            self.failures = 0
            self._load(False)

    # ---- session ----

    def save(self):
        write(DATA / "session.json", {**self.q.save(), "at": round(self.position(), 1)})

    def restore(self):
        """The last queue, song and position, paused. Nothing is fetched until play."""
        d = read(DATA / "session.json", {})
        try:
            self.q.restore(d, Track.from_dict)
            if self.q.current():
                self._load(False, float(d.get("at") or 0))
        except (TypeError, ValueError, KeyError):
            self.q = PlayQueue()
        self.emit("queue")

    def shutdown(self):
        self._listen_stop()
        self._remember()
        self.save()
        self.bin.set_state(Gst.State.NULL)
