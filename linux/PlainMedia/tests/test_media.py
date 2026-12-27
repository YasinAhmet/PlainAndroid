"""Offline tests of what surrounds the music: feeds, filters, Spotify pages, the account, downloads, tidying up and video."""
import hashlib
import json
from pathlib import Path
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile

from test_core import TMP  # first: it points the data folder to a temporary one

from plainmedia import account, downloads, feeds, helper, signin, spotify, store, tidy, web, yt, ytsync  # noqa: E402
from plainmedia.model import Track  # noqa: E402
from plainmedia.web import Item  # noqa: E402

NOW = 1_800_000_000
A, B, C = ("UC" + x * 22 for x in "abc")
RAMMSTEIN = "6wWVKhxIU2cEi0K81v7HvP"


def video(id_, ch=A, at=0, kind="video", **kw):
    return Item(kind, id_, "t" + id_, "n" + ch, ch, published=at, **kw)


def ids(items):
    return [i.id for i in items]


class Feeds(unittest.TestCase):
    def test_takeout(self):
        csv = f"\ufeffKanal kimliği,Kanal URL'si,Kanal başlığı\n{A},http://www.youtube.com/channel/{A},\"Bir, iki\"\n{B},http://www.youtube.com/channel/{B},\nx,y,z\n{A},,again\n"
        want = [(A, "Bir, iki"), (B, B)]
        self.assertEqual(feeds.parse_takeout_csv(csv), want)
        p = Path(TMP.name) / "takeout.zip"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("Takeout/other.csv", "\n".join(f"UC{i:022d},t" for i in range(9)))
            z.writestr("Takeout/YouTube/subscriptions.csv", csv)
        self.assertEqual(feeds.read_takeout(p), want)

    def test_follow_and_undo(self):
        f = feeds.Follows()
        self.assertEqual(f.add([(A, "zeta"), (B, "Çağ"), (A, "again"), ("bad", "x")]), 2)
        self.assertEqual([x["title"] for x in f.all], ["Çağ", "zeta"])
        gone = f.remove([B])
        self.assertFalse(feeds.Follows().has(B))
        f.restore(gone)
        f.restore(gone)
        self.assertEqual([x["id"] for x in feeds.Follows().all], [B, A])

    def test_custom_feed_strip(self):
        c = feeds.CustomFeeds()
        f = {"channels": [{"id": A}, {"id": B}], "unwatched": False}
        pool = [video("a1", at=100), video("b1", B, 300), video("a2", at=200), video("c1", C, 999), video("b0", B), video("a1", at=100), video("p", kind="playlist")]
        self.assertEqual(ids(c.strip(f, pool, lambda _: False)), ["b1", "a2", "a1", "b0"])
        many, seen = [video(f"v{i}", at=i) for i in range(1, 41)], {f"v{i}" for i in range(21, 41)}
        self.assertEqual(len(c.strip(f, many, seen.__contains__)), c.STRIP)
        got = ids(c.strip({**f, "unwatched": True}, many, seen.__contains__))  # watched ones go before the limit
        self.assertEqual((len(got), got[0]), (20, "v20"))

    def test_custom_feeds_damaged(self):
        d = {"feeds": [{"id": 3, "name": "  A   b ", "channels": [{"id": A, "title": ""}, {"id": A}, {"id": "bad"}, 5, None]}, 7, None, {"id": 3, "channels": []}, {}]}
        r = feeds.CustomFeeds.clean(d)
        self.assertEqual([f["name"] for f in r], ["A b", "Feed 2", "Feed 3"])
        self.assertEqual(r[0]["channels"], [{"id": A, "title": A}])
        self.assertEqual(len({f["id"] for f in r}), 3)
        for bad in ("garbage", "[1]", '{"feeds": [{"id": 1, "na', '{"version": 1}'):
            (store.DATA / "custom_feeds.json").write_text(bad)
            self.assertEqual(feeds.CustomFeeds().all, [])

    def test_custom_feeds_edit(self):
        c = feeds.CustomFeeds()
        f, g = c.add("  "), c.add("G")
        self.assertEqual(c.add_channels(f, [(A, "A"), (A, "A"), (B, "B")]), 2)
        self.assertEqual(c.add_channels(f, [(A, "A")]), 0)
        c.move(g["id"], -5)
        again = feeds.CustomFeeds()
        self.assertEqual([x["name"] for x in again.all], ["G", f["name"]])
        self.assertEqual(again.channel_ids(), [A, B])

    def test_resume(self):
        self.assertEqual([feeds.Resume.worth(*x) for x in ((4, 600), (5, 600), (590, 600), (60, 0), (20, 40))], [False, True, False, True, True])
        r = feeds.Resume()
        r.put("long", 300, 900)
        r.put("short", 60, 200)
        self.assertEqual((r.get("long", True), r.get("short", True), r.get("short")), (300, 0, 60))
        r.put("long", 899, 900)  # finished
        self.assertEqual(r.get("long"), 0)
        r.mark("seen")
        self.assertTrue(feeds.Resume().watched("seen"))


