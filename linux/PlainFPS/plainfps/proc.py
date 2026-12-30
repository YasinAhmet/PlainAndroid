"""What /proc and Steam tell about a program. No GTK in here."""
import os
import re

GAME, UNKNOWN, APP = 2, 1, 0
SYSTEM = {"gnome-shell", "mutter-x11-frames", "Xwayland", "kwin_wayland", "kwin_x11", "plasmashell", "steam", "steamwebhelper"}
# Files next to browsers and to programs made from one
BROWSER = ("v8_context_snapshot.bin", "icudtl.dat", "libxul.so", "libcef.so")


def read(pid, what):
    try:
        with open(f"/proc/{pid}/{what}", "rb") as f:
            return f.read()
    except OSError:
        return b""


def alive(pid):
    s = read(pid, "stat")
    return bool(s) and s.rpartition(b")")[2].split()[0] not in (b"Z", b"X")


def steam_name(env):
    app = env.get("SteamAppId") or env.get("SteamGameId") or ""
    if not app.isdigit() or app == "0":
        return ""
    home = os.path.expanduser("~")
    for d in (os.path.dirname(os.path.dirname(env.get("STEAM_COMPAT_INSTALL_PATH", "").rstrip("/"))), home + "/.steam/steam/steamapps",
              home + "/.steam/debian-installation/steamapps", home + "/.local/share/Steam/steamapps"):
        try:
            with open(f"{d}/appmanifest_{app}.acf", encoding="utf-8", errors="replace") as f:
                m = re.search(r'"name"\s+"([^"]+)"', f.read())
            if m:
                return m[1]
        except OSError:
            pass
    return ""


def describe(pid, title=""):
    """(name, rank): GAME for sure, UNKNOWN, or APP: a desktop program that is never picked by itself."""
    env = dict(p.split("=", 1) for p in read(pid, "environ").decode(errors="replace").split("\0") if "=" in p)
    comm = read(pid, "comm").decode(errors="replace").strip()
    if comm in SYSTEM:
        return comm, APP
    name = steam_name(env)
    if name or env.get("SteamAppId", "0") != "0" or "WINEPREFIX" in env or "WINELOADER" in env or env.get("PLAINFPS") == "1":
        return name or title or comm or "?", GAME
    try:
        folder = f"/proc/{pid}/root" + os.path.dirname(os.readlink(f"/proc/{pid}/exe"))
        app = any(os.path.exists(f"{folder}/{f}") for f in BROWSER)
    except OSError:
        app = False
    if app or b"/libgtk-4.so" in read(pid, "maps"):
        return title or comm or "?", APP
    return title or comm or "?", UNKNOWN
