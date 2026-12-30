"""YouTube Music search, artist, album and playlist pages (WEB_REMIX), after youtube/Music.kt and SpotifyModel.kt.

YouTube moves renderers around, so the JSON is walked for known keys instead of fixed paths; unknown shapes are skipped.
"""
from functools import lru_cache
import re

from .model import Card, Track, fold, parse_duration
from .yt import post

VERSION = "1.20260707.12.00"  # yt-dlp 'web_music'; Clients.REMIX_VERSION
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36"
BASE = "https://music.youtube.com/youtubei/v1/"

# "params" of YouTube Music's own search chips (read from a live answer, 2026-12-26)
_CHIP = "AWoSEAUQAxAJEAQQDhAKEBUQEBAR"
FILTERS = {
    "songs": "EgWKAQII" + _CHIP,
    "videos": "EgWKAQIQ" + _CHIP,
    "albums": "EgWKAQIY" + _CHIP,
    "artists": "EgWKAQIg" + _CHIP,
    "playlists": "EgeKAQQoAEABahIQBRADEAkQBBAOEAoQFRAQEBE%3D",
}
_VID = re.compile(r"^[A-Za-z0-9_-]{11}$")


def call(endpoint, **fields):
    client = {"clientName": "WEB_REMIX", "clientVersion": VERSION, "hl": "en", "userAgent": UA}
    return post(BASE + endpoint + "?prettyPrint=false", {"context": {"client": client}, **fields}, {
        "User-Agent": UA, "Origin": "https://music.youtube.com", "X-YouTube-Client-Name": "67", "X-YouTube-Client-Version": VERSION})


# ---- walking ----

def find(o, *keys):
    """Every value stored under one of [keys], in document order (not descending into the ones found)."""
    out = []

    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k in keys:
                    out.append((k, x))
                else:
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(o)
    return out


def first(o, key):
    r = find(o, key)
    return r[0][1] if r else None


def _runs(o):
    return (o or {}).get("runs") or []


def text(o):
    return "".join(r.get("text", "") for r in _runs(o)).strip()


def _page(run):
    """(page type, browse id) of a run's or a row's link."""
    b = ((run.get("navigationEndpoint") or {}).get("browseEndpoint")) or {}
    t = ((b.get("browseEndpointContextSupportedConfigs") or {}).get("browseEndpointContextMusicConfig") or {}).get("pageType", "")
    return t.removeprefix("MUSIC_PAGE_TYPE_"), b.get("browseId", "")


def thumb(o):
    """The largest cover below a thumbnail renderer."""
    for _, t in find(o, "thumbnails"):
        if t:
            return max(t, key=lambda x: x.get("width", 0)).get("url", "")
    return ""


def sized(url, px):
    """Google image hosts scale on request: ask for what is drawn, not for the original."""
    if "googleusercontent.com" in url or "ggpht.com" in url:
        return re.sub(r"=[^=/]*$", "", url) + f"=w{px}-h{px}-p-l90-rj"
    return url


def video_thumb(vid):
    return f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"


# ---- rows ----

_META = re.compile(r"(views?|plays?|likes?|monthly audience|subscribers?)$")


def _track(vid, title, meta, thumb_url, dur=0):
    artists = [r for r in meta if _page(r)[0] == "ARTIST"]
    album = next((r for r in meta if _page(r)[0] == "ALBUM"), None)
    if artists:
        artist = ", ".join(r["text"] for r in artists)
    else:  # artists without a page: the text before the first separator that isn't a type, count or time
        parts = [p.strip() for p in "".join(r.get("text", "") for r in meta).split(" • ")]
        parts = [p for p in parts if p and p not in ("Song", "Video") and not _META.search(p) and not parse_duration(p)]
        artist = parts[0] if parts and not album or len(parts) > 1 else ""
    if not dur:
        dur = next((d for d in (parse_duration(r.get("text")) for r in reversed(meta)) if d), 0)
    return Track(vid, title, artist, album["text"] if album else "", dur, thumb_url or video_thumb(vid),
                 _page(artists[0])[1] if artists else "", _page(album)[1] if album else "")


_KINDS = {"ALBUM": "album", "AUDIOBOOK": "album", "ARTIST": "artist", "USER_CHANNEL": "artist", "PLAYLIST": "playlist"}


