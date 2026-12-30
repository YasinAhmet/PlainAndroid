"""Songs of the phone and of this computer, brought together over the home network. Nothing is ever deleted or replaced on either side.

The phone (Plain Media for Android, Music > menu > Sync with the computer) starts a sync and does the asking; this is the small server it
talks to, and it decides (lead.py): which songs are the same, what each side lacks, and the artist and album names, where YouTube leads.

Safety: off until the user switches it on. TLS with a certificate made here; the phone keeps its fingerprint. Pairing: this computer shows
a code of 8 letters for ten minutes, the phone types it, and both prove that they know it, bound to the certificate, without sending it.
After that only the phone's own key (kept here as a hash) opens anything but /hello and /pair. File names from the phone are never paths.
"""
import base64
import hashlib
import hmac
import http.server
import json
import mimetypes
import os
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess
import threading
import time
from urllib.parse import parse_qs, urlsplit

from . import lead, tags, tidy
from .lang import tr
from .library import EXT, sanitize, target
from .model import Track
from .remix import video_thumb
from .store import DATA, read, write

PORT = 47801
CALL, ANSWER = b"PLAIN-SYNC?1", b"PLAIN-SYNC!"  # the phone's question to the whole network, and our answer with JSON after it
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LIFE, TRIES = 600, 5
ROUNDS = 200_000  # PBKDF2, so that a recorded pairing can't be tried out
MAX_JSON, MAX_SONG = 32 << 20, 2 << 30
ALIKE = 0.9  # tags.alike of two copies of one recording is above it
OTHER = "Telefon"  # songs from outside the phone's Music folder


def proof(key, who, nonce):
    return hmac.new(key, f"{who}|{nonce}".encode(), "sha256").hexdigest()


def code_key(code, fingerprint):
    return hashlib.pbkdf2_hmac("sha256", code.encode(), bytes.fromhex(fingerprint), ROUNDS)


def folder(path):
    """Where a song of the phone goes below the Music folder, from its path there: "Music/A/B/x.mp3" -> A/B, "Download/C/x.mp3" -> Telefon/C."""
    parts = [sanitize(p) for p in path.replace("\\", "/").split("/")[:-1]]
    parts = [p for p in parts if p]
    return Path(*(parts[1:] if parts[:1] == ["Music"] else [OTHER, *parts[1:]]))


def free_name(d, name):
    """A path in [d] that no file has yet."""
    stem, ext = os.path.splitext(name)
    stem, n = sanitize(stem) or "Untitled", 1
    while True:
        p = d / (f"{stem}{ext}" if n == 1 else f"{stem} ({n}){ext}")
        if not p.exists():
            return p
        n += 1


def mark(key):
    """What a song of this computer is called on the wire."""
    return hashlib.sha256(key.encode()).hexdigest()[:24]


def plan(phone, here, links):
    """-> ({phone song's id: key here}, [keys the phone lacks], {phone song's id: key here that may be the same song: its sound decides}).
    [phone]: the phone's list (dicts), [here]: [Track], [links]: {phone path, lower case: [size there, key here]} from earlier syncs."""
    keys, marks = {t.key for t in here}, {mark(t.key): t.key for t in here}
    find = lead.Finder([(t.key, "" if t.local else t.key, t.title, t.artist, t.dur) for t in here])
    pairs = {}
    for s in phone:
        size, k = links.get(s["path"].lower(), (0, None))
        # a file that is there but no song to the library (too short, damaged) is not sent again and again either
        k = k if k and size == s["size"] and (k in keys or k.startswith("/") and os.path.exists(k)) else marks.get(s["k"]) or find.find(s["vid"], s["title"], s["artist"], s["dur"])
        if k:
            pairs[s["id"]] = k
    there = lead.Finder([(s["id"], s["vid"], s["title"], s["artist"], s["dur"]) for s in phone])
    have = set(pairs.values())
    lack = [t for t in here if t.key not in have and there.find("" if t.local else t.key, t.title, t.artist, t.dur) is None]
    maybe = {}
    for id_, key, sure in lead.twins([(s["id"], s["title"], s["artist"], s["dur"]) for s in phone if s["id"] not in pairs], [(t.key, t.title, t.artist, t.dur) for t in lack]):
        (pairs if sure else maybe)[id_] = key
    gone = {*pairs.values(), *maybe.values()}
    return pairs, [t.key for t in lack if t.key not in gone], maybe


