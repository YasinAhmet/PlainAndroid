"""The user's own places: a name, a note, an icon and a colour for any point of the map. One JSON file; the same form is exported and
imported, and is that of the Android app: {"plainmaps_places": 1, "places": [{id, name, note, icon, color, lat, lon, ref, at}]}."""
from math import isfinite
import json
import time
import uuid

from . import geo, store
from .text import norm

# id: (English, Turkish, its colour unless another is chosen, its drawing in a box of 24 × 24)
ICONS = {
    "star": ("Star", "Yıldız", 0xF5A623, "M12 17.27 18.18 21 16.54 13.97 22 9.24 14.81 8.63 12 2 9.19 8.63 2 9.24 7.46 13.97 5.82 21z"),
    "heart": ("Favourite", "Favori", 0xE8437A, "M12 21.35 10.55 20.03C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3 9.24 3 10.91 3.81 12 5.09 13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5 22 12.28 18.6 15.36 13.45 20.04z"),
    "home": ("Home", "Ev", 0x3D8BFD, "M10 20V14H14V20H19V12H22L12 3 2 12H5V20z"),
    "work": ("Work", "İş", 0x8D6E63, "M20 7H16V5L14 3H10L8 5V7H4L2 9V18L4 20H20L22 18V9zM14 7H10V5H14z"),
    "food": ("Food", "Yemek", 0xF4622E, "M11 9H9V2H7V9H5V2H3V9C3 11.12 4.66 12.84 6.75 12.97V22H9.25V12.97C11.34 12.84 13 11.12 13 9V2H11zM16 6V14H18.5V22H21V2C18.24 2 16 4.24 16 6z"),
    "coffee": ("Café", "Kafe", 0xA1662F, "M20 3H4V13C4 15.21 5.79 17 8 17H14C16.21 17 18 15.21 18 13V10H20C21.11 10 22 9.1 22 8V5C22 3.89 21.11 3 20 3zM20 8H18V5H20zM4 19H18V21H4z"),
    "fish": ("Fishing", "Balık", 0x1BA39C, "M2 12C5 7 9.5 5.8 13.5 7.2 15.4 7.9 16.8 9 17.8 10.2L22 6.5V17.5L17.8 13.8C16.8 15 15.4 16.1 13.5 16.8 9.5 18.2 5 17 2 12zM7 9.7A1.3 1.3 0 1 0 7 12.3 1.3 1.3 0 1 0 7 9.7z"),
    "tent": ("Camp", "Kamp", 0x43A047, "M12 3 1.5 20.5H9.2L12 14.5 14.8 20.5H22.5z"),
    "camera": ("View, photo", "Manzara, fotoğraf", 0x7E57C2, "M9 3 7.2 5H4L2 7V18L4 20H20L22 18V7L20 5H16.8L15 3zM12 17.5A5 5 0 1 1 12 7.5 5 5 0 1 1 12 17.5zM12 15.5A3 3 0 1 0 12 9.5 3 3 0 1 0 12 15.5z"),
    "shop": ("Shopping", "Alışveriş", 0x00A3C4, "M16 7A4 4 0 0 0 8 7H4V20L6 22H18L20 20V7zM12 5A2 2 0 0 1 14 7H10A2 2 0 0 1 12 5z"),
    "flag": ("Flag", "Bayrak", 0xD93A3A, "M14.4 6 14 4H5V21H7V14H12.6L13 16H20V6z"),
    "warn": ("Careful", "Dikkat", 0xF2B705, "M1 21H23L12 2zM13 18H11V16H13zM13 14H11V10H13z"),
}
COLORS = (0xF5A623, 0xF2B705, 0xF4622E, 0xD93A3A, 0xE8437A, 0x7E57C2, 0x3D8BFD, 0x00A3C4, 0x1BA39C, 0x43A047, 0x8D6E63, 0x607D8B)
NEAR = 15  # metres: a saved place is the same as what is this close


def _clean(d):
    """A place from a file as one of ours, or None."""
    try:
        la, lo = float(d["lat"]), float(d["lon"])
        color = str(d.get("color") or "")
        ok = isfinite(la) and isfinite(lo) and abs(la) <= 85 and abs(lo) <= 180
        icon = d.get("icon") if d.get("icon") in ICONS else "star"
        try:
            color = f"#{int(color.lstrip('#')[-6:], 16):06X}"
        except ValueError:
            color = f"#{ICONS[icon][2]:06X}"
        return {"id": str(d.get("id") or uuid.uuid4().hex), "name": str(d.get("name") or ""), "note": str(d.get("note") or ""), "icon": icon, "color": color,
                "lat": round(la, 6), "lon": round(lo, 6), "ref": str(d.get("ref") or ""), "at": int(d.get("at") or 0)} if ok else None
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return None


def color(p):
    return int(p["color"][1:], 16)


class Places:
    def __init__(self, path=None):
        self.path = path or store.DATA / "places.json"
        self.all = [p for d in store.read(self.path, []) if (p := _clean(d))]

    def save(self):
        store.write(self.path, self.all)

    def put(self, **kw):
        """Adds a place, or changes the one with this id."""
        old = self.get(kw.get("id"))
        p = _clean({**(old or {}), **kw, "at": int(time.time() * 1000)})
        if not p:
            return None
        self.all = [p if x is old else x for x in self.all] if old else [p, *self.all]
        self.save()
        return p

    def remove(self, id):
        self.all = [p for p in self.all if p["id"] != id]
        self.save()

    def get(self, id):
        return next((p for p in self.all if p["id"] == id), None)

    def near(self, lat, lon, ref=""):
        """The one saved for this stop or place, or for this very point."""
        if ref and (p := next((p for p in self.all if p["ref"] == ref and geo.dist(lat, lon, p["lat"], p["lon"]) < 100), None)):
            return p
        d, p = min(((geo.dist(lat, lon, p["lat"], p["lon"]), p) for p in self.all), key=lambda x: x[0], default=(NEAR, None))
        return p if d < NEAR else None

    def find(self, text):
        """Those whose name or note has words beginning with all of these."""
        words = norm(text).split()
        return [p for p in self.all if all(f" {w}" in f" {norm(p['name'] + ' ' + p['note'])}" for w in words)]

    def dump(self):
        return json.dumps({"plainmaps_places": 1, "places": self.all}, ensure_ascii=False, indent=1)

    def merge(self, text):
        """Takes over the places of an exported file; of the same place the one changed last stays. How many came in."""
        d = json.loads(text)
        l = d.get("places") if isinstance(d, dict) and "plainmaps_places" in d else None
        if not isinstance(l, list):
            raise ValueError("not a file of saved places")
        by, n = {p["id"]: p for p in self.all}, 0
        for p in filter(None, map(_clean, l)):
            if p["id"] not in by or p["at"] > by[p["id"]]["at"]:
                by[p["id"]] = p
                n += 1
        if n:
            self.all = list(by.values())
            self.save()
        return n
