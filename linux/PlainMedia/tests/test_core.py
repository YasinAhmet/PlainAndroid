"""Offline tests: python3 -m unittest discover -s tests   (from linux/PlainMedia)"""
import json
import os
from pathlib import Path
import random
import re
import sys
import tempfile
import unittest
from unittest import mock

TMP = tempfile.TemporaryDirectory()
os.environ.update(XDG_DATA_HOME=TMP.name + "/data", XDG_CACHE_HOME=TMP.name + "/cache")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from plainmedia import lang, library, remix, spotify, store, theme, yt  # noqa: E402
from plainmedia.model import Card, Track, duration, fold, local_words, parse_duration, sort_key  # noqa: E402
from plainmedia.playqueue import ALL, OFF, ONE, PlayQueue  # noqa: E402

A, B, C, D, E = (Track(x * 11, x) for x in "abcde")


def names(q):
    return "".join(t.title for t in q.play_order())


class Theme(unittest.TestCase):
    def s(self, name, accent="", back=""):
        return {"theme": name, "accent": accent, "background_color": back}

    def test_text_is_readable_on_every_colour(self):
        some = [f"#{r}{g}{b}" for r in ("00", "77", "FF") for g in ("00", "77", "FF") for b in ("00", "77", "FF")]
        for s in [self.s(t, a) for t in theme.THEMES for a in ["", *some]] + [self.s("custom", a, b) for a in some for b in some]:
            v = dict(x.strip().split(": ") for x in theme.css(s).split("--")[1:] for x in [x.split(";")[0]])
            back = v["window-bg-color"]
            for k in ("window-fg-color", "accent-color", "plain-dim", "plain-label"):
                self.assertGreaterEqual(theme.contrast(v[k], back), 4.5, (s, k))
            self.assertGreaterEqual(theme.contrast(v["accent-fg-color"], v["accent-bg-color"]), 4.5, s)

    def test_choice(self):
        self.assertEqual([k for k in theme.THEMES if not theme.is_dark(self.s(k))], ["sepia", "light"])
        self.assertFalse(theme.is_dark(self.s("custom", back="#FFEEDD")))
        self.assertEqual(theme.base(self.s("custom", back="#102030"))[0], "#102030")
        for bad in (self.s("gone", "red; }"), self.s("custom", None, "#12")):  # a damaged file falls back
            self.assertEqual((theme.base(bad), theme.accent(bad)), (theme.base(self.s("dark")), theme.ACCENT))

    def test_stylesheet_has_no_unknown_colours(self):
        css = (Path(theme.__file__).parent / "widgets.py").read_text(encoding="utf-8").split('CSS = """')[1].split('"""')[0]
        used = set(re.findall(r"var\(--([\w-]+)\)", css))
        self.assertEqual({u for u in used if f"--{u}: " not in theme.css(self.s("dark"))}, set())


class Queue(unittest.TestCase):
    def q(self, start=0, shuffle=False):
        q = PlayQueue(random.Random(1))
        q.set([A, B, C, D], start, shuffle)
        return q

    def test_next_prev_repeat(self):
        q = self.q(3)
        self.assertIsNone(q.peek_next(True))
        q.repeat = ALL
        self.assertEqual((q.peek_next(True), q.peek_next(False)), (0, 0))
        q.repeat = ONE
        self.assertEqual((q.peek_next(True), q.peek_next(False)), (3, 0))
        q = self.q()
        self.assertEqual(q.peek_prev(), 0)
        self.assertIsNone(PlayQueue().peek_next(True))

    def test_shuffle_keeps_current_and_order_returns(self):
        q = self.q(2)
        q.set_shuffle(True)
        self.assertEqual((q.pos, q.current()), (0, C))
        self.assertEqual(sorted(names(q)), list("abcd"))
        q.set_shuffle(False)
        self.assertEqual((names(q), q.current()), ("abcd", C))

    def test_move(self):
        for a, b, order in ((0, 3, "bcda"), (3, 0, "dabc"), (1, 2, "acbd"), (2, 2, "abcd"), (0, 9, "abcd")):
            for shuffle in (False, True):
                q = self.q(1, shuffle)
                cur, before = q.current(), names(q)
                q.move(a, b)
                self.assertIs(q.current(), cur)
                if shuffle:
                    want = list(before)
                    if b < 4:
                        want.insert(b, want.pop(a))
                    self.assertEqual(names(q), "".join(want))
                else:
                    self.assertEqual(names(q), order)

    def test_remove(self):
        q = self.q(1)
        q.remove_at(0)
        self.assertEqual((names(q), q.current()), ("bcd", B))
        q.remove_at(0)
        self.assertEqual((names(q), q.current()), ("cd", C))
        q.jump(1)
        q.remove_at(1)
        self.assertEqual((names(q), q.current()), ("c", C))
        q.remove_at(0)
        self.assertEqual((len(q), q.pos, q.current()), (0, -1, None))

    def test_enqueue_and_clear(self):
        for shuffle in (False, True):
            q = self.q(1, shuffle)
            cur = q.current()
            q.play_next([E])
            self.assertIs(q.at(q.pos + 1), E)
            q.add_to_end([A])
            self.assertEqual(q.play_order()[-1], A)
            self.assertEqual(sorted(q.order), list(range(6)))
            q.clear_after_current()
            self.assertIs(q.current(), cur)
            self.assertIsNone(q.peek_next(False))
            self.assertEqual(sorted(q.order), list(range(len(q.items))))
        q = PlayQueue()
        q.add_to_end([A, B])
        self.assertEqual(q.current(), A)

    def test_save_restore(self):
        q = self.q(1, True)
        q.repeat = ALL
        d = json.loads(json.dumps(q.save()))
        r = PlayQueue()
        r.restore(d, Track.from_dict)
        self.assertEqual((names(r), r.current(), r.shuffle, r.repeat), (names(q), q.current(), True, ALL))
        r.restore({**d, "order": [0, 0, 1], "pos": 99, "repeat": "x"}, Track.from_dict)
        self.assertEqual((names(r), r.pos, r.shuffle, r.repeat), ("abcd", 3, False, OFF))
        r.restore({}, Track.from_dict)
        self.assertIsNone(r.current())