class Filters(unittest.TestCase):
    def test_search_params(self):
        """Every combination the Android app builds; each was checked against YouTube on 2026-11-26."""
        dates, lengths = {"ANY": 0, "TODAY": 2, "WEEK": 3, "MONTH": 4, "YEAR": 5}, {"ANY": 0, "SHORT": 1, "MEDIUM": 3, "LONG": 2}
        lines = (Path(__file__).parent / "sp_expected.txt").read_text().split("\n")
        n = 0
        for line in filter(None, lines):
            t, d, u, s, want = line.split(" ")
            f = {**feeds.SEARCH, "date": dates[d], "dur": lengths[u], "sort": "views" if s == "POPULAR" else ""}
            self.assertEqual(feeds.search_sp(("video", "channel", "playlist")[int(t)], f), want, line)
            n += 1
        self.assertEqual(n, 44)

    def test_hide(self):
        song, short = video("s", age="3 days ago"), video("h", kind="short", age="2 hours ago")
        song.channel = "Artist - Topic"
        live, mem = video("l", live=True), video("m", members=True, age="1 year ago")
        items = [song, short, live, mem]

        def got(**f):
            return "".join(ids(feeds.filter_search(items, {**feeds.SEARCH, **f}, lambda x: x == "s")))
        self.assertEqual([got(), got(no_shorts=True), got(no_live=True), got(members=True), got(music=True), got(no_saved=True), got(sort="new")],
                         ["shlm", "slm", "shm", "m", "s", "hlm", "hsml"])

    def test_feed(self):
        items = [video("new", at=NOW - 3600), video("old", B, NOW - 9 * 86400)]

        def got(**f):
            return ids(feeds.filter_feed(items, {**feeds.FEED, **f}, lambda _: False, lambda x: x == "new", NOW))
        self.assertEqual([got(), got(age=86400), got(channels=[B]), got(unwatched=True)], [["new", "old"], ["new"], ["old"], ["old"]])


class Spotify(unittest.TestCase):
    def test_links(self):
        for s in (f"https://open.spotify.com/artist/{RAMMSTEIN}?si=abc", f"https://open.spotify.com/intl-tr/artist/{RAMMSTEIN}", f"spotify:artist:{RAMMSTEIN}"):
            self.assertEqual(spotify.target(s), ("artist", RAMMSTEIN))
        self.assertEqual(spotify.target("https://open.spotify.com/user/some.one?si=1"), ("user", "some.one"))

    def test_profile(self):
        o = {"found": True, "name": "Ben", "showAll": True, "lists": [{"id": "a", "name": "Bir"}, {"id": "a", "name": "Bir"}, {"id": "b"}, {"name": "x"}]}
        self.assertEqual(spotify.parse_profile(json.dumps(o)), (True, "Ben", True, [("playlist", "a", "Bir"), ("playlist", "b", "b")]))

    def test_releases(self):
        """The shape of the page script's answer (2026-12-22)."""
        rs = [("s1", "Engel", "Single", 1997), ("a3", "Zeit", "Album", 2022), ("c1", "Made In Germany", "Compilation", 2011), ("a1", "Sehnsucht", "Album", 1997),
              ("a2", "Mutter", "Albüm", 2001), ("e1", "Some EP", "EP", 2000), ("a1", "Sehnsucht", "Album", 1997)]
        name, got = spotify.parse_releases(json.dumps({"name": "Rammstein", "releases": [dict(zip(("id", "t", "k", "y"), r)) for r in rs]}))
        self.assertEqual((name, [r.id for r in got]), ("Rammstein", ["a1", "a2", "a3", "e1", "s1", "c1"]))


