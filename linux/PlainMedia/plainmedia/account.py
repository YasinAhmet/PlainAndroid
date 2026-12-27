"""The optional YouTube account, for members-only videos and for copying subscriptions: a port of Account.kt and Auth.kt.

The user signs in on Google's own page (signin.py) or imports a cookies.txt they exported themselves; the app never looks into a browser. Only YouTube's sign-in cookies are kept, in a
file only this user can read, and they are sent to www.youtube.com alone, for exactly the requests in this file. Everything else in the app
is anonymous and has no way to attach them. Cookie values never appear in a message or a log.
"""
from email.utils import parsedate_to_datetime
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import helper, web, yt
from .lang import tr
from .store import CACHE, DATA, read

PATH = DATA / "account.json"
NAMES = {"SID", "HSID", "SSID", "APISID", "SAPISID", "LOGIN_INFO", "SIDCC", "__Secure-1PSID", "__Secure-3PSID", "__Secure-1PAPISID", "__Secure-3PAPISID",
         "__Secure-1PSIDTS", "__Secure-3PSIDTS", "__Secure-1PSIDCC", "__Secure-3PSIDCC"}
TV = {"key": "tv_account", "name": "TVHTML5", "id": 7, "version": "5.20260707",  # yt-dlp 'tv'
      "ua": "Mozilla/5.0 (SMART-TV; Linux; Tizen 2.4.0) AppleWebKit/538.1 (KHTML, like Gecko) Version/2.4.0 TV Safari/538.1",
      "device": {"deviceMake": "Samsung", "deviceModel": "UKS9800", "osName": "Tizen", "osVersion": "2.4.0"}}


class SignedOut(yt.YtError):
    pass


# ---- cookies ----

def _domain(d):
    return d.strip().lower().removeprefix(".")


def parse_cookies(text, now=None):
    """Netscape cookies.txt -> ({name: [value, expires]}, lines dropped). Only YouTube's sign-in cookies are kept."""
    now, out, dropped = now or time.time(), {}, 0
    for line in text.splitlines():
        line = line.removeprefix("#HttpOnly_")
        if not line.strip() or line.startswith("#"):
            continue
        f = line.split("\t")
        try:
            exp = int(float(f[4]))
            ok = _domain(f[0]) == "youtube.com" and f[5].strip() in NAMES and 0 < len(f[6].strip()) < 4096 and not 0 < exp < now
        except (IndexError, ValueError):
            ok = False
        if ok:
            out[f[5].strip()] = [f[6].strip(), exp]
        else:
            dropped += 1
    return out, dropped


def signed_in(jar):
    return "LOGIN_INFO" in jar and any(n in jar for n in ("SAPISID", "__Secure-3PAPISID", "__Secure-1PAPISID"))


def auth_header(jar, ts):
    """What the website sends: SAPISIDHASH <ts>_<sha1("ts SAPISID origin")>, once per SAPISID variant."""
    out = []
    for scheme, v in (("SAPISIDHASH", jar.get("SAPISID") or jar.get("__Secure-3PAPISID")), ("SAPISID1PHASH", jar.get("__Secure-1PAPISID")),
                      ("SAPISID3PHASH", jar.get("__Secure-3PAPISID"))):
        if v:
            out.append(f"{scheme} {ts}_{hashlib.sha1(f'{ts} {v[0]} {yt.HOST}'.encode()).hexdigest()}")
    return " ".join(out)


def apply_set_cookie(jar, headers, now):
    """YouTube renews a few of the cookies as it goes. True when [jar] changed."""
    changed = False
    for h in headers:
        parts = [p.strip() for p in h.split(";")]
        name, _, value = parts[0].partition("=")
        attrs = {k.lower(): v for k, _, v in (p.partition("=") for p in parts[1:])}
        if name not in NAMES or _domain(attrs.get("domain", "youtube.com")) != "youtube.com":
            continue
        exp = 0
        try:
            exp = int(now + int(attrs["max-age"])) if "max-age" in attrs else int(parsedate_to_datetime(attrs["expires"].replace("-", " ")).timestamp()) if "expires" in attrs else 0
        except (ValueError, TypeError):
            pass
        value = value.strip('"')
        if not value or 0 < exp <= now:
            changed = jar.pop(name, None) is not None or changed
        elif jar.get(name) != [value, exp]:
            jar[name] = [value, exp]
            changed = True
    return changed


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None  # a redirect could carry the cookies elsewhere