class Text(unittest.TestCase):
    def test_model(self):
        self.assertEqual([duration(x) for x in (0, 59, 61, 3661)], ["", "0:59", "1:01", "1:01:01"])
        self.assertEqual([parse_duration(x) for x in ("3:29", "1:02:03", "Tarkan", None)], [209, 3723, 0, 0])
        self.assertEqual(fold("Tanrı'nın İşi: ŞÖYLE!"), "tanrininisisoyle")
        self.assertLess(sort_key("Çay"), sort_key("Dam"))

    def test_local_words(self):
        lang.init("tr")
        self.addCleanup(lang.init, "en")
        self.assertEqual(local_words("Album • 2001 • 12 songs • 1 hour, 49 minutes"), "Albüm • 2001 • 12 şarkı • 1 saat, 49 dakika")
        self.assertEqual(local_words("Artist • 29.2M monthly audience"), "Sanatçı • 29.2M aylık dinleyici")
        self.assertEqual(local_words("Single • Songs of • 2002"), "Single • Songs of • 2002")

    def test_links(self):
        v = "dQw4w9WgXcQ"
        for s in (f"https://youtu.be/{v}?t=3", f"https://www.youtube.com/watch?list=PL1&v={v}", f"music.youtube.com/watch?v={v}&si=x", f"https://youtube.com/shorts/{v}"):
            self.assertEqual(yt.video_id(s), v)
        self.assertIsNone(yt.video_id("tarkan"))
        self.assertEqual(yt.playlist_id("https://music.youtube.com/playlist?list=PLabc-1&si=2"), "PLabc-1")
        self.assertIsNone(yt.playlist_id(f"https://www.youtube.com/watch?v={v}&list=PL1"))
        self.assertEqual(spotify.target("https://open.spotify.com/intl-tr/playlist/37i9dQ?si=1"), ("playlist", "37i9dQ"))
        self.assertEqual(spotify.target("spotify:album:abc"), ("album", "abc"))
        self.assertIsNone(spotify.target("https://open.spotify.com/track/abc"))

    def test_file_names(self):
        self.assertEqual(library.sanitize(' AC/DC: "Live" <1>?* . '), "AC-DC - 'Live' (1)")
        self.assertLessEqual(len(library.sanitize("ş" * 200).encode()), 120)
        with tempfile.TemporaryDirectory() as d:
            t = Track("x" * 11, "Aşk", "Tarkan - Topic, Biri", "Karma")
            p = library.target(d, t)
            self.assertEqual(p, Path(d) / "PlainDownload/Tarkan/Karma/Aşk.m4a")
            p.parent.mkdir(parents=True)
            p.touch()
            self.assertEqual(library.target(d, t).name, "Aşk (2).m4a")
            self.assertNotIn("..", library.target(d, Track("x" * 11, "..", "../..")).relative_to(d).parts)
            self.assertEqual(library.from_folders(f"{d}/PlainDownload/Tarkan - Topic/Karma/x.m4a", d), ("Tarkan", "Karma"))