def row(r):
    """musicResponsiveListItemRenderer -> Track, Card or None (greyed-out songs, unknown rows)."""
    if r.get("musicItemRendererDisplayPolicy") == "MUSIC_ITEM_RENDERER_DISPLAY_POLICY_GREY_OUT":
        return None
    cols = [_runs((c.get("musicResponsiveListItemFlexColumnRenderer") or {}).get("text")) for c in r.get("flexColumns") or []]
    if not cols or not cols[0]:
        return None
    title = "".join(x.get("text", "") for x in cols[0])
    kind, bid = _page(r)
    if kind in _KINDS and bid:
        sub = "".join(x.get("text", "") for x in cols[1]) if len(cols) > 1 else ""
        return Card(_KINDS[kind], bid, title, sub, thumb(r.get("thumbnail")))
    vid = (r.get("playlistItemData") or {}).get("videoId") or (first(r.get("overlay"), "watchEndpoint") or {}).get("videoId", "")
    if not _VID.match(vid or ""):
        return None
    fixed = [text((c.get("musicResponsiveListItemFixedColumnRenderer") or {}).get("text")) for c in r.get("fixedColumns") or []]
    meta = [x for c in cols[1:] for x in c]
    return _track(vid, title, meta, thumb(r.get("thumbnail")), next((d for d in map(parse_duration, fixed) if d), 0))


def two_row(r):
    """musicTwoRowItemRenderer (artist page shelves) -> Card or Track."""
    title, sub = text(r.get("title")), r.get("subtitle")
    kind, bid = _page(r)
    img = thumb(r.get("thumbnailRenderer"))
    if kind in _KINDS and bid:
        return Card(_KINDS[kind], bid, title, text(sub), img)
    vid = ((r.get("navigationEndpoint") or {}).get("watchEndpoint") or {}).get("videoId", "")
    return _track(vid, title, _runs(sub), img) if _VID.match(vid) else None


def rows(o):
    out, seen = [], set()
    for k, r in find(o, "musicResponsiveListItemRenderer", "musicTwoRowItemRenderer"):
        x = row(r) if k == "musicResponsiveListItemRenderer" else two_row(r)
        if x is None:
            continue
        key = x.key if isinstance(x, Track) else x.id
        if key not in seen:
            seen.add(key)
            out.append(x)
    return out


def next_token(o):
    """The continuation of the main list, or None. Only the list's own: a page can carry one for a side shelf too."""
    for _, shelf in find(o, "musicPlaylistShelfRenderer", "musicShelfRenderer", "gridRenderer",
                         "musicShelfContinuation", "musicPlaylistShelfContinuation", "gridContinuation", "appendContinuationItemsAction"):
        c = first(shelf.get("contents") or shelf.get("continuationItems") or shelf.get("items"), "continuationCommand")
        if c and c.get("token"):
            return c["token"]
        for n in shelf.get("continuations") or []:
            t = (n.get("nextContinuationData") or {}).get("continuation")
            if t:
                return t
    return None


# ---- pages ----

class Listing:
    """An album or playlist page: [tracks] so far and the [token] of the next part."""

    def __init__(self, title, subtitle, img, tracks, token, artist="", artist_id=""):
        self.title, self.subtitle, self.thumb, self.tracks, self.token = title, subtitle, img, tracks, token
        self.artist, self.artist_id = artist, artist_id


def search(query, kind):
    """-> list of Track (songs, videos) or Card."""
    want = {"albums": "album", "artists": "artist", "playlists": "playlist"}.get(kind)
    out = rows(call("search", query=query, params=FILTERS[kind]))
    return [x for x in out if (x.kind == want if isinstance(x, Card) else want is None)]


def parse_listing(o):
    h = first(o, "musicResponsiveHeaderRenderer") or first(o, "musicDetailHeaderRenderer") or {}
    title, img = text(h.get("title")), thumb(h.get("thumbnail"))
    strap = h.get("straplineTextOne")
    link = next((r for r in _runs(strap) if _page(r)[0] == "ARTIST"), None)
    sub = " • ".join(x for x in (text(h.get("subtitle")), text(h.get("secondSubtitle"))) if x)
    shelf = first(o, "musicPlaylistShelfRenderer") or first(o, "musicShelfRenderer")
    tracks = [x for x in rows(shelf) if isinstance(x, Track)]
    page = Listing(title, sub, img, tracks, next_token(o), text(strap), _page(link)[1] if link else "")
    if "Album" in sub or "Single" in sub or "EP" in sub.split():  # album rows carry neither cover, album nor (often) artist
        for t in tracks:
            t.album = t.album or title
            t.artist = t.artist or page.artist
            t.artist_id = t.artist_id or page.artist_id
            t.thumb = img or t.thumb
    return page