class Mirror(unittest.TestCase):
    def test_keeps_the_users_changes(self):
        p = store.Playlists()
        a, b, c, d, mine = (Track(x * 11, x) for x in "abcdm")

        def names():
            return "".join(t["title"] for t in p.get(id_)["tracks"])
        id_ = p.mirror("spotify:x", "X", [a, b, c])
        self.assertEqual(names(), "abc")
        p.remove(id_, b.key)
        p.add(id_, [mine])
        self.assertEqual((p.mirror("spotify:x", "X", [a, b, d, c]), names()), (id_, "adcm"))  # b stays out, d gets its place, m stays
        p.mirror("spotify:x", "X", [a, d])
        self.assertEqual(names(), "adm")


COOKIES = "\n".join(["# Netscape HTTP Cookie File", ""] + ["\t".join(x) for x in (
    (".youtube.com", "TRUE", "/", "TRUE", "1900000000", "SAPISID", "FAKE_SAPISID_abc/def"),
    (".youtube.com", "TRUE", "/", "TRUE", "1900000000", "__Secure-3PAPISID", "FAKE_3P"),
    ("#HttpOnly_.youtube.com", "TRUE", "/", "TRUE", "1900000000", "SID", "FAKE_SID"),
    ("#HttpOnly_.youtube.com", "TRUE", "/", "TRUE", "1900000000", "LOGIN_INFO", "FAKE_LOGIN:INFO=="),
    (".youtube.com", "TRUE", "/", "TRUE", "1900000000", "VISITOR_INFO1_LIVE", "FAKE_TRACKING"),
    (".youtube.com", "TRUE", "/", "TRUE", "1600000000", "HSID", "FAKE_EXPIRED"),
    (".google.com", "TRUE", "/", "TRUE", "1900000000", "SID", "FAKE_GOOGLE_SID"),
    ("broken line without tabs",))])


class Account(unittest.TestCase):
    def test_only_youtubes_own_cookies(self):
        jar, dropped = account.parse_cookies(COOKIES, NOW)
        self.assertEqual((set(jar), dropped, jar["SID"][0]), ({"SAPISID", "__Secure-3PAPISID", "SID", "LOGIN_INFO"}, 4, "FAKE_SID"))
        self.assertTrue(account.signed_in(jar))
        del jar["LOGIN_INFO"]
        self.assertFalse(account.signed_in(jar))

    def test_auth_header(self):
        jar, _ = account.parse_cookies(COOKIES, NOW)
        first, *_, last = account.auth_header(jar, 5).split(" ")
        self.assertEqual((first, last), ("SAPISIDHASH", "5_" + hashlib.sha1(b"5 FAKE_3P https://www.youtube.com").hexdigest()))

    def test_renewed_cookies(self):
        jar, _ = account.parse_cookies(COOKIES, NOW)
        self.assertTrue(account.apply_set_cookie(jar, [
            "__Secure-1PSIDTS=FAKE_NEW; Domain=.youtube.com; Path=/; Expires=Fri, 26-Nov-2027 10:00:00 GMT; Secure", "SID=; Domain=.youtube.com; Max-Age=0",
            "VISITOR_INFO1_LIVE=x; Domain=.youtube.com", "SAPISID=FAKE_FROM_GOOGLE; Domain=.google.com"], NOW))
        self.assertEqual(jar["__Secure-1PSIDTS"][0], "FAKE_NEW")
        self.assertEqual(jar["SAPISID"][0], "FAKE_SAPISID_abc/def")
        self.assertFalse({"SID", "VISITOR_INFO1_LIVE"} & set(jar))

    def test_sign_in_page(self):
        self.assertTrue(signin.refused("https://accounts.google.com/v3/signin/rejected?x=1"))
        self.assertTrue(signin.refused("https://accounts.google.com/", "This browser or app may not be secure."))
        self.assertFalse(signin.refused(signin.start_url("tr"), "Oturum aç"))
        self.assertTrue(signin.on_youtube("https://www.youtube.com/"))
        for u in ("http://www.youtube.com/", "https://youtube.com.evil.example/", "https://accounts.google.com/?continue=https://www.youtube.com/", ""):
            self.assertFalse(signin.on_youtube(u))

    def signed(self, *answers):
        """An account whose requests are answered with [answers]."""
        a, real, sent = account.Account(), helper.run, []
        helper.run = lambda job, timeout: {"cookies": [["SAPISID", "FAKE", 0], ["LOGIN_INFO", "FAKE", 1900000000], ["VISITOR_INFO1_LIVE", "x", 0], ["SID", "a;b", 0]]}
        try:
            self.assertTrue(a.sign_in())
        finally:
            helper.run = real
        self.addCleanup(a.sign_out)
        answers = iter(answers)
        a._post = lambda endpoint, client, body: (sent.append(body), next(answers))[1]
        return a, sent

    def test_sign_in(self):
        a, _ = self.signed()
        self.assertEqual((set(a.jar), a.usable, account.PATH.stat().st_mode & 0o777), ({"SAPISID", "LOGIN_INFO"}, True, 0o600))
        old = a.signs
        a.sign_out()
        a._update(old, jar={"SAPISID": ["LATE", 0]})  # an answer that arrives after signing out
        self.assertFalse(account.PATH.exists() or a.usable)

    def test_reading_pages(self):
        def rows(ids, token=None):
            more = [{"continuationItemRenderer": {"continuationEndpoint": {"continuationCommand": {"token": token}}}}] if token else []
            return {"contents": [{"channelRenderer": {"channelId": i, "title": {"simpleText": "n" + i}}} for i in ids] + more}
        a, sent = self.signed(rows([A, B], "T"), rows([C]), rows([A], "T"), rows([A], "T"))
        self.assertEqual(a.subscriptions(), ([(A, "n" + A), (B, "n" + B), (C, "n" + C)], True))
        self.assertEqual(sent, [{"browseId": "FEchannels"}, {"continuation": "T"}])
        self.assertEqual(a.subscriptions(), ([(A, "n" + A)], False))  # the same rows again: cut off