def fmt(itag, rate, mime='audio/mp4; codecs="mp4a.40.2"', **kw):
    return {"itag": itag, "bitrate": rate, "mimeType": mime, "url": f"https://x/{itag}", "contentLength": "5", **kw}


class YouTube(unittest.TestCase):
    CLIENT = yt.CLIENTS[0]

    def answer(self, status="OK", reason="", **details):
        return {"playabilityStatus": {"status": status, "reason": reason}, "videoDetails": {"videoId": "v" * 11, "title": "T", "lengthSeconds": "9", **details},
                "streamingData": {"adaptiveFormats": [fmt(139, 48), fmt(140, 128), fmt(251, 160, 'audio/webm; codecs="opus"')]}}

    def test_player(self):
        a = yt.parse_player(self.answer(), self.CLIENT, "v" * 11)
        self.assertEqual((a.url, a.size, a.dur), ("https://x/140", 5, 9))
        for o, other, geo in ((self.answer("LOGIN_REQUIRED", "Sign in to confirm you’re not a bot"), True, False),
                              (self.answer("UNPLAYABLE", "The uploader has not made this video available in your country"), False, True),
                              (self.answer("LOGIN_REQUIRED", "This is a private video"), False, False), (self.answer(isLive=True), False, False),
                              (self.answer(videoId="w" * 11), True, False)):
            with self.assertRaises(yt.YtError) as e:
                yt.parse_player(o, self.CLIENT, "v" * 11)
            self.assertEqual((e.exception.try_other, e.exception.geo), (other, geo), str(e.exception))

    def test_original_audio(self):
        dub = fmt(140, 300, audioTrack={"displayName": "Turkish", "audioIsDefault": True})
        orig = fmt(140, 128, audioTrack={"displayName": "English (original)"})
        self.assertIs(yt.pick_audio([dub, orig]), orig)
        self.assertIsNone(yt.pick_audio([]))
        self.assertEqual(yt.pick_audio([fmt(140, 200, isDrc=True), fmt(139, 48)])["itag"], 139)

    def test_visitor_retry_and_region(self):
        calls = []

        def call(c, vid, visitor, gl):
            calls.append((c["key"], visitor, gl))
            if not visitor:
                return {**self.answer("LOGIN_REQUIRED", "confirm you're not a bot"), "responseContext": {"visitorData": "VV"}}
            return self.answer() if gl else self.answer("UNPLAYABLE", "not available in your country")
        old, yt._call, yt._visitor = yt._call, call, None
        try:
            self.assertEqual(yt.audio("v" * 11).title, "T")
        finally:
            yt._call, yt._visitor = old, None
        self.assertEqual(calls, [("visionos", None, None), ("visionos", "VV", None), ("visionos", "VV", "US")])


def run(text, kind=None, bid=None):
    r = {"text": text}
    if kind:
        r["navigationEndpoint"] = {"browseEndpoint": {"browseId": bid, "browseEndpointContextSupportedConfigs": {
            "browseEndpointContextMusicConfig": {"pageType": "MUSIC_PAGE_TYPE_" + kind}}}}
    return r


