"""Settings, saved routes and search packs: small JSON files written atomically. Also where everything lives on disk."""
import json
import os
from pathlib import Path
import threading


def _dir(env, default):
    return Path(os.environ.get(env) or Path.home() / default) / "plainmaps"


DATA = _dir("XDG_DATA_HOME", ".local/share")
CACHE = _dir("XDG_CACHE_HOME", ".cache")
_HERE = Path(__file__).resolve().parent


def shared(name):
    """A file of shared/maps, the data both apps have: next to the installed code, else in the repository. It may not be there."""
    p = _HERE / "data" / name
    return p if p.exists() else _HERE.parents[2] / "shared/maps" / name


CITIES, PACKS, PLANS, TRACKS = DATA / "cities", DATA / "packs", DATA / "plans", DATA / "tracks"

DEFAULTS = {"lang": "system", "theme": "system", "mode": "map", "layer": "TOPO", "land": True, "offline": False,
            "view": [28.98, 41.03, 11.0], "width": 1180, "height": 760, "maximized": False,
            "web_width": 1.0, "web_alpha": 1.0, "rail_width": 1.0, "line_width": 1.0, "cache_mb": 500, "snap": True,
            "favs": [], "searches": None, "near": 400, "plugins": ["cameras"], "cameras": True, "details": True, "hidden": [],
            "dolmus": True, "skip": [], "margin": "normal", "rides": 4, "fishing": False, "weather": True, "places": True}


def read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, type(default)) else default
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        try:  # unreadable: kept aside instead of being overwritten by the next save
            os.replace(path, f"{path}.bad")
        except OSError:
            pass
        return default


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


class Settings:
    def __init__(self, path=None):
        self.path = path or DATA / "settings.json"
        saved = read(self.path, {})
        # a value of another kind (edited by hand, damaged) falls back to the default
        self.d = {k: saved[k] if k in saved and (v is None or isinstance(saved[k], (int, float) if isinstance(v, float) else type(v))) else v
                  for k, v in DEFAULTS.items()}

    def __getitem__(self, k):
        return self.d[k]

    def __setitem__(self, k, v):
        if self.d.get(k) != v:
            self.d[k] = v
            self.save()

    def save(self):
        try:
            write(self.path, self.d)
        except OSError:  # a full disk must not take the map down
            pass
