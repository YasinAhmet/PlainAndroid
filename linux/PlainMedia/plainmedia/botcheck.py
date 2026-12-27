"""The answer to YouTube's "confirm you're not a bot": a port of BotCheck.kt.

YouTube's own page opens in a window (helper.py); the user does what it asks and presses Done. Only the page's anonymous visitor
cookies are kept, for 30 days, and sent to the player request alone. Nothing is solved or hidden, and signing in is blocked there.
"""
import json
import time

from .lang import tr
from .store import DATA, read, write

PATH = DATA / "botcheck.json"
ANON = {"VISITOR_INFO1_LIVE", "VISITOR_PRIVACY_METADATA", "YSC", "GOOGLE_ABUSE_EXEMPTION", "__Secure-ROLLOUT_TOKEN", "PREF", "SOCS", "CONSENT"}
MAX_AGE = 30 * 86400


class BotCheck:
    def __init__(self):
        self.d = read(PATH, {})
        self.video = None  # met on this one: the page opens it

    def current(self):
        """(visitor id, cookie header) for the player request, or None."""
        self.d = read(PATH, {})
        if self.d and time.time() - self.d.get("at", 0) < MAX_AGE:
            return self.d.get("v"), "; ".join(f"{n}={v}" for n, v in self.d.get("c", []))
        return None

    def met(self, vid):
        """[vid] was refused although a pass was sent: it is stale. None = an answer worked again."""
        self.video = vid
        if vid:
            self.forget()

    def save(self, r):
        self.d = {"v": r.get("v") or "", "c": [[n, v] for n, v in r.get("c", []) if n in ANON and 0 < len(v) < 4096 and ";" not in v], "at": int(time.time())}
        write(PATH, self.d)
        self.video = None

    def forget(self):
        self.d = {}
        PATH.unlink(missing_ok=True)


READ = "JSON.stringify({v:(window.ytcfg&&ytcfg.get&&ytcfg.get('VISITOR_DATA'))||'', t:((document.body||{}).innerText||'').slice(0,4000)})"


def show(video, make_view):
    """Inside the helper process: the window. -> {"result": {"v", "c"}} or {"error"}."""
    v, Gtk, WebKit = make_view()
    from urllib.parse import urlsplit
    from gi.repository import GLib
    loop, out, seen = GLib.MainLoop(), {"error": tr("Cancelled", "Vazgeçildi")}, {"v": ""}
    note = Gtk.Label(label=tr("Do what YouTube's page asks, then press Done", "YouTube sayfasının istediğini yap, sonra Tamam'a bas"), hexpand=True, wrap=True, xalign=0, margin_start=8)
    ok = Gtk.Button(label=tr("Done", "Tamam"), css_classes=["suggested-action"])
    bar = Gtk.Box(spacing=8, margin_top=8, margin_bottom=8, margin_start=8, margin_end=8)
    bar.append(note)
    bar.append(ok)
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    b.append(bar)
    b.append(v)
    w = Gtk.Window(child=b, default_width=900, default_height=720, title="YouTube")

    def policy(_v, d, kind):
        if kind != WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            return False
        u = urlsplit(d.get_navigation_action().get_request().get_uri())
        h = u.hostname or ""
        if h in ("accounts.google.com", "myaccount.google.com") or u.path.startswith(("/signin", "/ServiceLogin")):
            note.set_label(tr("YouTube lifts this check only for signed-in users here; this page stays anonymous. It usually goes away by itself after a while, or on another network.",
                              "YouTube bu kontrolü burada yalnızca oturum açanlara kaldırıyor; bu sayfa anonim kalır. Genellikle bir süre sonra ya da başka bir ağda kendiliğinden geçer."))
            d.ignore()
            return True
        if u.scheme != "about" and not (u.scheme == "https" and any(h == x or h.endswith("." + x) for x in ("youtube.com", "google.com", "google.com.tr"))):
            d.ignore()
            return True
        return False

    def read_(then=lambda: None):
        def got(_v, r):
            try:
                seen["v"] = json.loads(v.evaluate_javascript_finish(r).to_string()).get("v") or seen["v"]
            except (GLib.Error, ValueError):
                pass
            then()
        v.evaluate_javascript(READ, -1, None, None, None, got)

    def done(*_):
        def cookies(m, r):
            try:
                cs = [(c.get_name(), c.get_value()) for c in m.get_cookies_finish(r)]
            except GLib.Error:
                cs = []
            out.clear()
            out["result"] = {"v": seen["v"], "c": [c for c in cs if c[0] in ANON]}
            loop.quit()
        read_(lambda: v.get_network_session().get_cookie_manager().get_cookies("https://www.youtube.com/", None, cookies))
    ok.connect("clicked", done)
    w.connect("close-request", lambda *_: loop.quit())
    v.connect("decide-policy", policy)
    v.connect("load-changed", lambda _v, e: e == WebKit.LoadEvent.FINISHED and read_())
    v.load_uri(f"https://www.youtube.com/watch?v={video}" if video else "https://www.youtube.com/")
    w.present()
    loop.run()
    return out
