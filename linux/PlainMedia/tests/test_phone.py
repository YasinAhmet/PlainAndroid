"""Offline tests of the sync with the phone: matching, YouTube's names, and a whole sync over TLS on this computer."""
import base64
import http.client
import json
from pathlib import Path
import shutil
import ssl
import time
import unittest
from unittest import mock

from test_core import TMP  # first: it points the data folder to a temporary one

from plainmedia import lead, library, phonesync, store, tags, yt  # noqa: E402
from plainmedia.model import Track  # noqa: E402

V = [c * 11 for c in "VWXYZ"]


def tone(path, sec, title="", artist="", album="", cover=None):
    """A real audio file."""
    from gi.repository import Gst
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tags._run(Gst.parse_launch(f"audiotestsrc num-buffers={sec * 10} samplesperbuffer=800 ! audio/x-raw,rate=8000,channels=1 ! vorbisenc name=e ! oggmux ! filesink location={tags._quote(path)}")
              if not title else _tagged(Gst, path, sec, title, artist, album), 30)
    return path


def _tagged(Gst, path, sec, title, artist, album):
    pipe = Gst.parse_launch(f"audiotestsrc num-buffers={sec * 10} samplesperbuffer=800 ! audio/x-raw,rate=8000,channels=1 ! vorbisenc name=e ! oggmux ! filesink location={tags._quote(path)}")
    e = pipe.get_by_name("e")
    for t, v in ((Gst.TAG_TITLE, title), (Gst.TAG_ARTIST, artist), (Gst.TAG_ALBUM, album)):
        if v:
            e.add_tag_value(Gst.TagMergeMode.REPLACE, t, v)
    return pipe


def song(id_, path, title, artist="", dur=100, vid="", album="", size=1):
    return {"id": id_, "path": path, "title": title, "artist": artist, "dur": dur, "vid": vid, "album": album, "size": size, "k": ""}


class Same(unittest.TestCase):
    def test_find(self):
        f = lead.Finder([("a", V[0], "Du Hast", "Rammstein", 234), ("b", "", "Halo", "Beyoncé", 261), ("c", "", "Halo", "Depeche Mode", 270), ("d", "", "01", "", 50)])
        self.assertEqual(f.find(V[0], "x", "y", 0), "a")
        self.assertEqual(f.find("", "Rammstein - Du Hast (Official Video)", "", 235), "a")
        self.assertEqual(f.find("", "du hast", "RammsteinVEVO", 232), "a")
        self.assertEqual(f.find(V[1], "Halo", "Depeche Mode feat. X", 271), "c")
        for q in (("", "Du Hast", "Rammstein", 260), ("", "Du Hast (Live)", "Rammstein", 234), ("", "Halo", "Someone", 261), ("", "01", "", 50), ("", "Halo", "Beyoncé", 0)):
            self.assertIsNone(f.find(*q), q)

    def test_plan(self):
        here = [Track(V[0], "One", "A", dur=100), Track("/m/two.mp3", "Two", "A", dur=100), Track("/m/three.mp3", "Three", "A", dur=100), Track("/m/dup.mp3", "One", "A", dur=101)]
        phone = [song(1, "Music/1.mp3", "One", "A"), song(2, "Music/x.mp3", "odd", "", 7, size=5), song(3, "Music/3.mp3", "Mine", "B")]
        pairs, lack, _ = phonesync.plan(phone, here, {"music/x.mp3": [5, "/m/two.mp3"]})
        self.assertEqual((pairs, lack), ({1: V[0], 2: "/m/two.mp3"}, ["/m/three.mp3"]))  # the second copy of One is not sent either
        pairs, lack, _ = phonesync.plan(phone, here, {"music/x.mp3": [6, "/m/two.mp3"]})  # another file has that name now
        self.assertEqual((pairs, lack), ({1: V[0]}, ["/m/two.mp3", "/m/three.mp3"]))

    def test_folder(self):
        for path, want in (("Music/LocalMusic/A/B/x.mp3", "LocalMusic/A/B"), ("Music/x.mp3", "."), ("Download/C/x.mp3", "Telefon/C"), ("Music/../../etc/x.mp3", "etc"),
                           ("/etc/x.mp3", "Telefon"), ("Music/.hidden/x.mp3", "hidden"), ("..\\..\\x.mp3", "Telefon")):
            self.assertEqual(str(phonesync.folder(path)), want, path)