def listing(browse_id):
    """An album (MPRE…), or a playlist by its id (PL…, OLAK…) or browse id (VL…)."""
    if not browse_id.startswith(("MPRE", "VL")):
        browse_id = "VL" + browse_id
    page = parse_listing(call("browse", browseId=browse_id))
    if browse_id.startswith("MPRE"):
        for t in page.tracks:
            t.album_id = t.album_id or browse_id
    return page


def more(token):
    """The next part of a listing -> (tracks, token)."""
    o = call("browse", continuation=token)
    return [x for x in rows(o) if isinstance(x, Track)], next_token(o)


def whole(browse_id, limit=5000, progress=None):
    """A listing with all its parts loaded."""
    page = listing(browse_id)
    seen = {t.key for t in page.tracks}
    while page.token and len(page.tracks) < limit:
        ts, page.token = more(page.token)
        fresh = [t for t in ts if t.key not in seen]
        if not fresh:
            break
        seen.update(t.key for t in fresh)
        page.tracks += fresh
        if progress:
            progress(len(page.tracks))
    return page


def parse_about(o, vid):
    out = {}
    for _, r in find(o, "playlistPanelVideoRenderer"):
        if r.get("videoId") == vid:
            for x in _runs(r.get("longBylineText")):
                kind, bid = _page(x)
                kind = {"ARTIST": "artist", "USER_CHANNEL": "channel", "ALBUM": "album"}.get(kind)
                if kind and bid:
                    out.setdefault(kind, Card("album" if kind == "album" else "artist", bid, x["text"]))
            break
    return out


@lru_cache(256)
def about(vid):
    """Who made a video and where it belongs -> {"artist" / "channel" (an uploader without a music page) / "album": Card}, what is known of it."""
    return parse_about(call("next", videoId=vid), vid)


def album_of(vid):
    """The album YouTube Music itself names for a video, or "" (music videos often have none)."""
    a = about(vid).get("album")
    return a.title if a else ""


def find_album(name, artist):
    """The album called [name] by [artist] as a Card, or None."""
    same = [c for c in search(f"{artist} {name}", "albums") if fold(artist) in fold(c.subtitle)]
    return next((c for c in same if fold(c.title) == fold(name)), None)


class Artist:
    def __init__(self):
        self.name = self.thumb = self.songs_list = ""
        self.top, self.albums, self.singles, self.videos = [], [], [], []
        self.albums_more = self.singles_more = None  # (browse id, params) of the full discography page


def parse_artist(o):
    a = Artist()
    h = first(o, "musicImmersiveHeaderRenderer") or first(o, "musicVisualHeaderRenderer") or {}
    a.name, a.thumb = text(h.get("title")), thumb(h.get("thumbnail"))
    for _, s in find(o, "musicShelfRenderer"):
        if text(s.get("title")).lower().endswith("songs"):
            a.top = [x for x in rows(s) if isinstance(x, Track)]
            b = first(s.get("bottomEndpoint"), "browseId") or first(s.get("title"), "browseId") or ""
            a.songs_list = b if b.startswith("VL") else ""
    for _, c in find(o, "musicCarouselShelfRenderer"):
        head = first(c.get("header"), "title")
        name, items = text(head).lower(), rows(c.get("contents"))
        b = first(c.get("header"), "browseEndpoint") or {}
        link = (b.get("browseId"), b.get("params")) if (b.get("browseId") or "").startswith("MPAD") else None
        if name == "albums":
            a.albums, a.albums_more = [x for x in items if isinstance(x, Card)], link
        elif name.startswith("singles"):
            a.singles, a.singles_more = [x for x in items if isinstance(x, Card)], link
        elif name == "videos":
            a.videos = [x for x in items if isinstance(x, Track)]
    return a


def artist(browse_id):
    return parse_artist(call("browse", browseId=browse_id))


def discography(link):
    """Every release behind a "More" link (100 per page)."""
    bid, params = link
    o = call("browse", browseId=bid, **({"params": params} if params else {}))
    out, token = [x for x in rows(o) if isinstance(x, Card)], next_token(o)
    while token and len(out) < 1000:
        o = call("browse", continuation=token)
        got = [x for x in rows(o) if isinstance(x, Card)]
        if not got:
            break
        out += got
        token = next_token(o)
    return out
