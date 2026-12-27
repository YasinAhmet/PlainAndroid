"""Asks YouTube for audio and video streams: a port of youtube/Clients.kt, Net.kt (InnerTube) and Yt.kt.

THIS IS THE FILE TO UPDATE WHEN PLAYBACK BREAKS, together with Clients.kt. YouTube retires client versions; compare with
INNERTUBE_CLIENTS in yt-dlp's yt_dlp/extractor/youtube/_base.py. Only clients that need neither the JS player nor a
PO token work here: their stream URLs are plain. No account is used here; account.py plays members-only videos when the
user signed in, and botcheck.py keeps the anonymous answer to YouTube's "not a bot" page.
"""
from dataclasses import dataclass, field
import html
import json
import re
import threading
import time
import urllib.error
import urllib.request

from .lang import tr

HOST = "https://www.youtube.com"
PLAYER_URL = HOST + "/youtubei/v1/player?prettyPrint=false"

CLIENTS = [
    {"key": "visionos", "name": "VISIONOS", "id": 101, "version": "1.02",
     "ua": "Mozilla/5.0 (Macintosh; Intel Mac OS X 15_7_3) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15",
     "device": {"deviceMake": "Apple", "deviceModel": "RealityDevice17,1", "osName": "visionOS", "osVersion": "26.5.23O471"}},
    {"key": "ios_producer", "name": "IOS_PRODUCER", "id": 92, "version": "0.147.945",
     "ua": "com.google.ios.youtubeproducer/0.147.945 (iPhone16,2; U; CPU iOS 18_3_2 like Mac OS X;)",
     "device": {"deviceMake": "Apple", "deviceModel": "iPhone16,2", "osName": "iPhone", "osVersion": "18.3.2.22D82"}},
    {"key": "android_vr", "name": "ANDROID_VR", "id": 28, "version": "1.65.10",
     "ua": "com.google.android.apps.youtube.vr.oculus/1.65.10 (Linux; U; Android 12L; eureka-user Build/SQ3A.220605.009.A1) gzip",
     "device": {"deviceMake": "Oculus", "deviceModel": "Quest 3", "osName": "Android", "osVersion": "12L", "androidSdkVersion": 32}},
]


class YtError(Exception):
    """[try_other]: another client may still work. [geo]: blocked in this country. [members]: members-only. [bot]: the "not a bot" page."""

    def __init__(self, message, try_other=False, geo=False, members=False, bot=False):
        super().__init__(message)
        self.try_other, self.geo, self.members, self.bot = try_other, geo, members, bot


@dataclass
class Info:
    """A video and the streams one client offers for it. [formats]: YouTube's own dicts, each with a "url"."""
    vid: str
    title: str
    author: str
    channel_id: str
    dur: int
    formats: list = field(repr=False, default_factory=list)
    client: str = ""
    ua: str = ""


@dataclass
class Audio:
    """One stream to fetch (audio, or the picture of a video)."""
    url: str
    size: int
    ua: str
    client: str
    title: str
    author: str
    dur: int
    channel_id: str = ""


def get(url, ua, limit=16 << 20, tries=3):
    """GET -> bytes. HTTP errors other than 5xx are raised at once."""
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ua}), timeout=20) as r:
                return r.read(limit)
        except OSError as e:
            if i + 1 == tries or isinstance(e, urllib.error.HTTPError) and e.code < 500:
                raise
        time.sleep(0.4 * (i + 1))


def post(url, body, headers, tries=3):
    """POST JSON -> dict. 400 answers carry a readable body, so they are parsed too."""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 400:
                try:
                    return json.loads(e.read())
                except ValueError:
                    pass
            last = e
        except (OSError, ValueError) as e:
            last = e
        if i + 1 < tries:
            time.sleep(0.4 * (i + 1))
    raise YtError(tr(f"Network error: {last}", f"Ağ hatası: {last}"), True)


