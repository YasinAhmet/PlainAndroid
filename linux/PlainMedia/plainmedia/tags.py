"""Tags and covers through GStreamer: writing a finished download, reading the user's own files."""
import base64
import hashlib
import os
import re
import struct
import time

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

from .store import CACHE

Gst.init(None)
COVERS = CACHE / "covers"


def loudness(path, seconds=90):
    """How loud a file is, ten times a second (dB); [] when it can't be read."""
    from gi.repository import Gst
    Gst.init(None)
    pipe = Gst.parse_launch(f"filesrc location={_quote(path)} ! decodebin ! audioconvert ! audio/x-raw,channels=1 ! level interval=100000000 ! fakesink sync=false")
    bus, out, end = pipe.get_bus(), [], time.monotonic() + 30
    pipe.set_state(Gst.State.PLAYING)
    try:
        while len(out) < seconds * 10 and time.monotonic() < end:
            m = bus.timed_pop_filtered(Gst.SECOND, Gst.MessageType.ELEMENT | Gst.MessageType.EOS | Gst.MessageType.ERROR)
            if not m:
                continue
            if m.type != Gst.MessageType.ELEMENT:
                break
            s = m.get_structure()
            if s.get_name() == "level":
                out.append(max(-60.0, s.get_value("rms")[0]))
    finally:
        pipe.set_state(Gst.State.NULL)
    return out


def alike(a, b):
    """How much two files sound like one recording, 0..1, by their loudness over time; a start up to 3 s apart is allowed for."""
    x, y = loudness(a), loudness(b)
    best = 0.0
    for shift in range(-30, 31):
        p, q = (x[shift:], y) if shift >= 0 else (x, y[-shift:])
        n = min(len(p), len(q))
        if n < 150:
            continue
        p, q = p[:n], q[:n]
        mp, mq = sum(p) / n, sum(q) / n
        vp, vq = sum((i - mp) ** 2 for i in p), sum((i - mq) ** 2 for i in q)
        if vp > n and vq > n:  # a steady tone or silence says nothing
            best = max(best, sum((i - mp) * (j - mq) for i, j in zip(p, q)) / (vp * vq) ** 0.5)
    return best


def _quote(p):
    return '"' + str(p).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _run(pipe, seconds):
    """Play [pipe] to its end; raises RuntimeError on failure."""
    bus = pipe.get_bus()
    try:
        pipe.set_state(Gst.State.PLAYING)
        m = bus.timed_pop_filtered(seconds * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
        if m is None:
            raise RuntimeError("timeout")
        if m.type == Gst.MessageType.ERROR:
            raise RuntimeError(m.parse_error()[0].message)
    finally:
        pipe.set_state(Gst.State.NULL)


def _taglist(track, cover):
    tags = Gst.TagList.new_empty()
    for tag, v in ((Gst.TAG_TITLE, track.title), (Gst.TAG_ARTIST, track.artist), (Gst.TAG_ALBUM, track.album),
                   (Gst.TAG_ALBUM_ARTIST, track.artist.split(", ")[0] if track.album else ""), (Gst.TAG_GENRE, track.genre),
                   (Gst.TAG_COMMENT, "" if track.local else f"https://music.youtube.com/watch?v={track.key}")):
        if v:
            tags.add_value(Gst.TagMergeMode.REPLACE, tag, v)
    if cover:
        mime = "image/png" if cover.startswith(b"\x89PNG") else "image/jpeg"
        sample = Gst.Sample.new(Gst.Buffer.new_wrapped(cover), Gst.Caps.from_string(mime), None, None)
        tags.add_value(Gst.TagMergeMode.REPLACE, Gst.TAG_IMAGE, sample)
    tags.set_scope(Gst.TagScope.GLOBAL)
    return tags


def _mux(desc, tags, seconds):
    pipe = Gst.parse_launch(desc)

    def before_audio(pad, info):
        # mp4mux drops tags set on it before it starts, so ours travel in the stream, ahead of the first buffer
        pad.push_event(Gst.Event.new_tag(tags))
        return Gst.PadProbeReturn.REMOVE
    pipe.get_by_name("a").get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, before_audio)
    _run(pipe, seconds)


def save_m4a(src, dest, track, cover=None):
    """Copy AAC (YouTube's fragmented file, or a finished .m4a) into a clean .m4a, not re-encoded, with title, artist, album, link and cover."""
    _mux(f"filesrc location={_quote(src)} ! qtdemux ! queue ! aacparse name=a ! mp4mux name=m ! filesink location={_quote(dest)}", _taglist(track, cover), 60)


def save_mp4(video, audio, dest, track, codec="avc"):
    """Join the picture and the sound YouTube keeps in separate files; nothing is re-encoded."""
    parse = "av1parse" if codec == "av1" else "h264parse"
    _mux(f"mp4mux name=m ! filesink location={_quote(dest)} filesrc location={_quote(video)} ! qtdemux ! queue ! {parse} ! m. "
         f"filesrc location={_quote(audio)} ! qtdemux ! queue ! aacparse name=a ! m.", _taglist(track, None), 900)


