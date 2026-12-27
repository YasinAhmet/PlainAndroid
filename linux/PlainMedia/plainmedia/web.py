"""YouTube itself (the WEB client, no account): search, channel and playlist pages, links, channel RSS.

A port of youtube/Browse.kt, Feed.kt (Rss), Filters.kt (SearchParams) and the WEB part of Clients.kt.
UPDATE VERSION WHEN SEARCH OR CHANNEL PAGES BREAK: 'web' -> clientVersion in yt-dlp's _base.py.
"""
import base64
from collections import OrderedDict
from dataclasses import asdict, dataclass, fields, replace
from datetime import datetime
import re
import urllib.parse
import xml.etree.ElementTree as ET

from . import yt
from .lang import tr
from .model import Track, fold, parse_duration

VERSION = "2.20260708.00.00"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36"
API = yt.HOST + "/youtubei/v1/"
# starting values; the real ones are read from the channel page itself
TABS = {"videos": "EgZ2aWRlb3PyBgQKAjoA", "shorts": "EgZzaG9ydHPyBgUKA5oBAA%3D%3D", "playlists": "EglwbGF5bGlzdHPyBgoKCEIGCgIQaCIA"}
_UC = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
_VID = re.compile(r"^[A-Za-z0-9_-]{11}$")


@dataclass
class Item:
    """A row of YouTube. [kind]: "video" / "short" / "playlist" / "channel". [published]: epoch seconds (feed only)."""
    kind: str
    id: str
    title: str
    channel: str = ""
    channel_id: str = ""
    dur: int = 0
    views: str = ""
    age: str = ""
    count: str = ""
    handle: str = ""
    thumb: str = ""
    published: int = 0
    live: bool = False
    members: bool = False

    @property
    def is_video(self):
        return self.kind in ("video", "short")

    @property
    def track(self):
        return Track(self.id, self.title, self.channel.removesuffix(" - Topic"), "", self.dur, self.picture, self.channel_id)

    @property
    def picture(self):
        t = self.thumb or (self.id if self.is_video else "")
        return f"https://i.ytimg.com/vi/{t}/mqdefault.jpg" if _VID.match(t) else t

    @property
    def link(self):
        return yt.HOST + {"playlist": "/playlist?list=", "channel": "/channel/"}.get(self.kind, "/watch?v=") + self.id

    def to_dict(self):
        return {k: v for k, v in asdict(self).items() if v}

    @staticmethod
    def from_dict(d):
        names = {f.name for f in fields(Item)}
        d = {k: v for k, v in d.items() if k in names} if isinstance(d, dict) else {}
        return Item(**{"title": d.get("id"), **d}) if d.get("id") and d.get("kind") else None

    @staticmethod
    def of(t):
        """A song of the player as a video row."""
        return Item("video", t.key, t.title, t.artist, t.artist_id if _UC.match(t.artist_id or "") else "", t.dur, thumb=t.thumb)


def call(endpoint, gl=None, **body):
    client = {"clientName": "WEB", "clientVersion": VERSION, "userAgent": UA, "hl": "en", "timeZone": "UTC", "utcOffsetMinutes": 0}
    if gl:
        client["gl"] = gl
    return yt.post(API + endpoint + "?prettyPrint=false", {"context": {"client": client}, **body}, {
        "User-Agent": UA, "Origin": yt.HOST, "X-YouTube-Client-Name": "1", "X-YouTube-Client-Version": VERSION})


# ---- reading renderers ----

def dig(o, *path):
    for k in path:
        o = o.get(k) if isinstance(o, dict) else None
    return o


def text(o):
    """simpleText / runs[].text / content."""
    if isinstance(o, str):
        return o.strip()
    if not isinstance(o, dict):
        return ""
    return (o.get("simpleText") or "".join(r.get("text", "") for r in o.get("runs") or []) or o.get("content") or "").strip()


def _each(o, depth=16):
    """Every (key, value) below [o]."""
    if depth < 0:
        return
    if isinstance(o, dict):
        for k, v in o.items():
            yield k, v
            yield from _each(v, depth - 1)
    elif isinstance(o, list):
        for v in o:
            yield from _each(v, depth - 1)