def songs_of(body):
    """The phone's list, checked: a damaged entry is left out."""
    out = []
    for s in body.get("songs") or []:
        try:
            out.append({"id": int(s["id"]), "path": str(s["path"]), "size": int(s.get("size") or 0), "title": str(s.get("title") or ""), "artist": str(s.get("artist") or ""),
                        "album": str(s.get("album") or ""), "dur": round(float(s.get("dur") or 0)), "vid": str(s.get("vid") or ""), "k": str(s.get("k") or "")})
        except (KeyError, TypeError, ValueError):
            continue
    return out


class PhoneSync:
    """[post](fn, *args) runs something on the main thread; [changed]() is called there after songs arrived or got new names."""

    def __init__(self, library, downloads, settings, post, changed):
        self.library, self.downloads, self.settings, self.post, self.changed = library, downloads, settings, post, changed
        self.path = DATA / "phone.json"
        self.d = {"phones": [], **read(self.path, {})}  # phones: [{id, name, key: sha256, last, sent, got, links}]
        self.names = library.names = lead.Names()
        self.lock = threading.RLock()
        self.server = self.udp = None
        self.fingerprint, self.port, self.error = "", PORT, ""
        self.code, self.code_until, self.tries, self.key = "", 0, 0, b""
        self.text, self.busy, self.seen = "", False, 0
        self.listeners = []
        self.offer = {}    # what /song may hand out: {k: path}
        self.maybe = {}    # phone song's path -> the key here it may be a copy of
        self.result = {}   # phone id -> the answer of /state
        self.stopping = False

    # ---- state for the page ----

    def _tell(self):
        for f in list(self.listeners):
            f()

    def _say(self, text, busy=True):
        self.text, self.busy, self.seen = text, busy, time.time()
        self.post(self._tell)

    @property
    def active(self):
        """A phone is in the middle of a sync."""
        return self.busy and time.time() - self.seen < 120

    def _save(self):
        with self.lock:
            write(self.path, self.d)

    @property
    def address(self):
        """For typing it on the phone, when the network does not let it look around."""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.0.2.1", 9))  # sends nothing: only asks which address would be used
                return s.getsockname()[0] + ("" if self.port == PORT else f":{self.port}")
        except OSError:
            return ""

    def forget(self, id_):
        with self.lock:
            self.d["phones"] = [p for p in self.d["phones"] if p["id"] != id_]
        self._save()
        self._tell()

    def moved(self, paths):
        """{old: new}: files the library tools moved."""
        self.names.moved(paths)
        with self.lock:
            for p in self.d["phones"]:
                p["links"] = {a: [n, paths.get(b, b)] for a, (n, b) in p["links"].items() if paths.get(b, b)}
        self._save()

    # ---- on and off ----

    def _certificate(self):
        cert, key = DATA / "phone_cert.pem", DATA / "phone_key.pem"
        if not cert.exists() or not key.exists():
            DATA.mkdir(parents=True, exist_ok=True)
            old = os.umask(0o077)
            try:
                subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "7300", "-subj", "/CN=Plain Media",
                                "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True, timeout=60)
            finally:
                os.umask(old)
        self.fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        return cert, key

    def start(self):
        if self.server:
            return
        self.error = ""
        try:
            cert, key = self._certificate()
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(cert, key)
            try:
                self.server = Server(("", PORT), ctx, self)
            except OSError:  # taken: the answer to the phone's call names the port
                self.server = Server(("", 0), ctx, self)
            self.port = self.server.server_address[1]
            self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.udp.bind(("", PORT))
        except (OSError, subprocess.SubprocessError, ssl.SSLError) as e:
            self.error = str(e)
            self.stop()
            return
        threading.Thread(target=self.server.serve_forever, daemon=True, name="phone").start()
        threading.Thread(target=self._answer, args=(self.udp,), daemon=True, name="phone-find").start()

    def stop(self):
        server, udp, self.server, self.udp, self.code = self.server, self.udp, None, None, ""
        if udp:
            try:
                udp.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            udp.close()
        if server:
            threading.Thread(target=lambda: (server.shutdown(), server.server_close()), daemon=True).start()

    def close(self):
        self.stopping = True
        self.stop()

    def _answer(self, udp):
        """Phones that look for this computer."""
        while self.udp is udp:
            try:
                data, who = udp.recvfrom(64)
                if data == CALL:
                    udp.sendto(ANSWER + json.dumps({"name": socket.gethostname(), "port": self.port, "fp": self.fingerprint}).encode(), who)
            except OSError:
                if self.udp is udp:
                    time.sleep(0.5)

    # ---- pairing ----

    def new_code(self):
        self.code = "".join(secrets.choice(LETTERS) for _ in range(8))
        self.code_until, self.tries, self.key = time.time() + CODE_LIFE, 0, code_key(self.code, self.fingerprint)
        self._tell()
        return self.code

    @property
    def shown_code(self):
        return f"{self.code[:4]}-{self.code[4:]}" if self.code and time.time() < self.code_until else ""

    def pair(self, body):
        """The phone knows the code -> its own key and our proof; else None."""
        nonce, name = str(body.get("nonce") or ""), (sanitize(str(body.get("name") or "")) or "Android")[:60]
        with self.lock:
            if not self.shown_code or len(nonce) < 16:
                return None
            self.tries += 1
            if not hmac.compare_digest(proof(self.key, "phone", nonce), str(body.get("proof") or "")):
                if self.tries >= TRIES:
                    self.code = ""  # a new one has to be made here
                self.post(self._tell)
                return None
            token, answer = secrets.token_hex(32), proof(self.key, "pc", nonce)
            self.d["phones"] = [p for p in self.d["phones"] if p["name"] != name]
            self.d["phones"].append({"id": secrets.token_hex(6), "name": name, "key": hashlib.sha256(token.encode()).hexdigest(), "last": 0, "sent": 0, "got": 0, "links": {}})
            self.code = ""
        self._save()
        self._say(tr(f"{name} is connected", f"{name} bağlandı"), False)
        return {"key": token, "proof": answer}

    def phone(self, token):
        h = hashlib.sha256((token or "").encode()).hexdigest()
        return next((p for p in self.d["phones"] if hmac.compare_digest(p["key"], h)), None)

    # ---- a sync ----

    def _path(self, t):
        return t.key if t.local else self.downloads.file(t.key)

    def make_plan(self, p, body):
        """What each side lacks."""
        self._say(tr(f"Comparing with {p['name']}…", f"{p['name']} ile karşılaştırılıyor…"))
        phone, here = songs_of(body), [t for t, _ in self.library.scan()]
        pairs, lack, maybe = plan(phone, here, p["links"])
        by, get = {t.key: t for t in here}, []
        with self.lock:
            self.offer, self.maybe = {}, {s["path"].lower(): maybe[s["id"]] for s in phone if s["id"] in maybe}
            for key in lack:
                t, path = by[key], self._path(by[key])
                if not path or tidy.not_music(tidy.File(path, os.path.relpath(path, self.library.root), 0, t)):
                    continue
                k = mark(key)
                self.offer[k] = path
                rel = os.path.relpath(os.path.dirname(path), self.library.root)
                get.append({"k": k, "dir": "Music/" + ("" if rel == "." else rel + "/"), "name": os.path.basename(path), "size": os.path.getsize(path), "vid": "" if t.local else t.key,
                            "title": t.title, "artist": t.artist, "album": t.album, "dur": t.dur, "mime": mimetypes.guess_type(path)[0] or "audio/mpeg"})
            if not body.get("again"):
                p["sent"] = p["got"] = 0
        put = [s["id"] for s in phone if s["id"] in maybe] + [s["id"] for s in phone if s["id"] not in pairs and s["id"] not in maybe]
        return {"get": get, "put": put, "same": len(pairs), "check": len(maybe)}  # check: ask for the plan again after sending

    def receive(self, p, meta, body, size):
        """A song the phone has and this computer lacks. [body]: a file object of [size] bytes."""
        s = songs_of({"songs": [meta]})
        if not s:
            raise ValueError("song")
        s = s[0]
        name = os.path.basename(s["path"].replace("\\", "/"))
        ext = os.path.splitext(name)[1].lower()
        if ext not in EXT or not 0 < size <= MAX_SONG:
            raise ValueError(tr("not a song file", "şarkı dosyası değil"))
        root = Path(self.library.root)
        root.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(root).free < size + (200 << 20):
            raise ValueError(tr("not enough space on the computer", "bilgisayarda yer yok"))
        part = root / f".{secrets.token_hex(8)}.part"
        try:
            left = size
            with open(part, "wb") as f:
                while left:
                    b = body.read(min(left, 1 << 20))
                    if not b:
                        raise ConnectionError("cut short")
                    f.write(b)
                    left -= len(b)
            at = int(meta.get("at") or 0) or int(time.time())
            os.utime(part, (at, at))
            twin = self.maybe.pop(s["path"].lower(), None)
            if twin:
                t = next((t for t, _ in self.library.scan() if t.key == twin), None)
                have = t and self._path(t)
                if have and tags.alike(str(part), str(have)) >= ALIKE:  # the same recording under another artist's name
                    with self.lock:
                        p["links"][s["path"].lower()] = [s["size"], twin]
                    self._save()
                    return twin
            vid = s["vid"] if len(s["vid"]) == 11 and "/" not in s["vid"] else ""
            with self.lock:  # two songs with one title must not get one name
                if vid and self.downloads.file(vid):
                    return vid
                t = Track(vid, s["title"] or Path(name).stem, s["artist"], "", s["dur"])
                dest = target(root, Track(vid, t.title, t.artist, s["album"]), ext[1:]) if vid else free_name(root / folder(s["path"]), name[:-len(ext)] + ext)
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.replace(part, dest)
                if vid:  # stays the YouTube song it is on the phone: known in search, lists and history
                    t.thumb = (tags.read(str(dest)) or {}).get("thumb") or video_thumb(vid)
                    self.downloads.add(t, dest, at=at)
                    if s["album"]:
                        self.downloads.d[vid]["guess"] = s["album"]  # maybe only a playlist's name: YouTube is asked first
                key = vid or str(dest)
                p["links"][s["path"].lower()] = [s["size"], key]
                p["got"] += 1
        finally:
            part.unlink(missing_ok=True)
        self._save()  # a sync that is cut off goes on from here
        self._say(tr(f"From {p['name']}: {s['title']}", f"{p['name']} → bilgisayar: {s['title']}"))
        return key

    def finish(self, p, body):
        """Everything is on both sides: work out the names in the background; the phone asks /state for them."""
        self.result[p["id"]] = {"busy": True, "done": 0, "of": 0}
        threading.Thread(target=self._finish, args=(p, songs_of(body)), daemon=True, name="phone-names").start()

    def _finish(self, p, phone):
        try:
            def progress(n, of):
                self.result[p["id"]] = {"busy": True, "done": n, "of": of}
                self._say(tr(f"Artists and albums from YouTube: {n}/{of}", f"Sanatçı ve albümler YouTube'dan: {n}/{of}"))
            self.fix_names(progress)
            here = {t.key: t for t, _ in self.library.scan()}
            pairs, _, _ = plan(phone, list(here.values()), p["links"])
            with self.lock:
                p["links"] = {s["path"].lower(): [s["size"], pairs[s["id"]]] for s in phone if s["id"] in pairs}
                p["last"] = int(time.time())
            self._save()
            self.result[p["id"]] = {"busy": False, "names": [[i, here[k].artist, here[k].album] for i, k in pairs.items() if k in here and (here[k].artist or here[k].album)]}
            self._say(tr(f"Synced: {p['got']} songs came, {p['sent']} went", f"Eşitlendi: {p['got']} şarkı geldi, {p['sent']} şarkı gitti"), False)
        except Exception as e:  # reported on both sides
            self.result[p["id"]] = {"busy": False, "error": str(e) or type(e).__name__}
            self._say(str(e) or type(e).__name__, False)
        self.post(self.changed)

    def fix_names(self, progress=lambda n, of: None):
        """YouTube's artist and album names for every song here. -> how many are listed differently now."""
        ts = [t for t, _ in self.library.scan(own=True)]

        def picture(t):
            f = self._path(t)
            return f and (tags.read(f) or {}).get("thumb")
        new = self.names.work_out(ts, tidy.cover_hashes(ts, picture), progress, lambda: self.stopping)
        was = {t.key: (t.artist, t.album) for t, _ in self.library.scan()}
        self.names.songs.update({k: list(v) for k, v in new.items() if k.startswith("/")})
        self.names.save()
        saved = {k: v for k, v in new.items() if not k.startswith("/")}
        for k, e in list(self.downloads.d.items()):
            if e.get("guess") and k not in saved:
                saved[k] = (e["t"].get("artist", ""), e["guess"])
        if saved:
            self.downloads.rename(saved)
        return sum(was.get(t.key) != (t.artist, t.album) for t, _ in self.library.scan())