class NamesFromYouTube(unittest.TestCase):
    def setUp(self):
        (store.DATA / "song_meta.json").unlink(missing_ok=True)
        self.names = lead.Names()

    def work(self, tracks, hashes=None, answers=None):
        def ask(t):
            a = (answers or {}).get(t.title, ("", ""))
            if isinstance(a, Exception):
                raise a
            return a
        with mock.patch.object(lead, "ask", side_effect=ask) as m:
            return self.names.work_out(tracks, hashes or {}, ), m.call_count

    def test_same_cover_joins_the_album(self):
        known = [Track(V[0], "Links 2 3 4", "Rammstein", "Mutter", 216), Track(V[1], "Other", "Someone", "Else", 200)]
        mine = [Track("/m/sonne.mp3", "Sonne", "rammstein", "", 272), Track("/m/spiel.mp3", "Spieluhr", "Rammstein feat. X", "My rips", 280), Track("/m/no.mp3", "Alone", "Nobody", "Mine", 200)]
        h = {V[0]: 0xFF00, V[1]: 0xF, "/m/sonne.mp3": 0xFF01, "/m/spiel.mp3": 0xFF00, "/m/no.mp3": 0xFF00}
        got, asked = self.work(known + mine, h)
        self.assertEqual(got, {"/m/sonne.mp3": ("Rammstein", "Mutter"), "/m/spiel.mp3": ("Rammstein feat. X", "Mutter")})
        self.assertEqual(asked, 1)  # another artist with the same cover is not guessed

    def test_youtube_names_lead(self):
        mine = [Track("/m/a.mp3", "Aerials", "system of a down", "toxicity (remastered)", 235), Track("/m/b.mp3", "Toxicity", "System Of A Down", "", 219), Track(V[2], "Song", "Ch", "", 100)]
        got, _ = self.work(mine, None, {"Aerials": ("System Of A Down", "Toxicity"), "Toxicity": ("System Of A Down", "Toxicity"), "Song": ("Ch", "Real")})
        self.assertEqual(got, {"/m/a.mp3": ("System Of A Down", "Toxicity"), "/m/b.mp3": ("System Of A Down", "Toxicity"), V[2]: ("Ch", "Real")})
        _, asked = self.work(mine)
        self.assertEqual(asked, 0)  # remembered

    def test_two_alphabets(self):
        found = [Track(V[0], "Знак", "Перемотка", "Дождь", 195)]
        with mock.patch.object(lead.remix, "search", return_value=found), mock.patch.object(lead.remix, "album_of", return_value=""):
            self.assertEqual(lead.ask(Track(V[1], "Знак", "Peremotka", "", 195)), ("Перемотка", "Дождь"))
            self.assertEqual(lead.ask(Track(V[1], "Знак", "Someone", "", 195)), ("", ""))
        ts = [Track(V[1], "Знак", "Peremotka", "", 195), Track(V[2], "Other", "Peremotka", "Album", 100), Track(V[3], "Lone", "Peremotka", "", 90)]
        got, _ = self.work(ts, None, {"Знак": ("Перемотка", "Дождь")})
        self.assertEqual(got, {V[1]: ("Перемотка", "Дождь"), V[2]: ("Перемотка", "Album"), V[3]: ("Перемотка", "")})

    def test_no_connection(self):
        mine = [Track(f"/m/{i}.mp3", f"T{i}x", "A", "Own", 100) for i in range(40)]
        got, asked = self.work(mine, None, {t.title: yt.YtError("net") for t in mine})
        self.assertEqual(got, {})
        self.assertLess(asked, 20)
        self.assertEqual(self.names.asked, {})

    def test_ask(self):
        found = [Track(V[0], "Du Hast", "Rammstein", "Sehnsucht", 235), Track(V[1], "Du Hast (Live)", "Rammstein", "Live aus Berlin", 260)]
        with mock.patch.object(lead.remix, "search", return_value=found), mock.patch.object(lead.remix, "album_of", return_value=""):
            self.assertEqual(lead.ask(Track("/m/x.mp3", "Rammstein - Du hast", "", "", 234)), ("Rammstein", "Sehnsucht"))
            self.assertEqual(lead.ask(Track(V[3], "Du Hast (Official Video)", "Rammstein Official", "", 236)), ("Rammstein", "Sehnsucht"))
            self.assertEqual(lead.ask(Track("/m/x.mp3", "Du hast", "Rammstein", "", 400)), ("", ""))  # another recording
            self.assertEqual(lead.ask(Track("/m/x.mp3", "Du hast", "Someone", "", 234)), ("", ""))

    def test_artist_written_differently(self):
        here = [Track(V[0], "Rondeau", "Henry Purcell, Academy of St. Martin, Neville Marriner", dur=98), Track(V[1], "Дворы", "Ulitsa Vostok", dur=156), Track(V[2], "Знак", "Peremotka", dur=195),
                Track(V[3], "Halo", "Beyoncé", dur=261)]
        phone = [song(1, "a", "Rondeau", "Academy of St Martin", 98), song(2, "b", "Дворы", "SOLITUDINE", 156), song(3, "c", "Знак", "Перемотка - Peremotka", 194), song(4, "d", "Halo", "Someone", 290)]
        self.assertEqual(phonesync.plan(phone, here, {}), ({1: V[0], 3: V[2]}, [V[3]], {2: V[1]}))  # Дворы: maybe