_ID = r"[A-Za-z0-9_-]{11}"
_LINK = re.compile(r"(?:https?://)?(?:(?:www|m|music|gaming)\.)?(?:youtube\.com|youtube-nocookie\.com)/"
                   rf"(?:watch\?(?:[^#\s]*?&)?v=|shorts/|embed/|live/|v/|e/)({_ID})(?![A-Za-z0-9_-])", re.I)
_SHORT = re.compile(rf"(?:https?://)?(?:www\.)?youtu\.be/({_ID})(?![A-Za-z0-9_-])", re.I)
_LIST = re.compile(r"youtube\.com/(?:playlist|watch)\?(?:[^#\s]*?&)?list=([A-Za-z0-9_-]+)", re.I)


def video_id(text):
    m = _LINK.search(text or "") or _SHORT.search(text or "")
    return m[1] if m else None


def playlist_id(text):
    """The list of a playlist link. A watch link with a list is still the single video (as on Android)."""
    m = _LIST.search(text or "")
    return m[1] if m and not video_id(text) else None


def is_geo(reason):
    r = reason.lower()
    return any(x in r for x in ("country domain", "legal complaint", "not available in your country",
                                "not made this video available in your country"))


def classify(status, reason):
    r = reason.lower()
    if "not a bot" in r:
        return YtError(tr("YouTube asked to confirm you're not a bot", "YouTube bot olmadığını doğrulamanı istedi"), True, bot=True)
    if is_geo(r):
        return YtError(tr("Blocked in your country", "Ülkende engelli"), False, geo=True)
    if "members-only" in r or "members only" in r or "join this channel" in r or "available to this channel's members" in r:
        return YtError(tr("Members-only video", "Üyelere özel video"), members=True)
    if status.startswith("AGE_") or "age" in r.split() or "age-restricted" in r or "confirm your age" in r:
        return YtError(tr("Age-restricted: needs sign-in", "Yaş kısıtlamalı: oturum açma gerekir"))
    if "private" in r:
        return YtError(tr("Private video", "Özel video"))
    return YtError(reason or tr(f"YouTube said: {status}", f"YouTube yanıtı: {status}"), True)


def _original(f):
    """Dubbed videos list every auto-dub too; the uploader's own track is the one to play."""
    name = (f.get("audioTrack") or {}).get("displayName", "")
    return "original" in name.lower() or "acont%3Doriginal" in f["url"] or "acont=original" in f["url"]


def _kind(f):
    mt = f.get("mimeType", "")
    return "m4a" if mt.startswith("audio/mp4") and "mp4a" in mt else "opus" if mt.startswith("audio/webm") and "opus" in mt else ""


def _rate(f):
    return f.get("averageBitrate") or f.get("bitrate") or 0


def pick_audio(formats, fmt="m4a", low=False, lang=None):
    """The best (or with [low] the smallest) stream of one container. m4a = AAC, the container saved files use too, so a cached song
    is a finished download. [lang]: a dub's language code; None = the uploader's own track."""
    fs = [f for f in formats if f.get("url") and _kind(f) == fmt and not f.get("isDrc") and "drc" not in f.get("xtags", "")]
    if any("audioTrack" in f for f in fs):
        fs = [f for f in fs if lang and _lang(f) == lang] or [f for f in fs if _original(f)] or [f for f in fs if f.get("audioTrack", {}).get("audioIsDefault")] or fs
    return (min if low else max)(fs, key=_rate, default=None)


def _lang(f):
    return (f.get("audioTrack") or {}).get("id", "").split(".")[0]


def languages(formats):
    """[(code, name, original)] of a dubbed video, the uploader's own first; [] when there is only one."""
    out = {}
    for f in formats:
        if _kind(f) == "m4a" and _lang(f):
            out.setdefault(_lang(f), (_lang(f), re.sub(r"\s*\(?original\)?$", "", f["audioTrack"].get("displayName", ""), flags=re.I) or _lang(f), _original(f)))
    return sorted(out.values(), key=lambda x: (not x[2], x[1])) if len(out) > 1 else []