def _opus_tags(track, cover):
    """The OpusTags packet (RFC 7845) with Vorbis comments; the cover is a FLAC picture block, as every player expects it."""
    def field(b):
        return struct.pack("<I", len(b)) + b
    cs = [f"{k}={v}".encode() for k, v in (("TITLE", track.title), ("ARTIST", track.artist), ("ALBUM", track.album), ("GENRE", track.genre),
                                          ("COMMENT", "" if track.local else f"https://music.youtube.com/watch?v={track.key}")) if v]
    if cover:
        mime = b"image/png" if cover.startswith(b"\x89PNG") else b"image/jpeg"
        pic = struct.pack(">II", 3, len(mime)) + mime + struct.pack(">IIIIII", 0, 0, 0, 0, 0, len(cover)) + cover
        cs.append(b"METADATA_BLOCK_PICTURE=" + base64.b64encode(pic))
    return b"OpusTags" + field(b"Plain Media") + struct.pack("<I", len(cs)) + b"".join(map(field, cs))


def save_opus(src, dest, track, cover=None):
    """YouTube's Opus (WebM) as a tagged .ogg, not re-encoded."""
    demux = f"filesrc location={_quote(src)} ! matroskademux ! opusparse name=p"
    pipe = Gst.parse_launch(demux + " ! fakesink")  # first only to learn the stream's own header
    try:
        pipe.set_state(Gst.State.PAUSED)
        if pipe.get_state(20 * Gst.SECOND)[0] == Gst.StateChangeReturn.FAILURE:
            raise RuntimeError("opus")
        m = re.search(r"streamheader=\(buffer\)<\s*([0-9a-f]+)", pipe.get_by_name("p").get_static_pad("src").get_current_caps().to_string())
    finally:
        pipe.set_state(Gst.State.NULL)
    head = m[1] if m else (b"OpusHead" + struct.pack("<BBHIhB", 1, 2, 312, 48000, 0, 0)).hex()
    caps = f"audio/x-opus, streamheader=(buffer)< {head}, {_opus_tags(track, cover).hex()} >"
    pipe = Gst.parse_launch(demux + f" ! capssetter name=c ! oggmux ! filesink location={_quote(dest)}")
    pipe.get_by_name("c").set_property("caps", Gst.Caps.from_string(caps))
    _run(pipe, 60)


def _cover_file(sample):
    buf = sample.get_buffer()
    data = buf.extract_dup(0, min(buf.get_size(), 8 << 20))
    p = COVERS / hashlib.sha1(data).hexdigest()
    if not p.exists():
        COVERS.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)
    return str(p)


def read(path):
    """{title, artist, album, genre, no, disc, dur, thumb} of an audio file; missing ones are left out. None = not playable audio."""
    pipe = Gst.parse_launch(f"filesrc location={_quote(path)} ! parsebin name=p")
    sinks, out = [], {}

    def pad_added(_, pad):
        s = Gst.ElementFactory.make("fakesink", None)
        s.set_property("sync", False)
        pipe.add(s)
        pad.link(s.get_static_pad("sink"))
        s.sync_state_with_parent()
        sinks.append(s)
    pipe.get_by_name("p").connect("pad-added", pad_added)
    bus = pipe.get_bus()
    try:
        pipe.set_state(Gst.State.PAUSED)
        ok = False
        while True:
            m = bus.timed_pop_filtered(3 * Gst.SECOND, Gst.MessageType.TAG | Gst.MessageType.ASYNC_DONE | Gst.MessageType.ERROR | Gst.MessageType.EOS)
            if m is None or m.type in (Gst.MessageType.ERROR, Gst.MessageType.EOS):
                break
            if m.type == Gst.MessageType.ASYNC_DONE:
                ok = True
                break
            t = m.parse_tag()
            for name, tag in (("title", Gst.TAG_TITLE), ("artist", Gst.TAG_ARTIST), ("album", Gst.TAG_ALBUM), ("genre", Gst.TAG_GENRE)):
                has, v = t.get_string(tag)
                if has and v.strip():
                    out[name] = v.strip()
            for name, tag in (("no", Gst.TAG_TRACK_NUMBER), ("disc", Gst.TAG_ALBUM_VOLUME_NUMBER)):
                has, v = t.get_uint(tag)
                if has and v:
                    out[name] = v
            has, sample = t.get_sample(Gst.TAG_IMAGE)
            if has and "thumb" not in out:
                out["thumb"] = _cover_file(sample)
        if not ok or not sinks:
            return None
        has, ns = pipe.query_duration(Gst.Format.TIME)
        if has and ns > 0:
            out["dur"] = round(ns / Gst.SECOND)
        return out
    finally:
        pipe.set_state(Gst.State.NULL)