class WholeSync(unittest.TestCase):
    def setUp(self):
        for f in ("phone.json", "song_meta.json", "library.json", "downloads.json"):
            (store.DATA / f).unlink(missing_ok=True)
        self.root = Path(TMP.name) / "sync-music"
        shutil.rmtree(self.root, ignore_errors=True)
        self.root.mkdir()
        self.src = Path(TMP.name) / "sync-phone"
        self.downloads = store.Downloads()
        self.lib = library.Library(self.root, self.downloads)
        self.ps = phonesync.PhoneSync(self.lib, self.downloads, {}, lambda f, *a: f(*a), lambda: None)
        with mock.patch.object(phonesync, "PORT", 0):
            self.ps.start()
        self.assertEqual(self.ps.error, "")
        self.addCleanup(self.ps.close)
        self.key = ""

    def call(self, method, path, body=None, head=None, raw=False):
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        c = http.client.HTTPSConnection("127.0.0.1", self.ps.port, context=ctx, timeout=20)
        self.addCleanup(c.close)
        c.connect()
        fp = phonesync.hashlib.sha256(c.sock.getpeercert(True)).hexdigest()
        self.assertEqual(fp, self.ps.fingerprint)
        c.request(method, path, body if raw else json.dumps(body or {}), {"Authorization": "Bearer " + self.key, **(head or {})})
        r = c.getresponse()
        b = r.read()
        c.close()
        return r.status, b if path.startswith("/song?") and r.status == 200 else json.loads(b)

    def pair(self, code=None):
        nonce = "n" * 32
        k = phonesync.code_key(code or self.ps.code, self.ps.fingerprint)
        st, got = self.call("POST", "/pair", {"nonce": nonce, "name": "Phone", "proof": phonesync.proof(k, "phone", nonce)})
        if st == 200:
            self.assertEqual(got["proof"], phonesync.proof(k, "pc", nonce))
            self.key = got["key"]
        return st

    def test_strangers(self):
        self.assertEqual(self.call("GET", "/hello")[0], 200)
        for m, p in (("POST", "/plan"), ("GET", "/song?k=x"), ("PUT", "/song"), ("POST", "/finish"), ("GET", "/state")):
            self.assertEqual(self.call(m, p)[0], 401, p)
        self.assertEqual(self.pair("AAAAAAAA"), 403)  # no code is shown
        code = self.ps.new_code()
        for _ in range(phonesync.TRIES):
            self.assertEqual(self.pair("AAAAAAAA"), 403)
        self.assertEqual(self.pair(code), 403)  # too many tries: the code is gone
        self.ps.new_code()
        self.assertEqual(self.pair(), 200)
        self.assertEqual(self.call("GET", "/song?k=../../etc/passwd")[0], 404)
        self.ps.forget(self.ps.d["phones"][0]["id"])
        self.assertEqual(self.call("GET", "/state")[0], 401)

    def put(self, path, meta):
        b = Path(path).read_bytes()
        return self.call("PUT", "/song", b, {"X-Song": base64.b64encode(json.dumps(meta).encode()).decode()}, raw=True)

    def sync(self, phone):
        """What the app does. -> (plan, {id: (artist, album)})."""
        def bare():
            return [{k: v for k, v in s.items() if k != "file"} for s in phone]
        st, plan = self.call("POST", "/plan", {"songs": bare()})
        self.assertEqual(st, 200)
        for s in phone:
            if s["id"] in plan["put"]:
                self.assertEqual(self.put(s["file"], {k: v for k, v in s.items() if k != "file"})[0], 200)
        for g in plan["get"]:
            st, b = self.call("GET", "/song?k=" + g["k"])
            f = self.src / g["dir"] / g["name"]
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b)
            self.assertEqual(len(b), g["size"])
            phone.append({**song(100 + len(phone), g["dir"] + g["name"], g["title"], g["artist"], g["dur"], g["vid"], g["album"], g["size"]), "k": g["k"], "file": f})
        self.assertEqual(self.call("POST", "/finish", {"songs": bare()})[0], 200)
        for _ in range(200):
            st, r = self.call("GET", "/state")
            if not r["busy"]:
                break
            time.sleep(0.05)
        self.assertNotIn("error", r)
        return plan, {i: (a, b) for i, a, b in r["names"]}

    def test_both_ways(self):
        self.ps.new_code()
        self.pair()
        both = tone(self.root / "PlainDownload/Rammstein/Mutter/Sonne.ogg", 30, "Sonne", "Rammstein", "Mutter")
        self.downloads.add(Track(V[0], "Sonne", "Rammstein", "Mutter", 30), both)
        tone(self.root / "Mine/Demo.ogg", 25, "Demo", "Me", "Tape")
        p = self.src
        phone = [{**song(1, "Music/PlainDownload/Rammstein/Best/Sonne.ogg", "Sonne", "Rammstein", 30, V[0], "Best"), "file": both},
                 {**song(2, "Music/LocalMusic/Halk/Türkü.ogg", "Türkü", "", 28), "file": tone(p / "a.ogg", 28)},
                 {**song(3, "Music/PlainDownload/Can/List/Yaz.ogg", "Yaz", "Can", 27, V[1], "My playlist"), "file": tone(p / "b.ogg", 27, "Yaz", "Can", "My playlist")},
                 {**song(4, "Download/x/Kış.ogg", "Kış", "Can", 26), "file": tone(p / "c.ogg", 26, "Kış", "Can")}]
        for s in phone:
            s["size"] = Path(s["file"]).stat().st_size
        answers = {"Yaz": ("Can", "Mevsimler"), "Kış": ("Can", "Mevsimler")}
        with mock.patch.object(lead, "ask", side_effect=lambda t: answers.get(t.title, ("", ""))):
            plan, names = self.sync(phone)
            self.assertEqual((plan["put"], [g["name"] for g in plan["get"]], plan["same"]), ([2, 3, 4], ["Demo.ogg"], 1))
            self.assertEqual(names[1], ("Rammstein", "Mutter"))  # YouTube's album, not the phone's
            self.assertEqual((names[3], names[4]), (("Can", "Mevsimler"), ("Can", "Mevsimler")))  # one album now, on both sides
            have = {t.title: t for t, _ in self.lib.scan()}
            self.assertEqual(set(have), {"Sonne", "Demo", "Türkü", "Yaz", "Kış"})
            self.assertEqual((have["Yaz"].key, have["Yaz"].album, have["Kış"].album), (V[1], "Mevsimler", "Mevsimler"))
            self.assertTrue((self.root / "LocalMusic/Halk/Türkü.ogg").exists())
            self.assertTrue((self.root / "Telefon/x/Kış.ogg").exists())
            self.assertEqual((self.root / "Telefon/x/Kış.ogg").read_bytes(), phone[3]["file"].read_bytes())
            again, _ = self.sync(phone)  # nothing is copied twice
            self.assertEqual((again["put"], again["get"], again["same"]), ([], [], 5))
            (self.root / "LocalMusic/Halk/Türkü.ogg").unlink()  # gone on one side: it comes back, nothing is deleted
            back, _ = self.sync(phone)
            self.assertEqual((back["put"], back["get"]), ([2], []))
        self.assertEqual(list(self.root.glob(".*")), [])

    def test_the_sound_decides(self):
        def tune(path, notes):
            from gi.repository import Gst
            path.parent.mkdir(parents=True, exist_ok=True)
            raw = path.with_suffix(".raw")
            raw.write_bytes(b"".join(int((9000 if i % 2 else -9000) * v).to_bytes(2, "little", signed=True) for v in notes for i in range(2000)))
            tags._run(Gst.parse_launch(f"filesrc location={tags._quote(raw)} ! rawaudioparse format=pcm pcm-format=s16le sample-rate=8000 num-channels=1 ! audioconvert ! vorbisenc ! oggmux ! filesink location={tags._quote(path)}"), 30)
            raw.unlink()
            return path
        import random
        r = random.Random(4)
        one, two = [r.random() for _ in range(120)], [r.random() for _ in range(120)]
        self.ps.new_code()
        self.pair()
        for i, (title, notes) in enumerate((("Дворы", one), ("Halo", one))):
            self.downloads.add(Track(V[i], title, "Band", "Disc", 30), tune(self.root / f"PlainDownload/Band/{title}.ogg", notes))
        phone = [{**song(1, "Music/x/a.ogg", "Дворы", "Uploader", 30), "file": tune(self.src / "1.ogg", [0, 0, *one])},  # starts half a second later
                 {**song(2, "Music/x/b.ogg", "Halo", "Someone else", 30), "file": tune(self.src / "2.ogg", two)}]
        for s in phone:
            s["size"] = Path(s["file"]).stat().st_size
        bare = {"songs": [{k: v for k, v in s.items() if k != "file"} for s in phone]}
        plan = self.call("POST", "/plan", bare)[1]
        self.assertEqual((plan["put"], plan["get"], plan["check"]), ([1, 2], [], 2))
        same = [self.put(s["file"], b)[1]["same"] for s, b in zip(phone, bare["songs"])]
        self.assertEqual(same, [True, False])
        plan = self.call("POST", "/plan", {**bare, "again": True})[1]
        self.assertEqual((plan["put"], [g["title"] for g in plan["get"]], plan["check"], plan["same"]), ([], ["Halo"], 0, 2))
        self.assertEqual(len(self.lib.scan()), 3)

    def test_bad_uploads(self):
        self.ps.new_code()
        self.pair()
        f = tone(self.src / "b.ogg", 1)
        self.assertEqual(self.put(f, song(1, "Music/x.sh", "x"))[0], 400)
        self.assertEqual(self.put(f, {"id": 1})[0], 400)
        st, r = self.put(f, song(1, "Music/../../../../tmp/evil.ogg", "x", vid="../../../../x"))
        self.assertEqual(st, 200)
        self.assertTrue(r["k"].startswith(str(self.root) + "/"))
        st, r2 = self.put(f, song(2, "Music/tmp/evil.ogg", "x"))  # never over an existing file
        self.assertNotEqual(r["k"], r2["k"])


if __name__ == "__main__":
    unittest.main()