def lines(f):
    """"1080p60" -> 1080: what YouTube calls the quality, also for upright videos."""
    m = re.match(r"\d+", f.get("qualityLabel") or "")
    return int(m[0]) if m else f.get("height") or 0


def _codec(f):
    mt = f.get("mimeType", "")
    return "avc" if '"avc1' in mt else "av1" if '"av01' in mt else ""


def pick_video(formats, p, codec="avc"):
    """The picture (no sound) at [p] lines."""
    fs = [f for f in formats if f.get("url") and f.get("mimeType", "").startswith("video/mp4") and "mp4a" not in f["mimeType"] and _codec(f) == codec and lines(f) == p]
    return max(fs, key=lambda f: (f.get("fps") or 0, _rate(f)), default=None)


def video_choices(formats, av1=True):
    """[(lines, codec, fps, bytes with sound)], best first: every H.264 size, and AV1 only above them (YouTube has no bigger H.264)."""
    snd = pick_audio(formats)
    out, best = [], 0
    for codec in ("avc", "av1") if av1 else ("avc",):
        for p in sorted({lines(f) for f in formats if _codec(f) == codec and "mp4a" not in f["mimeType"]}):
            f = pick_video(formats, p, codec) if p > best or codec == "avc" else None
            if f:
                out.append((p, codec, f.get("fps") or 30, int(f.get("contentLength") or 0) + int((snd or {}).get("contentLength") or 0)))
        best = max((x[0] for x in out), default=0)
    return sorted(out, reverse=True)


def closest(choices, want):
    """The wanted size, else the next smaller, else the smallest there is."""
    return max((c for c in choices if c[0] <= want), default=min(choices, default=None))


def manifest(v, a, dur):
    """A DASH manifest (MPD) that joins a picture and a sound stream: any player seeks in it at once, without downloading the whole file."""
    def part(f, extra):
        kind, codecs = f["mimeType"].split("; codecs=")
        span = {k: f"{f[k]['start']}-{f[k]['end']}" for k in ("indexRange", "initRange")}
        return (f'<AdaptationSet contentType="{kind.split("/")[0]}" mimeType="{kind}" subsegmentAlignment="true"><Representation id="{f["itag"]}" codecs={codecs} '
                f'bandwidth="{f.get("bitrate") or 1}" {extra}><BaseURL>{html.escape(f["url"])}</BaseURL><SegmentBase indexRange="{span["indexRange"]}">'
                f'<Initialization range="{span["initRange"]}"/></SegmentBase></Representation></AdaptationSet>')
    sec = int(v.get("approxDurationMs") or dur * 1000) / 1000
    return ('<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" profiles="urn:mpeg:dash:profile:isoff-on-demand:2011" minBufferTime="PT2S" '
            f'mediaPresentationDuration="PT{sec}S"><Period>' + part(v, f'width="{v["width"]}" height="{v["height"]}" frameRate="{v.get("fps") or 30}"')
            + part(a, f'audioSamplingRate="{a.get("audioSampleRate") or 44100}"') + "</Period></MPD>")


def parse_info(o, client, expect):
    """-> Info, or raises YtError."""
    ps = o.get("playabilityStatus") or {}
    status, reason = ps.get("status", ""), ps.get("reason", "")
    if status != "OK":
        raise classify(status, reason)
    vd = o.get("videoDetails") or {}
    if vd.get("videoId") and vd["videoId"] != expect:
        raise YtError(tr("YouTube returned a different video", "YouTube farklı bir video döndürdü"), True)
    if vd.get("isLive") or vd.get("isUpcoming"):
        raise YtError(tr("Live streams aren't supported", "Canlı yayınlar desteklenmiyor"))
    fs = [f for f in (o.get("streamingData") or {}).get("adaptiveFormats") or [] if f.get("url")]
    if not pick_audio(fs):
        raise YtError(tr("No playable stream in YouTube's answer", "YouTube'un yanıtında çalınabilir akış yok"), True)
    return Info(expect, vd.get("title", ""), vd.get("author", ""), vd.get("channelId", ""), int(vd.get("lengthSeconds") or 0), fs, client["key"], client["ua"])