def _channel_in(o):
    return next((v["browseId"] for k, v in _each(o, 12) if k == "browseEndpoint" and isinstance(v, dict) and _UC.match(v.get("browseId") or "")), "")


def _badges(o):
    """[(text, style)] of the badges on a thumbnail."""
    out = []
    for k, v in _each(o):
        if k == "thumbnailBadgeViewModel" and isinstance(v, dict):
            out.append((v.get("text", ""), v.get("badgeStyle", "")))
        elif k == "thumbnailOverlayTimeStatusRenderer" and isinstance(v, dict):
            out.append((text(v.get("text")), v.get("style", "")))
    return out


def _thumb_in(o):
    for k, v in _each(o):
        m = k == "url" and isinstance(v, str) and re.search(r"/vi(?:_webp)?/([A-Za-z0-9_-]{11})/", v)
        if m:
            return m[1]
    return ""


def _watch_in(o):
    return next((v["videoId"] for k, v in _each(o, 10) if k == "watchEndpoint" and isinstance(v, dict) and _VID.match(v.get("videoId") or "")), "")


def members_only(o):
    for k, v in _each(o):
        if isinstance(v, str) and (k in ("style", "badgeStyle") and v in ("BADGE_STYLE_TYPE_MEMBERS_ONLY", "BADGE_MEMBERS_ONLY")
                                   or k in ("label", "badgeText", "text") and v.strip().lower() in ("members only", "members first", "members-only")):
            return True
    return False


def _views(s):
    return s.endswith((" views", " view", " watching")) or s == "No views"


def _aged(s):
    return s.endswith(" ago") or s.startswith(("Streamed", "Premieres", "Scheduled"))


def _first(xs, ok, default=""):
    return next((x for x in xs if ok(x)), default)


def _video(r):
    vid = r.get("videoId") or ""
    if not _VID.match(vid):
        return None
    owner = r.get("ownerText") or r.get("shortBylineText") or r.get("longBylineText")
    bs = _badges(r.get("thumbnailOverlays"))
    dur = parse_duration(text(r.get("lengthText"))) or int(r.get("lengthSeconds") or 0) or _first((parse_duration(b[0]) for b in bs), bool, 0)
    live = "upcomingEventData" in r or any(b[1] in ("LIVE", "UPCOMING") for b in bs) or any(
        dig(b, "metadataBadgeRenderer", "style") == "BADGE_STYLE_TYPE_LIVE_NOW" for b in r.get("badges") or [])
    info = [x.strip() for x in text(r.get("videoInfo")).split("•")]
    return Item("short" if dig(r, "navigationEndpoint", "reelWatchEndpoint") else "video", vid, text(r.get("title")) or text(r.get("headline")),
                text(owner), _channel_in(owner), dur, text(r.get("shortViewCountText")) or text(r.get("viewCountText")) or _first(info, _views),
                text(r.get("publishedTimeText")) or _first(info, _aged), live=live, members=members_only(r))


def _reel(r):
    vid = r.get("videoId") or ""
    return Item("short", vid, text(r.get("headline")), views=text(r.get("viewCountText"))) if _VID.match(vid) else None


def _short(r):
    vid, ent = dig(r, "onTap", "innertubeCommand", "reelWatchEndpoint", "videoId") or "", r.get("entityId") or ""
    if not _VID.match(vid):
        vid = ent[-11:] if ent.startswith("shorts-") and _VID.match(ent[-11:]) else ""
    if not vid:
        return None
    om = r.get("overlayMetadata") or {}
    m = re.match(r"^(.+), [^,]+ views? - play Short$", r.get("accessibilityText") or "")
    return Item("short", vid, text(om.get("primaryText")) or (m[1] if m else ""), views=text(om.get("secondaryText")))