class FakeAccount:
    usable, expired = True, False

    def __init__(self):
        self.subs, self.lists = ([(A, "a"), (B, "b")], True), {}

    def subscriptions(self, progress):
        if isinstance(self.subs, Exception):
            raise self.subs
        return self.subs

    def playlist(self, id_):
        if id_ not in self.lists:
            raise yt.YtError("gone")
        return [Track(k * 11, k) for k in self.lists[id_][0]], self.lists[id_][1]


class YouTubeSync(unittest.TestCase):
    def setUp(self):
        for f in ("follows.json", "playlists.json", "account_sync.json"):
            (store.DATA / f).unlink(missing_ok=True)
        self.a, self.f, self.p, self.results = FakeAccount(), feeds.Follows(), store.Playlists(), []
        self.y = ytsync.AccountSync(self.a, self.f, self.p, {"yt_auto": True}, lambda f, *a: f(*a))
        self.y.done = lambda **r: self.results.append(r)

    def sync(self, auto=False):
        real, ytsync.threading.Thread = ytsync.threading.Thread, lambda target, args, **_: type("T", (), {"start": lambda s: target(*args)})()
        try:
            self.y.start(auto)
        finally:
            ytsync.threading.Thread = real
        return self.results[-1]

    def ids(self):
        return {f["id"] for f in self.f.all}

    def songs(self, id_):
        m = self.p.by_source("yt:" + id_)
        return "".join(t["title"] for t in m["tracks"]) if m else None

    def test_subscriptions(self):
        self.f.add([(C, "followed only here")])
        self.y.choose(True, [])
        self.assertEqual((self.sync()["new"], self.ids()), (2, {A, B, C}))
        self.f.remove({A})  # unfollowed here: stays so
        self.assertEqual((self.sync()["new"], self.ids()), (0, {B, C}))
        self.a.subs = [], True  # nothing at all is taken for a failure
        self.assertEqual((self.sync()["gone"], self.ids()), (0, {B, C}))
        self.a.subs = [(A, "a")], False  # cut off
        self.assertEqual((self.sync()["gone"], self.ids()), (0, {B, C}))
        self.a.subs = [(A, "a")], True
        self.assertEqual((self.sync()["gone"], self.ids()), (1, {C}))
        self.a.subs = [(A, "a"), (B, "b")], True  # subscribed again
        self.assertEqual((self.sync()["new"], self.ids()), (1, {B, C}))

    def test_playlists(self):
        self.a.lists = {"LL": ("abc", True)}
        self.y.choose(False, [("LL", "Liked"), ("PLx", "Gone")])
        r = self.sync()
        self.assertEqual((self.songs("LL"), r["failed"], r["error"], self.ids()), ("abc", ["Gone"], None, set()))
        self.a.lists["LL"] = "dab", True
        self.sync()
        self.assertEqual(self.songs("LL"), "dab")
        self.a.lists["LL"] = "d", False  # cut off: nothing is taken out
        self.sync()
        self.assertEqual(self.songs("LL"), "dab")
        self.p.delete(self.p.by_source("yt:LL")["id"])  # deleted here: doesn't come back by itself
        self.sync()
        self.assertEqual((self.songs("LL"), self.y.has("LL")), (None, False))
        self.y.choose(False, [("LL", "Liked")])
        self.sync()
        self.assertEqual(self.songs("LL"), "d")

    def test_when(self):
        self.assertFalse(self.y.due())  # nothing chosen
        self.y.choose(True, [])
        self.assertTrue(self.y.due())
        self.sync(True)
        self.assertFalse(self.y.due())
        self.assertTrue(self.y.due(time.time() + 3700))
        self.a.expired = True
        self.assertFalse(self.y.due(time.time() + 3700))
        self.a.expired, self.y.settings["yt_auto"] = False, False
        self.assertFalse(self.y.due(time.time() + 3700))

    def test_errors_and_other_accounts(self):
        self.y.signed_in("one")
        self.y.choose(True, [])
        self.sync()
        self.a.subs = account.SignedOut("over")
        self.assertIsInstance(self.sync(True)["error"], account.SignedOut)
        self.assertEqual(self.ids(), {A, B})
        self.y.signed_in("one")
        self.assertTrue(self.y.chosen)
        self.y.signed_in("two")  # doesn't undo what came from the first
        self.assertEqual((self.y.chosen, self.y.d["subs"], self.ids()), (False, [], {A, B}))

    def test_signed_out_meanwhile(self):
        self.y.choose(True, [])
        self.a.subscriptions = lambda progress: (self.y.forget(), ([(A, "a")], True))[1]
        real, ytsync.threading.Thread = ytsync.threading.Thread, lambda target, args, **_: type("T", (), {"start": lambda s: target(*args)})()
        try:
            self.y.start()
        finally:
            ytsync.threading.Thread = real
        self.assertEqual((self.ids(), self.results, self.y.running), (set(), [], False))