def item(vid, cols, **kw):
    return {"musicResponsiveListItemRenderer": {"playlistItemData": {"videoId": vid} if vid else {}, "flexColumns": [
        {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": c}}} for c in cols], **kw}}


class Remix(unittest.TestCase):
    def test_rows(self):
        song = item("a" * 11, [[run("Aşk")], [run("Tarkan", "ARTIST", "UC1"), run(" & "), run("X", "ARTIST", "UC2"), run(" • "), run("Karma", "ALBUM", "MPREb_1"), run(" • "), run("4:23")]])
        plain = item("b" * 11, [[run("Klip")], [run("Video"), run(" • "), run("Biri"), run(" • "), run("5M views"), run(" • "), run("3:00")]])
        grey = item("c" * 11, [[run("Yok")]], musicItemRendererDisplayPolicy="MUSIC_ITEM_RENDERER_DISPLAY_POLICY_GREY_OUT")
        card = item("", [[run("Karma")], [run("Album • Tarkan")]], navigationEndpoint=run("", "ALBUM", "MPREb_1")["navigationEndpoint"])
        a, b, c = remix.rows({"x": [song, plain, grey, song, card, {"musicResponsiveListItemRenderer": {}}]})
        self.assertEqual((a.title, a.artist, a.album, a.dur, a.artist_id, a.album_id), ("Aşk", "Tarkan, X", "Karma", 263, "UC1", "MPREb_1"))
        self.assertEqual((b.artist, b.dur), ("Biri", 180))
        self.assertEqual(c, Card("album", "MPREb_1", "Karma", "Album • Tarkan"))

    def test_only_the_lists_own_continuation(self):
        token = {"continuationItemRenderer": {"continuationEndpoint": {"continuationCommand": {"token": "MINE"}}}}
        side = {"sectionListRenderer": {"continuations": [{"nextContinuationData": {"continuation": "OTHER"}}]}}
        self.assertEqual(remix.next_token({"a": side, "b": {"musicPlaylistShelfRenderer": {"contents": [token]}}}), "MINE")
        self.assertIsNone(remix.next_token({"a": side, "b": {"musicPlaylistShelfRenderer": {"contents": []}}}))

    def test_about(self):
        def answer(*runs):
            return {"x": [{"playlistPanelVideoRenderer": {"videoId": "a" * 11, "longBylineText": {"runs": list(runs)}}}]}
        r = remix.parse_about(answer(run("Muse", "ARTIST", "UC1"), run(" & "), run("X", "ARTIST", "UC2"), run(" • "), run("Absolution", "ALBUM", "MPREb_1"), run(" • "), run("2003")), "a" * 11)
        self.assertEqual(r, {"artist": Card("artist", "UC1", "Muse"), "album": Card("album", "MPREb_1", "Absolution")})
        r = remix.parse_about(answer(run("OptimusPike", "USER_CHANNEL", "UC3"), run(" • "), run("232K views")), "a" * 11)
        self.assertEqual(r, {"channel": Card("artist", "UC3", "OptimusPike")})
        self.assertEqual(remix.parse_about(answer(), "b" * 11), {})

    def test_find_album(self):
        cards = [Card("album", "1", "Absolution", "Album • Cover Band • 2010"), Card("album", "2", "Absolution XX", "Album • Muse • 2023"), Card("album", "3", "Absolution", "Album • Muse • 2003")]
        with mock.patch.object(remix, "search", lambda q, kind: cards):
            self.assertEqual(remix.find_album("absolution", "Muse").id, "3")
            self.assertIsNone(remix.find_album("Drones", "Muse"))

    def test_sized(self):
        self.assertEqual(remix.sized("https://lh3.googleusercontent.com/ab=w60-h60-l90-rj", 80), "https://lh3.googleusercontent.com/ab=w80-h80-p-l90-rj")
        self.assertEqual(remix.sized("https://i.ytimg.com/vi/x/a.jpg?a=b", 80), "https://i.ytimg.com/vi/x/a.jpg?a=b")


class Spotify(unittest.TestCase):
    def test_embed(self):
        e = {"name": "L", "trackList": [{"title": "T", "subtitle": "Tyler, The Creator,\u00a0B", "duration": 1000, "entityType": "track"}, {"title": "pod", "entityType": "episode"}]}
        page = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps({"props": {"pageProps": {"state": {"data": {"entity": e}}}}})}</script>'
        name, (t,) = spotify.parse_embed(page)
        self.assertEqual((name, t.artists), ("L", ["Tyler, The Creator", "B"]))
        self.assertIsNone(spotify.parse_embed("<html>"))

    def test_match(self):
        s = spotify.SpTrack("Song - Remastered 2011 (feat. X)", ["Queen"], 200_000)
        good, live = Track("g" * 11, "Song", "Queen", "", 201), Track("l" * 11, "Song (Live)", "Queen", "", 200)
        self.assertEqual(spotify.core(s.title), "Song")
        self.assertIs(spotify.pick(s, [live, Track("o" * 11, "Song", "Other", "", 200), good]), good)
        self.assertIsNone(spotify.pick(s, [Track("d" * 11, "Song", "Queen", "", 300)]))
        self.assertIsNone(spotify.pick(s, []))


class Store(unittest.TestCase):
    def test_playlists(self):
        p = store.Playlists()
        i = p.create("L", [A, B])
        self.assertEqual((p.add(i, [B, C]), p.add("none", [A])), (1, 0))
        p.move(i, 2, 0)
        p.remove(i, A.key)
        self.assertEqual([t.title for t in store.Playlists().tracks(i)], ["c", "b"])
        p.delete(i)
        self.assertIsNone(store.Playlists().get(i))

    def test_history(self):
        h = store.History()
        for t in (A, B, A):
            h.played(t)
        self.assertEqual([t.title for t in store.History().most()], ["a"])
        self.assertEqual({t.title for t in h.recent()}, {"a", "b"})

    def test_broken_file_is_kept_aside(self):
        p = store.DATA / "x.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{oops")
        self.assertEqual(store.read(p, {}), {})
        self.assertTrue(Path(f"{p}.bad").exists())
        p.write_text("[]")
        self.assertEqual(store.read(p, {}), {})


if __name__ == "__main__":
    unittest.main()