def _lockup(v):
    id_, type_ = v.get("contentId") or "", v.get("contentType") or ""
    if not id_:
        return None
    md = dig(v, "metadata", "lockupMetadataViewModel") or {}
    title, channel, cid, texts = text(md.get("title")), "", "", []
    for row in dig(md, "metadata", "contentMetadataViewModel", "metadataRows") or []:
        for part in row.get("metadataParts") or []:
            t = text(part.get("text"))
            if t in ("Playlist", "Podcast", "Album"):
                continue
            c = _channel_in(dig(part, "text", "commandRuns"))
            if t and c and not cid:
                channel, cid = t, c
            elif t:
                texts.append(t)
    bs = _badges(v.get("contentImage"))
    if type_ == "LOCKUP_CONTENT_TYPE_VIDEO" or not type_ and _VID.match(id_):
        return Item("video", id_, title, channel or _first(texts, lambda x: not _views(x) and not _aged(x)), cid, _first((parse_duration(b[0]) for b in bs), bool, 0),
                    _first(texts, _views), _first(texts, _aged), members=members_only(v),
                    live=any(b[1].endswith("_LIVE") or b[0].upper() in ("LIVE", "UPCOMING") for b in bs))
    if type_ in ("LOCKUP_CONTENT_TYPE_PLAYLIST", "LOCKUP_CONTENT_TYPE_PODCAST", "LOCKUP_CONTENT_TYPE_ALBUM"):
        return Item("playlist", id_, title, channel, cid, count=_first((b[0] for b in bs), lambda x: re.search(r"\d", x)),
                    thumb=_thumb_in(v.get("contentImage")) or _watch_in(v.get("itemPlayback")))
    return Item("channel", id_, title, count=_first(texts, lambda x: "subscriber" in x)) if _UC.match(id_) else None


def _channel(r):
    id_ = r.get("channelId") or ""
    if not _UC.match(id_):
        return None
    two = [text(r.get("subscriberCountText")), text(r.get("videoCountText"))]  # the first one holds the @handle in search
    pics = dig(r, "thumbnail", "thumbnails") or []
    pic = pics[-1].get("url", "") if pics else ""
    return Item("channel", id_, text(r.get("title")), handle=_first(two, lambda x: x.startswith("@")), thumb="https:" + pic if pic.startswith("//") else pic,
                count=_first(two, lambda x: "subscriber" in x) or _first(two, lambda x: x and not x.startswith("@")))


def _playlist(r):
    id_ = r.get("playlistId") or ""
    if not id_:
        return None
    owner = r.get("shortBylineText") or r.get("longBylineText") or r.get("ownerText")
    n = r.get("videoCount")
    return Item("playlist", id_, text(r.get("title")), text(owner), _channel_in(owner), count=text(r.get("videoCountText")) or (f"{n} videos" if n else ""),
                thumb=_watch_in(r.get("navigationEndpoint")) or _thumb_in(r.get("thumbnail") or r.get("thumbnails")))


_READ = {**dict.fromkeys(("videoRenderer", "gridVideoRenderer", "compactVideoRenderer", "playlistVideoRenderer", "playlistPanelVideoRenderer",
                          "videoWithContextRenderer"), _video),
         "reelItemRenderer": _reel, "shortsLockupViewModel": _short, "lockupViewModel": _lockup,
         "channelRenderer": _channel, "gridChannelRenderer": _channel,
         "playlistRenderer": _playlist, "gridPlaylistRenderer": _playlist, "compactPlaylistRenderer": _playlist}
_SKIP = {"header", "menu", "showEngagementPanelEndpoint", "engagementPanels", "engagementPanel", "frameworkUpdates", "responseContext", "topbar",
         "microformat", "sidebar", "secondaryContents", "metadata", "contextMenu"}


def _token(o):
    return next((v["token"] for k, v in _each(o, 40) if k == "continuationCommand" and isinstance(v, dict) and v.get("token")), None)