class Albums(unittest.TestCase):
    def test_titles_and_artists(self):
        for title, want in (("Rammstein - Du Hast (Official Video)", "Du Hast"), ("Rammstein: Deutschland (Official Video)", "Deutschland"),
                            ("Rammstein - Mein Herz brennt [Piano Version] (Official Video)", "Mein Herz brennt"), ("Ich will", "Ich will"), ("Engel - Rammstein (HD)", "Engel")):
            self.assertEqual(downloads.song_title(title, "Rammstein"), want)
        for name in ("Rammstein Official", "RammsteinVEVO", "Rammstein - Topic", "Rammstein"):
            self.assertEqual(downloads.artist_of(name), "Rammstein")

    def test_pick(self):
        found = [Track("a", "Du hast", "Rammstein", "Sehnsucht", 234), Track("b", "Du hast (Live)", "Rammstein", "Völkerball", 240)]
        self.assertEqual(downloads.pick_album("Du Hast", "Rammstein", found), "Sehnsucht")
        self.assertEqual(downloads.pick_album("Du Hast", "Rammstein", [Track("c", "Du hast", "Some Band", "Covers", 230)]), "")
        self.assertEqual(downloads.pick_album("Du Hast", "Rammstein", [Track("d", "Du hast", "Rammstein", "", 230)]), "")


def file(rel, title="Song", artist="Artist", album="", dur=200, size=5_000_000, saved=False, hash_="", no=0):
    return tidy.File("/m/" + rel, rel, size, Track("/m/" + rel, title, artist, album, dur, no=no), saved, hash_)