class Account:
    def __init__(self):
        self.lock = threading.RLock()  # syncing goes on in the background while a page asks for something
        self.signs = 0                 # goes up with every sign-in and sign-out: an answer that was on its way changes nothing after it
        self.reload()
        self.opener = urllib.request.build_opener(_NoRedirect)
        self.player = None  # (player id, its script, when)

    def reload(self):
        with self.lock:
            d = read(PATH, {})
            self.jar, self.name, self.expired = d.get("cookies", {}), d.get("name", ""), d.get("expired", False)

    @property
    def usable(self):
        return signed_in(self.jar)

    def _save(self):
        PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump({"cookies": self.jar, "name": self.name, "expired": self.expired}, f)
        os.replace(tmp, PATH)

    def _update(self, signs, **new):
        """Saves what an answer changed, unless the user signed out or in again meanwhile."""
        with self.lock:
            if signs == self.signs and PATH.exists():
                for k, v in new.items():
                    setattr(self, k, v)
                self._save()

    def _sign_in(self, jar):
        with self.lock:
            self.signs += 1
            self.jar, self.name, self.expired = jar, "", False
            self._save()

    def sign_in(self):
        """Worker thread: Google's page in a window. -> True, or False when Google refuses to be used in an app. Raises when cancelled."""
        r = helper.run({"do": "signin"}, 1800)
        if r.get("refused"):
            return False
        jar = {n: [v, int(exp)] for n, v, exp in r["cookies"] if n in NAMES and 0 < len(v) < 4096 and ";" not in v}
        if not signed_in(jar):
            raise RuntimeError(tr("Google's page gave no YouTube sign-in", "Google sayfası YouTube oturumu vermedi"))
        self._sign_in(jar)
        return True

    def load_file(self, path):
        """-> lines dropped. Raises when there is no YouTube sign-in in the file."""
        with open(path, "rb") as f:
            jar, dropped = parse_cookies(f.read(4 << 20).decode("utf-8", "replace"))
        if not signed_in(jar):
            raise RuntimeError(tr("There is no YouTube sign-in in this file. Export cookies.txt while signed in to youtube.com.",
                                  "Bu dosyada YouTube oturumu yok. cookies.txt'yi youtube.com'da oturum açıkken dışa aktar."))
        self._sign_in(jar)
        return dropped

    def sign_out(self):
        with self.lock:
            self.signs += 1
            self.jar, self.name, self.expired = {}, "", False
            PATH.unlink(missing_ok=True)

    def _post(self, endpoint, client, body):
        """The only place the cookies are sent from."""
        with self.lock:
            self.reload()  # the video window, a process of its own, may have renewed them
            jar, signs = self.jar, self.signs
        if not signed_in(jar):
            raise SignedOut(tr("Not signed in", "Oturum açık değil"))
        url, now = f"{yt.HOST}/youtubei/v1/{endpoint}?prettyPrint=false", int(time.time())
        ctx = {"clientName": client["name"], "clientVersion": client["version"], "userAgent": client["ua"], "hl": "en", "timeZone": "UTC", "utcOffsetMinutes": 0, **client["device"]}
        req = urllib.request.Request(url, json.dumps({"context": {"client": ctx}, **body}).encode(), {
            "Content-Type": "application/json", "User-Agent": client["ua"], "Origin": yt.HOST, "X-Origin": yt.HOST, "X-Goog-AuthUser": "0",
            "X-YouTube-Client-Name": str(client["id"]), "X-YouTube-Client-Version": client["version"], "Authorization": auth_header(jar, now),
            "Cookie": "; ".join(f"{n}={v}" for n, (v, exp) in jar.items() if not 0 < exp <= now)})
        try:
            with self.opener.open(req, timeout=25) as r:
                heads, o = r.headers.get_all("Set-Cookie") or [], json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                self._expire(signs)
            raise yt.YtError(f"HTTP {e.code}") from None
        except (OSError, ValueError) as e:
            raise yt.YtError(tr(f"Network error: {type(e).__name__}", f"Ağ hatası: {type(e).__name__}")) from None
        if apply_set_cookie(jar, heads, now):
            self._update(signs, jar=jar)
        if web.dig(o, "responseContext", "mainAppWebResponseContext", "loggedOut"):
            self._expire(signs)
        return o

    def _expire(self, signs):
        self._update(signs, expired=True)
        raise SignedOut(tr("YouTube ended the sign-in: sign in again", "YouTube oturumu sonlandırdı: yeniden oturum aç"))

    # ---- what the user can do ----

    WEB = {"name": "WEB", "id": 1, "version": web.VERSION, "ua": web.UA, "device": {}}

    def check(self):
        """-> the account's name."""
        signs = self.signs
        o = self._post("account/account_menu", self.WEB, {})
        h = next((v for k, v in web._each(o, 24) if k == "activeAccountHeaderRenderer"), None)
        if not h:
            self._expire(signs)
        name = web.text(h.get("accountName")) or "YouTube"
        self._update(signs, name=name, expired=False)
        return name

    def _all(self, id_, want, progress=lambda n: None, limit=5000):
        """Every row of a page -> (items, whole). Not whole: YouTube stopped answering early, so what is missing may still be there."""
        out, o = {}, self._post("browse", self.WEB, {"browseId": id_})
        while True:
            items, token = web.page(o)
            fresh = {i.id: i for i in items if want(i) and i.id not in out}
            if not out and not fresh and web.alert(o):
                raise yt.YtError(web.alert(o))
            out.update(fresh)
            progress(len(out))
            if not token or not fresh or len(out) >= limit:
                return list(out.values()), not token
            o = self._post("browse", self.WEB, {"continuation": token})

    def subscriptions(self, progress=lambda n: None):
        """-> ([(channel id, title)], whole)."""
        items, whole = self._all("FEchannels", lambda i: i.kind == "channel", progress)
        return [(i.id, i.title) for i in items], whole

    def playlists(self):
        """-> [(id, name, count)]: liked, watch later, then the user's own and saved ones."""
        own = {"LL": tr("Liked videos", "Beğenilen videolar"), "WL": tr("Watch later", "Daha sonra izle")}
        items, _ = self._all("FEplaylist_aggregation", lambda i: i.kind == "playlist" and not i.id.startswith("RD"))
        counts = {i.id: i.count for i in items}
        return [(k, v, counts.get(k, "")) for k, v in own.items()] + [(i.id, i.title, i.count) for i in items if i.id not in own]

    def playlist(self, id_, progress=lambda n: None):
        """The videos of a playlist, private ones too -> ([Track], whole)."""
        items, whole = self._all("VL" + id_, lambda i: i.is_video, progress)
        return [i.track for i in items], whole

    def unsubscribe(self, channel_id):
        o = self._post("subscription/unsubscribe", self.WEB, {"channelIds": [channel_id]})
        if "error" in o:
            raise yt.YtError(o["error"].get("message") or "error")

    def members_videos(self, channel_id):
        """A channel's members-only uploads -> (items, token)."""
        o = self._post("browse", self.WEB, {"browseId": "VLUUMO" + channel_id[2:]})
        items, token = web.page(o)
        for i in items:
            i.members = True
        return items, token

    # ---- playing members-only videos: the TV client needs YouTube's own player script for its links ----

    def _script(self):
        if self.player and time.time() - self.player[2] < 6 * 3600:
            return self.player[:2]
        m = re.search(r"player.{0,4}/([0-9a-fA-F]{8})", yt.get(yt.HOST + "/iframe_api", TV["ua"]).decode())
        if not m:
            raise yt.YtError(tr("Couldn't find YouTube's player version", "YouTube oynatıcı sürümü bulunamadı"))
        f = CACHE / "player" / f"{m[1]}.js"
        if not f.exists():
            js = yt.get(f"{yt.HOST}/s/player/{m[1]}/tv-player-ias.vflset/tv-player-ias.js", TV["ua"])
            f.parent.mkdir(parents=True, exist_ok=True)
            for old in f.parent.glob("*.js"):
                old.unlink()
            f.write_bytes(js)
        self.player = (m[1], f.read_text(encoding="utf-8"), time.time())
        return self.player[:2]

    def info(self, vid):
        """yt.Info of a members-only video (hooks["members"])."""
        if not self.usable:
            raise yt.YtError(tr("Members-only video: needs your YouTube account (Settings → YouTube account)", "Üyelere özel video: YouTube hesabın gerekli (Ayarlar → YouTube hesabı)"), members=True)
        js = self._script()[1]
        sts = re.search(r"(?:signatureTimestamp|sts)\s*:\s*(\d{5})", js)
        if not sts:
            raise yt.YtError(tr("Couldn't read YouTube's player version", "YouTube oynatıcı sürümü okunamadı"))
        o = self._post("player", TV, {"videoId": vid, "contentCheckOk": True, "racyCheckOk": True, "playbackContext": {"contentPlaybackContext": {
            "html5Preference": "HTML5_PREF_WANTS", "signatureTimestamp": int(sts[1])}}})
        if web.dig(o, "playabilityStatus", "status") == "OK":
            solve(o, js)
        elif yt.classify("", web.dig(o, "playabilityStatus", "reason") or "").members:
            raise yt.YtError(tr("Your account can't play this video (not a member of the channel?)", "Hesabın bu videoyu oynatamıyor (kanala üye değil misin?)"), members=True)
        return yt.parse_info(o, TV, vid)