def page(o):
    """A search / browse answer (first part or a continuation) -> ([Item], token of the next part or None)."""
    items, tok = OrderedDict(), {"list": None, "last": None}

    def walk(v):
        if isinstance(v, list):
            before = len(items)
            for e in v:
                c = isinstance(e, dict) and (e.get("continuationItemRenderer") or e.get("continuationItemViewModel"))
                t = _token(c) if c else None
                if t is None:
                    walk(e)
                    continue
                # the token that closes a list of results wins: playlists carry a second one, for "more playlists"
                if tok["list"] is None and len(items) > before:
                    tok["list"] = t
                tok["last"] = t
        elif isinstance(v, dict):
            for k, c in v.items():
                if k in _SKIP or not isinstance(c, (dict, list)):
                    continue
                if k in _READ and isinstance(c, dict):
                    i = _READ[k](c)
                    if i and i.id:
                        items.setdefault((i.kind, i.id), i)
                elif k in ("continuationItemRenderer", "continuationItemViewModel"):
                    tok["last"] = _token(c) or tok["last"]
                elif k == "nextContinuationData":
                    tok["last"] = c.get("continuation") or tok["last"]
                else:
                    walk(c)
    for root in ("contents", "onResponseReceivedActions", "onResponseReceivedCommands", "continuationContents"):
        walk(o.get(root))
    return list(items.values()), tok["list"] or tok["last"]


def sort_chips(o):
    """{"latest" / "popular" / "oldest": continuation token} of a channel's Videos or Shorts tab."""
    chips = []

    def walk(x, depth=0):
        if depth > 60:
            return
        if isinstance(x, list):
            for v in x:
                walk(v, depth + 1)
        elif isinstance(x, dict):
            vm, old = x.get("chipViewModel"), x.get("chipCloudChipRenderer")
            t = _token(vm.get("tapCommand")) if vm else _token(old.get("navigationEndpoint")) if old else None
            if t:
                chips.append((vm.get("text", "") if vm else text(old.get("text")), t))
            elif not vm and not old:
                for v in x.values():
                    walk(v, depth + 1)
    walk(o)
    out = {}
    for name, t in chips:
        for key, starts in (("latest", ("latest", "newest", "enson", "enyeni")), ("popular", ("popular", "popule", "mostpopular")), ("oldest", ("oldest", "eneski"))):
            if fold(name).startswith(starts):
                out.setdefault(key, t)
    return out or (dict(zip(("latest", "popular", "oldest"), (t for _, t in chips))) if len(chips) == 3 else {})


# ---- page heads ----

@dataclass
class Head:
    id: str
    title: str
    handle: str = ""
    count: str = ""
    owner: str = ""
    owner_id: str = ""
    tabs: dict = None
    thumb: str = ""


def _contents(o, depth=10):
    out = []
    if depth < 0:
        return out
    if isinstance(o, dict):
        if isinstance(o.get("content"), str) and o["content"]:
            out.append(o["content"])
        for k, v in o.items():
            if k != "content":
                out += _contents(v, depth - 1)
    elif isinstance(o, list):
        for v in o:
            out += _contents(v, depth - 1)
    return out


def channel_head(o):
    md, h = dig(o, "metadata", "channelMetadataRenderer") or {}, o.get("header") or {}
    old = h.get("c4TabbedHeaderRenderer") or {}
    id_ = _first((md.get("externalId") or "", old.get("channelId") or ""), _UC.match)
    if not id_:
        return None
    words = [p.strip() for s in _contents(dig(h, "pageHeaderRenderer", "content", "pageHeaderViewModel", "metadata")) for p in s.split("•")]
    tabs = {}
    for t in dig(o, "contents", "twoColumnBrowseResultsRenderer", "tabs") or []:
        ep = (t.get("tabRenderer") or t.get("expandableTabRenderer") or {}).get("endpoint") or {}
        url = (dig(ep, "commandMetadata", "webCommandMetadata", "url") or "").split("?")[0].rsplit("/", 1)[-1]
        params = dig(ep, "browseEndpoint", "params")
        if url and params:
            tabs[url] = params
    handle = (md.get("vanityChannelUrl") or "").rsplit("/", 1)[-1]
    pics = dig(md, "avatar", "thumbnails") or []
    return Head(id_, md.get("title") or dig(h, "pageHeaderRenderer", "pageTitle") or text(old.get("title")), handle if handle.startswith("@") else "",
                _first(words, lambda x: "subscriber" in x) or text(old.get("subscriberCountText")), tabs=tabs, thumb=pics[0].get("url", "") if pics else "")