def choose(i, want=None):
    """The stream of [i] that [want] describes: {"p", "codec"} for a picture, {"fmt", "low", "lang"} for sound."""
    w = want or {}
    f = pick_video(i.formats, w["p"], w.get("codec", "avc")) if w.get("p") else \
        pick_audio(i.formats, w.get("fmt", "m4a"), w.get("low", False), w.get("lang"))
    if not f:
        raise YtError(tr("YouTube doesn't offer this quality", "YouTube bu kaliteyi sunmuyor"), True)
    return Audio(f["url"], int(f.get("contentLength") or -1), i.ua, i.client, i.title, i.author, i.dur, i.channel_id)


def parse_player(o, client, expect):
    return choose(parse_info(o, client, expect))


_visitor = None  # YouTube's pseudonymous visitor id; kept in memory only
_lock = threading.Lock()
hooks = {"members": None, "pass": None, "bot": None}  # set by account.py and botcheck.py: play(vid) / (visitor, cookies) / met or cleared


def _call(c, vid, visitor, gl):
    ok = hooks["pass"] and hooks["pass"]()
    client = {"clientName": c["name"], "clientVersion": c["version"], "userAgent": c["ua"], "hl": "en",
              "timeZone": "UTC", "utcOffsetMinutes": 0, **c["device"]}
    headers = {"User-Agent": c["ua"], "X-YouTube-Client-Name": str(c["id"]), "X-YouTube-Client-Version": c["version"], "Origin": HOST}
    if ok:
        visitor = ok[0] or visitor
        if ok[1]:
            headers["Cookie"] = ok[1]
    if visitor:
        client["visitorData"] = visitor
        headers["X-Goog-Visitor-Id"] = visitor
    if gl:
        client["gl"] = gl
    return post(PLAYER_URL, {
        "context": {"client": client}, "videoId": vid, "contentCheckOk": True, "racyCheckOk": True,
        "playbackContext": {"contentPlaybackContext": {"html5Preference": "HTML5_PREF_WANTS"}}}, headers)


def _in_region(vid, skip, gl):
    global _visitor
    first = None
    for c in CLIENTS:
        if c["key"] in skip:
            continue
        used = _visitor
        for _ in range(2):
            try:
                o = _call(c, vid, used, gl)
            except YtError as e:
                first = first or e
                break
            given = (o.get("responseContext") or {}).get("visitorData")
            try:
                a = parse_info(o, c, vid)
                with _lock:
                    _visitor = _visitor or given
                return a
            except YtError as e:
                if not e.try_other:
                    raise
                first = first or e
                if not given or given == used:
                    break
                # "not a bot" without visitor data: ask once more with the id YouTube just handed out
                used = given
                with _lock:
                    _visitor = given
    raise first or YtError(tr("No YouTube client worked", "Hiçbir YouTube istemcisi çalışmadı"))


def info(vid, skip=(), alt_region="US"):
    """What YouTube offers for a video, with client fallback and one retry in [alt_region] for country blocks."""
    try:
        try:
            r = _in_region(vid, skip, None)
        except YtError as e:
            if not e.geo or not alt_region:
                raise
            r = _in_region(vid, skip, alt_region)
        if hooks["bot"]:
            hooks["bot"](None)
        return r
    except YtError as e:
        if e.members and hooks["members"]:
            return hooks["members"](vid)
        if e.bot and hooks["bot"]:
            hooks["bot"](vid)
        raise


def audio(vid, skip=(), alt_region="US", want=None):
    """One stream of a video (see [choose]); another client is asked when the first doesn't offer it."""
    skip = set(skip)
    while True:
        i = info(vid, skip, alt_region)
        try:
            return choose(i, want)
        except YtError:
            skip.add(i.client)
            if len(skip) >= len(CLIENTS) or i.client not in {c["key"] for c in CLIENTS}:
                raise