# ---- YouTube's link puzzles, solved by yt-dlp's ejs (ejs/, Unlicense) in a separate process without network ----

def _query(s):
    return dict(urllib.parse.parse_qsl(s, keep_blank_values=True))


def challenges(o):
    """-> ("s" values, "n" values) of the answer's stream links."""
    sig, n = {}, {}
    for f in web.dig(o, "streamingData", "adaptiveFormats") or []:
        c = _query(f.get("signatureCipher") or "")
        if c.get("s"):
            sig[c["s"]] = 1
        v = _query(urllib.parse.urlsplit(f.get("url") or c.get("url") or "").query).get("n")
        if v:
            n[v] = 1
    return list(sig), list(n)


def rewrite(o, sig, n):
    """Puts the solved values into the links; formats without a solution are dropped (they would be refused or crawl)."""
    keep = []
    for f in web.dig(o, "streamingData", "adaptiveFormats") or []:
        url = f.get("url")
        if not url:
            c = _query(f.pop("signatureCipher", ""))
            if c.get("s") not in sig or not c.get("url"):
                continue
            url = c["url"] + ("&" if "?" in c["url"] else "?") + c.get("sp", "signature") + "=" + urllib.parse.quote(sig[c["s"]], safe="")
        v = _query(urllib.parse.urlsplit(url).query).get("n")
        if v:
            if v not in n:
                continue
            url = re.sub(r"([?&])n=[^&]*", lambda m: m[1] + "n=" + urllib.parse.quote(n[v], safe=""), url)
        f["url"] = url
        keep.append(f)
    if "streamingData" in o:
        o["streamingData"]["adaptiveFormats"] = keep


def solve_values(js, sig, n):
    here = Path(__file__).parent / "ejs"
    reqs = [{"type": t, "challenges": c} for t, c in (("sig", sig), ("n", n)) if c]
    job = json.dumps({"type": "player", "player": js, "requests": reqs, "output_preprocessed": False})
    script = (here / "yt.solver.lib.min.js").read_text() + "\n;Object.assign(globalThis, lib);\n" + (here / "yt.solver.core.min.js").read_text() + f"\n;JSON.stringify(jsc({job}));"
    r = json.loads(helper.run({"do": "js", "script": script}, 90))
    if r.get("type") != "result":
        raise yt.YtError(tr("Couldn't solve YouTube's link", "YouTube bağlantısı çözülemedi"))
    out = {"sig": {}, "n": {}}
    for q, a in zip(reqs, r["responses"]):
        if a.get("type") == "result":
            out[q["type"]] = a.get("data") or {}
    return out["sig"], out["n"]


def solve(o, js):
    sig, n = challenges(o)
    if sig or n:
        rewrite(o, *solve_values(js, sig, n))