def playlist_head(o, id_):
    h, new = dig(o, "header", "playlistHeaderRenderer") or {}, dig(o, "header", "pageHeaderRenderer") or {}
    title = text(h.get("title")) or dig(o, "metadata", "playlistMetadataRenderer", "title") or new.get("pageTitle")
    if not title:
        return None
    words = [] if h else _contents(new.get("content"))
    owner = h.get("ownerText")
    return Head(id_, title, owner=text(owner) or _first(words, lambda x: x.startswith("by ")).removeprefix("by "), owner_id=_channel_in(owner) or _channel_in(o.get("header")),
                count=text(h.get("numVideosText")) or text(h.get("stats")) or _first(words, lambda x: x.endswith((" videos", " video"))))


def alert(o):
    """YouTube's own message for a missing or unavailable page, or None."""
    for a in o.get("alerts") or []:
        r = a.get("alertRenderer") or a.get("alertWithButtonRenderer") or {}
        if r.get("type") == "ERROR":
            return text(r.get("text")) or tr("Unavailable", "Kullanılamıyor")
    return None


def empty_channel(o):
    r = next((v for k, v in _each(o.get("contents"), 12) if k == "channelOwnerEmptyStateRenderer"), None)
    return None if r is None else text(r.get("description")) or tr("This channel has no content", "Bu kanalda içerik yok")


def region_blocked(o):
    a = (alert(o) or "").lower()
    return "error" in o or any(x in a for x in ("not available", "legal", "country", "blocked", "unavailable")) or empty_channel(o) is not None


# ---- requests ----

def search_params(sort=0, date=0, type_=0, dur=0):
    """YouTube's "sp" value: SearchParams { 1: sort, 2: Filters { 1: date, 2: type, 3: duration } }."""
    inner = b"".join(bytes((k, v)) for k, v in ((0x08, date), (0x10, type_), (0x18, dur)) if v)
    out = (bytes((0x08, sort)) if sort else b"") + (bytes((0x12, len(inner))) + inner if inner else b"")
    return base64.b64encode(out).decode().replace("=", "%3D")


def search(query, params):
    return page(call("search", query=query, params=params))


def search_more(token):
    return page(call("search", continuation=token))


def more(token):
    return page(call("browse", continuation=token))


def _browse(region, **body):
    """A page, asked again from [region] when it is blocked in this country."""
    o = call("browse", **body)
    if region and region_blocked(o):
        b = call("browse", gl=region, **body)
        if not region_blocked(b):
            return b
    return o


def channel(id_, tab="videos", params=None, region="US"):
    """-> (Head or None, items, token, sort chips, message)."""
    o = _browse(region, browseId=id_, params=params or TABS[tab])
    items, token = page(o)
    return channel_head(o), items, token, sort_chips(o), alert(o) or empty_channel(o)


def playlist(id_, region="US"):
    """-> (Head or None, items, token, message)."""
    o = _browse(region, browseId="VL" + id_)
    items, token = page(o)
    return playlist_head(o, id_), [i for i in items if i.is_video], token, alert(o)


def whole_playlist(id_, limit=5000, progress=None, stop=lambda: False, region="US"):
    """-> (Head or None, every video of the list)."""
    head, items, token, msg = playlist(id_, region)
    if not items and msg:
        raise yt.YtError(msg)
    seen = {i.id for i in items}
    while token and len(items) < limit and not stop():
        got, token = more(token)
        fresh = [i for i in got if i.is_video and i.id not in seen]
        if not fresh:
            break
        seen.update(i.id for i in fresh)
        items += fresh
        if progress:
            progress(len(items))
    return head, items


def whole_channel(id_, limit=5000, progress=None, stop=lambda: False, region="US"):
    head, items, token, _, msg = channel(id_, region=region)
    if not items and msg:
        raise yt.YtError(msg)
    items, seen = [i for i in items if i.is_video], {i.id for i in items}
    while token and len(items) < limit and not stop():
        got, token = more(token)
        fresh = [i for i in got if i.is_video and i.id not in seen]
        if not fresh:
            break
        seen.update(i.id for i in fresh)
        items += fresh
        if progress:
            progress(len(items))
    for i in items:
        i.channel, i.channel_id = i.channel or (head.title if head else ""), i.channel_id or id_
    return head, items


def resolve(url):
    """An @handle, /c/ or /user/ address -> channel id, or None."""
    o = call("navigation/resolve_url", url=url)
    id_ = dig(o, "endpoint", "browseEndpoint", "browseId") or ""
    return id_ if _UC.match(id_) else None