class Upload:
    """What a request still has to send."""

    def __init__(self, f, size):
        self.f, self.left = f, size

    def read(self, n):
        b = self.f.read(min(n, self.left))
        self.left -= len(b)
        return b

    def drain(self):
        """A phone reads the answer only after it sent everything."""
        while self.left > 0 and self.read(1 << 20):
            pass


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, at, ctx, sync):
        self.ctx, self.sync = ctx, sync
        super().__init__(at, Handler)

    def get_request(self):
        s, who = super().get_request()
        s.settimeout(60)
        return self.ctx.wrap_socket(s, server_side=True, do_handshake_on_connect=False), who  # the handshake happens in the request's thread

    def handle_error(self, request, client_address):
        pass  # a phone that went away


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def _json(self, code, value):
        b = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _no(self, code, text=""):
        self.close_connection = True  # what the phone still wanted to send is not read
        self._json(code, {"error": text})

    def _size(self):
        try:
            return int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return -1

    def _body(self):
        n = self._size()
        if not 0 <= n <= MAX_JSON:
            raise ValueError("size")
        v = json.loads(self.rfile.read(n) or b"{}")
        if not isinstance(v, dict):
            raise ValueError("json")
        return v

    def _handle(self, method):
        sync, url = self.server.sync, urlsplit(self.path)
        try:
            if (method, url.path) == ("GET", "/hello"):
                return self._json(200, {"app": "plainmedia", "v": 1, "name": socket.gethostname()})
            if (method, url.path) == ("POST", "/pair"):
                got = sync.pair(self._body())
                return self._json(200, got) if got else self._no(403, "code")
            p = sync.phone((self.headers.get("Authorization") or "").removeprefix("Bearer "))
            if not p:
                return self._no(401, "pair")
            sync.seen = time.time()
            if (method, url.path) == ("POST", "/plan"):
                return self._json(200, sync.make_plan(p, self._body()))
            if (method, url.path) == ("GET", "/song"):
                return self._song(p, (parse_qs(url.query).get("k") or [""])[0])
            if (method, url.path) == ("PUT", "/song"):
                meta = json.loads(base64.b64decode(self.headers.get("X-Song") or ""))
                body = Upload(self.rfile, self._size() if self._size() <= MAX_SONG else 0)
                twin = sync.maybe.get(str(meta.get("path")).lower())
                try:
                    k = sync.receive(p, meta, body, self._size())
                    return self._json(200, {"k": k, "same": k == twin})
                except (ValueError, OSError):
                    body.drain()
                    raise
            if (method, url.path) == ("POST", "/finish"):
                sync.finish(p, self._body())
                return self._json(200, {})
            if (method, url.path) == ("GET", "/state"):
                return self._json(200, sync.result.get(p["id"]) or {"busy": False, "error": "none"})
            self._no(404)
        except (ValueError, TypeError, AttributeError) as e:
            self._no(400, str(e))
        except ConnectionError:
            self.close_connection = True
        except OSError as e:
            self._no(500, e.strerror or str(e))

    def _song(self, p, k):
        sync = self.server.sync
        path = sync.offer.get(k)
        try:
            f = open(path or "", "rb")
        except OSError:
            return self._no(404)
        with f:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(os.fstat(f.fileno()).st_size))
            self.end_headers()
            shutil.copyfileobj(f, self.wfile, 1 << 18)
        p["sent"] += 1
        sync._say(tr(f"To {p['name']}: {Path(path).stem}", f"Bilgisayar → {p['name']}: {Path(path).stem}"))

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")
