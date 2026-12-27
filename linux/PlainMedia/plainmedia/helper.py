"""Work that needs a web engine, done in a process of its own so that the player stays small: `python -m plainmedia.helper`.

One JSON job on stdin, one JSON answer on stdout, then it exits:
  {"do": "read", "url", "script", "timeout", "height"}  a PUBLIC page (open.spotify.com) read by one of our scripts: no account, no token,
                                              nothing kept (an ephemeral session), nothing sent but the page's own requests
  {"do": "js", "script"}                      run a script without any page or network and return its text (members-only videos)
  {"do": "botcheck", "video"}                 YouTube's own page, shown to the user; see botcheck.py
  {"do": "signin"}                            Google's sign-in page, shown to the user; see signin.py
"""
import json
import os
import re
import subprocess
import sys
import threading

from .lang import tr


class Cancelled(Exception):
    pass


def child_env():
    """So that a second Python finds this package wherever the app was started from."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, (here, os.environ.get("PYTHONPATH"))))}


def run(job, timeout=150, stop=None):
    """Called by the app (worker threads): the helper's answer. [stop]: a threading.Event that ends it early."""
    p = subprocess.Popen([sys.executable, "-P", "-m", "plainmedia.helper"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=child_env())
    end = threading.Timer(timeout, p.kill)
    end.start()
    if stop:
        def watch():
            while p.poll() is None:
                if stop.wait(0.5):
                    p.kill()
        threading.Thread(target=watch, daemon=True).start()
    try:
        out, _ = p.communicate(json.dumps(job))
    finally:
        end.cancel()
    if stop and stop.is_set():
        raise Cancelled
    try:
        r = json.loads(out)
    except ValueError:
        raise RuntimeError(tr("The page couldn't be read (is gir1.2-webkit-6.0 installed?)", "Sayfa okunamadı (gir1.2-webkit-6.0 kurulu mu?)") if not out else out[:200]) from None
    if "error" in r:
        raise RuntimeError(r["error"])
    return r["result"]


# ---- inside the helper process ----

def _js(job):
    import gi
    gi.require_version("JavaScriptCore", "6.0")
    from gi.repository import JavaScriptCore
    c = JavaScriptCore.Context()
    v = c.evaluate(job["script"], -1)
    e = c.get_exception()
    return {"error": e.get_message()} if e else {"result": v.to_string()}


def _view():
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Gtk, WebKit
    Gtk.init()
    v = WebKit.WebView(network_session=WebKit.NetworkSession.new_ephemeral(), hexpand=True, vexpand=True)
    v.get_settings().set_hardware_acceleration_policy(WebKit.HardwareAccelerationPolicy.NEVER)
    v.get_settings().set_enable_webgl(False)
    v.set_is_muted(True)
    return v, Gtk, WebKit


def _read(job):
    v, Gtk, WebKit = _view()
    from gi.repository import Gdk, GLib
    out, loop = {}, GLib.MainLoop()
    tall = job.get("height", 900)
    v.set_size_request(1100, tall)  # the desktop layout: phones get a cut-down page
    w = Gtk.Window(child=v, default_width=1100, default_height=tall, title="Plain Media")
    # the page draws its lists only on screen: the view gets a size and is mapped, but its window never is, so nothing shows
    w.realize()
    r = Gdk.Rectangle()
    r.width, r.height = 1100, tall
    v.measure(Gtk.Orientation.HORIZONTAL, -1)
    v.measure(Gtk.Orientation.VERTICAL, r.width)
    v.size_allocate(r, -1)
    v.map()

    def policy(_v, d, kind):
        if kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            u = d.get_navigation_action().get_request().get_uri()
            if not re.match(r"https://([\w-]+\.)*spotify\.com/|about:blank", u):
                d.ignore()
                return True
        return False

    def got(_v, r):
        try:
            s = v.evaluate_javascript_finish(r).to_string()
        except GLib.Error:
            s = ""
        if s and s != "undefined":
            out["result"] = s
            loop.quit()
        else:
            GLib.timeout_add(500, poll)

    def poll():
        v.evaluate_javascript("window.__plainOut||''", -1, None, None, None, got)
        return GLib.SOURCE_REMOVE
    begun = []

    def load(_v, ev):
        if ev == WebKit.LoadEvent.FINISHED and not begun:
            begun.append(1)
            v.evaluate_javascript(job["script"], -1, None, None, None, None)
            poll()
    v.connect("decide-policy", policy)
    v.connect("load-changed", load)
    v.connect("load-failed", lambda _v, _e, _u, e: begun or (out.__setitem__("error", e.message), loop.quit()) and False)
    v.load_uri(job["url"])
    GLib.timeout_add_seconds(job.get("timeout", 120), loop.quit)
    loop.run()
    return out or {"error": tr("Spotify's page didn't load (check the connection)", "Spotify sayfası yüklenmedi (bağlantıyı kontrol et)")}


def main():
    from . import lang, store
    job = json.load(sys.stdin)
    lang.init(store.read(store.DATA / "settings.json", {}).get("lang", "system"))
    try:
        if job["do"] == "botcheck":
            from . import botcheck
            r = botcheck.show(job.get("video"), _view)
        elif job["do"] == "signin":
            from . import signin
            r = signin.show()
        else:
            r = (_js if job["do"] == "js" else _read)(job)
    except Exception as e:
        r = {"error": str(e) or type(e).__name__}
    print(json.dumps(r), flush=True)
    import os
    os._exit(0)  # WebKit's own processes end with ours


if __name__ == "__main__":
    main()