# ---- links ----

_HOST = r"(?:https?://)?(?:(?:www|m|music)\.)?youtube\.com"


def target(s, bare_id=False):
    """What a pasted text means: ("video" | "playlist" | "channel" | "url" | "query" | None, value).

    "url" needs resolve(). [bare_id]: a lone 11-character word is a video id, not a search word."""
    s = (s or "").strip()
    vid = yt.video_id(s) or (s if bare_id and _VID.match(s) else None)
    if vid:
        return "video", vid
    if yt.playlist_id(s):
        return "playlist", yt.playlist_id(s)
    m = re.search(_HOST + r"/channel/(UC[A-Za-z0-9_-]{22})(?![A-Za-z0-9_-])", s, re.I)
    if m or _UC.match(s):
        return "channel", m[1] if m else s
    m = re.search(_HOST + r"/(@[\w.%-]{1,100}|(?:c|user)/[\w.%-]{1,100})", s, re.I) or re.match(r"^(@[\w.-]{3,100})$", s)
    if m:
        return "url", f"{yt.HOST}/{m[1]}"
    if not s or re.match(r"^(https?://|www\.)\S+$", s, re.I):
        return None, s
    return "query", s


# ---- channels with a similar name ----

def similar(a, b):
    x, y = fold(a), fold(b)
    if not x or not y:
        return False
    if x == y or min(len(x), len(y)) >= 4 and (x in y or y in x):
        return True
    d = list(range(len(y) + 1))
    for i, cx in enumerate(x, 1):
        prev, d[0] = d[0], i
        for j, cy in enumerate(y, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (cx != cy))
    return d[-1] <= max(2, min(len(x), len(y)) // 5)


def missing_channels(query, videos, have):
    """Channels YouTube's channel search leaves out (blocked in this country), found as the owners of videos."""
    out = {}
    for v in videos:
        if v.is_video and v.channel_id and v.channel_id not in have and similar(query, v.channel) and len(fold(query)) * 2 >= len(fold(v.channel)):
            out.setdefault(v.channel_id, Item("channel", v.channel_id, v.channel, count=tr("Found by its videos", "Videolarından bulundu")))
    return list(out.values())[:3]


# ---- channel RSS: the 15 newest uploads ----

_NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015", "m": "http://search.yahoo.com/mrss/"}


def views_text(n):
    if n < 1000:
        return tr(f"{n} views", f"{n} görüntüleme")
    for div, en, tr_ in ((10**9, "B", " Mr"), (10**6, "M", " Mn"), (10**3, "K", " B")):
        if n >= div:
            v = n / div
            s = f"{int(v * 10) / 10:.1f}".removesuffix(".0") if v < 10 else str(int(v))
            return tr(f"{s}{en} views", f"{s}{tr_} görüntüleme")


def parse_rss(data, channel_id):
    root, out = ET.fromstring(data), []
    owner = root.findtext("a:author/a:name", "", _NS)
    for e in root.findall("a:entry", _NS):
        vid, link, st = e.findtext("yt:videoId", "", _NS), e.find("a:link", _NS), e.find(".//m:statistics", _NS)
        if not _VID.match(vid):
            continue
        try:
            at = int(datetime.fromisoformat(e.findtext("a:published", "", _NS)).timestamp())
        except ValueError:
            at = 0
        n = st.get("views") if st is not None else None
        out.append(Item("short" if link is not None and "/shorts/" in link.get("href", "") else "video", vid, e.findtext("a:title", "", _NS),
                        e.findtext("a:author/a:name", owner, _NS), channel_id, published=at, views=views_text(int(n)) if (n or "").isdigit() else ""))
    return out


def rss(channel_id, members=False):
    """[members]: the channel's members-only uploads instead (its public UUMO… list), which the normal feed leaves out."""
    q = "playlist_id=UUMO" + channel_id[2:] if members else "channel_id=" + urllib.parse.quote(channel_id)
    items = parse_rss(yt.get(f"{yt.HOST}/feeds/videos.xml?{q}", UA), channel_id)
    return [replace(i, members=True) for i in items] if members else items
