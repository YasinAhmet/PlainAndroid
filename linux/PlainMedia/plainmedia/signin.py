"""Signing in to YouTube on Google's own page, in a window of the helper process: a port of SignInActivity.kt.

HARD RULE: this is WebKitGTK exactly as it comes. The user agent is not changed and nothing hides or disguises it. Google may answer
"This browser or app may not be secure": that is a security control, so we stop there and point to the cookies.txt route.

The password is typed into Google's page and never read. Once YouTube is signed in, only its own sign-in cookies (account.NAMES) are handed
to the app, through a pipe. The page's session lives in memory alone and is gone when the window closes.
"""
import json
from urllib.parse import quote, urlsplit

from .account import NAMES, signed_in
from .lang import tr

REFUSED_URL = ("/signin/rejected", "deniedsigninrejected", "disallowed_useragent", "signin/v2/rejected")
REFUSED_TEXT = ("browser or app may not be secure", "disallowed_useragent", "tarayıcı veya uygulama güvenli olmayabilir")


def start_url(hl):
    after = f"https://www.youtube.com/signin?action_handle_signin=true&app=desktop&hl={hl}&next=" + quote("https://www.youtube.com/", safe="")
    return f"https://accounts.google.com/ServiceLogin?service=youtube&passive=true&hl={hl}&continue=" + quote(after, safe="")


def refused(url, text=""):
    return any(x in url.lower() for x in REFUSED_URL) or any(x in text.lower() for x in REFUSED_TEXT)


def on_youtube(url):
    u = urlsplit(url or "")
    return u.scheme == "https" and (u.hostname == "youtube.com" or (u.hostname or "").endswith(".youtube.com"))


def show():
    """Inside the helper process: the window. -> {"result": {"cookies": [[name, value, expires]]} or {"refused": True}} or {"error"}."""
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import GLib, Gtk, Pango, WebKit
    Gtk.init()
    v = WebKit.WebView(network_session=WebKit.NetworkSession.new_ephemeral(), hexpand=True, vexpand=True)
    v.set_is_muted(True)
    loop, out = GLib.MainLoop(), {"error": tr("Sign-in cancelled", "Oturum açma iptal edildi")}
    # which site the page really is: the user types a password here
    site = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.START, css_classes=["heading"])
    note = Gtk.Label(label=tr("Your password goes to Google only. The app keeps YouTube's sign-in cookies, nothing else.",
                              "Parolan yalnızca Google'a gider. Uygulama yalnızca YouTube'un oturum çerezlerini saklar."), xalign=0, wrap=True, css_classes=["dim-label"])
    bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=8, margin_bottom=8, margin_start=12, margin_end=12)
    bar.append(site)
    bar.append(note)
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    b.append(bar)
    b.append(v)
    w = Gtk.Window(child=b, default_width=560, default_height=760, title=tr("Sign in to YouTube", "YouTube'da oturum aç"))

    def finish(**r):
        out.clear()
        out.update(r)
        loop.quit()

    def cookies(m, r):
        try:
            got = [(c.get_name(), c.get_value(), c.get_expires()) for c in m.get_cookies_finish(r)]
        except GLib.Error:
            return
        jar = {n: [val, int(exp.to_unix()) if exp else 0] for n, val, exp in got if n in NAMES}
        if signed_in(jar):
            finish(result={"cookies": [[n, *x] for n, x in jar.items()]})

    def page_text(_v, r):
        try:
            text = json.loads(v.evaluate_javascript_finish(r).to_string())
        except (GLib.Error, ValueError):
            return
        if refused(v.get_uri() or "", text):
            finish(result={"refused": True})

    def look(*_):
        """Google's pages change without loading anew, so this runs on every new address too."""
        url = v.get_uri() or ""
        site.set_label(urlsplit(url).hostname or "")
        if refused(url):
            finish(result={"refused": True})
        elif on_youtube(url):
            v.get_network_session().get_cookie_manager().get_cookies("https://www.youtube.com/", None, cookies)
        elif urlsplit(url).hostname == "accounts.google.com":  # read-only: looks for the refusal
            v.evaluate_javascript("JSON.stringify(((document.body||{}).innerText||'').slice(0,4000))", -1, None, None, None, page_text)

    def policy(_v, d, kind):
        if kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION and urlsplit(d.get_navigation_action().get_request().get_uri()).scheme not in ("https", "about"):
            d.ignore()  # work and school accounts may sign in on a site of their own, but never without https
            return True
        return False
    v.connect("decide-policy", policy)
    v.connect("notify::uri", lambda *_: (look(), GLib.timeout_add(1000, lambda: look() and False)))
    v.connect("load-changed", lambda _v, e: e in (WebKit.LoadEvent.COMMITTED, WebKit.LoadEvent.FINISHED) and look())
    w.connect("close-request", lambda *_: loop.quit())
    v.load_uri(start_url(tr("en", "tr")))
    w.present()
    loop.run()
    return out