class Tidy(unittest.TestCase):
    def test_duplicates(self):
        def pairs(*fs):
            return [(a.rel, b.rel, same) for a, b, same in tidy.duplicates(list(fs))]
        self.assertEqual(pairs(file("a.mp3"), file("b.flac", "Song (Official Audio)", dur=201)), [("a.mp3", "b.flac", False)])
        self.assertEqual(pairs(file("a.mp3"), file("b.mp3", dur=210)), [])  # another length
        self.assertEqual(pairs(file("a.mp3", album="One"), file("b.mp3", album="Two")), [])
        self.assertEqual(pairs(file("x.mp3", "p", hash_="h"), file("long/y.mp3", "q", hash_="h")), [("long/y.mp3", "x.mp3", True)])
        self.assertEqual(pairs(file("a.m4a", saved=True), file("b.flac")), [("b.flac", "a.m4a", False)])  # the app's own download is never removed
        self.assertEqual(pairs(file("a.m4a", saved=True), file("b.m4a", saved=True)), [])

    def test_organise(self):
        fs = [file("1.mp3", "One", "Main feat. X", "Hits 2", no=1), file("2.mp3", "Two", "Main", "Hits 2", no=2), file("3.mp3", "Three", "Guest", "Hits 2", no=3),
              file("4.mp3", "Alone", "Solo"), file("Recordings/5.mp3"), file("6.mp3", dur=8), file("PlainDownload/a/b/7.m4a", saved=True)]
        moves, left = tidy.organise(fs)
        self.assertEqual({f.rel: to for f, to in moves}, {
            "1.mp3": "LocalMusic/Main/Hits 2/01 One.mp3", "2.mp3": "LocalMusic/Main/Hits 2/02 Two.mp3", "3.mp3": "LocalMusic/Main/Hits 2/03 Three.mp3",
            "4.mp3": "LocalMusic/Solo/Singles/Alone.mp3"})
        self.assertEqual([f.rel for f, _ in left], ["Recordings/5.mp3", "6.mp3", "PlainDownload/a/b/7.m4a"])

    def test_moves_can_be_undone(self):
        root = Path(TMP.name) / "music"
        root.mkdir()
        for n in "ab":
            (root / n).write_text(n)
        fs = [tidy.File(str(root / n), n, 1, Track(str(root / n), n)) for n in "ab"]
        done = tidy.apply_moves(root, [(fs[0], "b"), (fs[1], "deep/er/b")])  # b's name is free only after b has left
        self.assertEqual((len(done), (root / "b").read_text(), (root / "deep/er/b").read_text()), (2, "a", "b"))
        tidy.undo_moves()
        self.assertEqual(((root / "a").read_text(), (root / "b").read_text(), tidy.undo_moves()), ("a", "b", {}))

    def test_synced_albums(self):
        ts = [Track("1", "Kill Bill Theme"), Track("2", "Whistle - Kill Bill (Official Video)"), Track("3", "Kill the Lights")]
        self.assertEqual([(n, [t.key for t in s]) for n, s in tidy.by_names(ts)], [("Kill Bill", ["1", "2"])])
        got = tidy.by_covers(ts, {"1": 0b1111, "2": 0b1011, "3": (1 << 64) - 1})
        self.assertEqual([(n, [t.key for t in s]) for n, s in got], [("Kill Bill", ["1", "2"])])


class Video(unittest.TestCase):
    def test_manifest(self):
        def f(mime, **kw):
            return {"mimeType": mime, "url": "https://x/?a=1&b=2", "itag": 1, "indexRange": {"start": "7", "end": "9"}, "initRange": {"start": "0", "end": "6"}, **kw}
        x = ET.fromstring(yt.manifest(f('video/mp4; codecs="avc1.4d"', width=1280, height=720, fps=60, approxDurationMs="1500"), f('audio/mp4; codecs="mp4a.40.2"'), 1))
        n = "{urn:mpeg:dash:schema:mpd:2011}"
        self.assertEqual((x.get("mediaPresentationDuration"), [r.get("codecs") for r in x.iter(n + "Representation")], next(x.iter(n + "BaseURL")).text),
                         ("PT1.5S", ["avc1.4d", "mp4a.40.2"], "https://x/?a=1&b=2"))

    def test_resolution(self):
        c = [(2160, "vp9", 60, 0), (1080, "avc", 30, 0), (360, "avc", 30, 0)]
        self.assertEqual([yt.closest(c, p)[0] for p in (1080, 720, 144, 4320)], [1080, 360, 360, 2160])
        self.assertIsNone(yt.closest([], 720))


class Pages(unittest.TestCase):
    def test_playlist_row(self):
        v = {"contentId": "PL1", "contentType": "LOCKUP_CONTENT_TYPE_PLAYLIST", "metadata": {"lockupMetadataViewModel": {
            "title": {"content": "T"}, "metadata": {"contentMetadataViewModel": {"metadataRows": [{"metadataParts": [{"text": {"content": "Playlist"}}]}]}}}}}
        i = web._lockup(v)
        self.assertEqual((i.kind, i.id, i.title, i.channel), ("playlist", "PL1", "T", ""))


if __name__ == "__main__":
    unittest.main()
