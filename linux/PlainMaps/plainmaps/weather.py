"""The week's weather at the guide's waters, for the fishing advice (Weather.kt): Open-Meteo (CC BY 4.0), kept in a file. It is asked for
the waters' own places, always the same ones, never for where the user looks. No window needed."""
from datetime import date, datetime, timedelta, timezone
import json
from math import floor, isnan, nan
import time

from . import geo, net
from .lang import tr
from .store import DATA, read, write

DAYS = 7
ZONE = timezone(timedelta(hours=3))  # Türkiye, all year
AIR = "temperature_2m,precipitation,cloud_cover,wind_speed_10m,wind_direction_10m,wind_gusts_10m,pressure_msl,weather_code"
KEYS = dict(temp="temperature_2m", rain="precipitation", cloud="cloud_cover", wind="wind_speed_10m", dir="wind_direction_10m", gust="wind_gusts_10m", press="pressure_msl", code="weather_code")


def now():
    return datetime.now(ZONE)


def today():
    return now().date()


def numbers(l):
    return [nan if v is None else float(v) for v in l or ()]


def hour(iso):
    h, m = iso.partition("T")[2].split(":")[:2]
    return int(h) + int(m) / 60


class Point:
    """Hour by hour from midnight of [first]; an hour nothing is known about is NaN. [wave] in metres, None inland."""

    def __init__(self, lat, lon, first, rise, set, wave=None, **hours):
        self.lat, self.lon, self.first, self.rise, self.set, self.wave = lat, lon, first, rise, set, wave
        for k in KEYS:
            setattr(self, k, hours[k])

    def day(self, d):
        """The index of a day's midnight, or -1 when the forecast doesn't hold the whole day."""
        n = (d - self.first).days
        return -1 if n < 0 or n * 24 + 24 > len(self.temp) or n >= len(self.rise) or n >= len(self.set) else n * 24


class Data:
    def __init__(self, at, points):
        self.at, self.points = at, points

    def near(self, lat, lon):
        """The forecast for a place: the closest within 40 km."""
        p = min(self.points, key=lambda p: geo.dist(lat, lon, p.lat, p.lon), default=None)
        return p if p and geo.dist(lat, lon, p.lat, p.lon) < 40_000 else None

    @property
    def day(self):
        return datetime.fromtimestamp(self.at, ZONE).date()


def parse(places, air, sea=None, sea_of=()):
    """[places]: the (lat, lon) the answers were asked for, in their order; [sea_of]: which of them [sea] holds."""
    out, listed = [], lambda v: v if isinstance(v, list) else [v]
    air = listed(json.loads(air))
    if len(air) != len(places):
        raise ValueError("another number of places")
    for (la, lo), o in zip(places, air):
        h, d = o["hourly"], o["daily"]
        p = Point(la, lo, date.fromisoformat(h["time"][0][:10]), [hour(t) for t in d["sunrise"]], [hour(t) for t in d["sunset"]], **{k: numbers(h.get(n)) for k, n in KEYS.items()})
        if any(len(getattr(p, k)) != len(p.temp) for k in KEYS):
            raise ValueError("hours are missing")
        out.append(p)
    for i, o in zip(sea_of, listed(json.loads(sea)) if sea else ()):
        w = numbers(o["hourly"].get("wave_height"))
        if any(not isnan(v) for v in w):
            out[i].wave = w
    return out


def places(waters):
    """[(lat, lon, by the sea)], one for the waters of each fifth of a degree."""
    groups = {}
    for w in waters:
        if w.kind != "sea" and w.ids:
            groups.setdefault((floor(w.lat * 5), floor(w.lon * 5), w.kind == "spot"), []).append(w)
    out = []
    for (_, _, coast), l in groups.items():
        la, lo = sum(w.lat for w in l) / len(l), sum(w.lon for w in l) / len(l)
        w = min(l, key=lambda w: geo.dist(w.lat, w.lon, la, lo))
        out.append((w.lat, w.lon, coast))
    return out


# ---- keeping and getting
_kept = None


def _file():
    return DATA / "fishing_weather.json"


def data():
    """What was fetched last, or None."""
    global _kept
    if _kept is None:
        try:
            o = read(_file(), {})
            _kept = Data(o["at"], parse([tuple(p) for p in o["places"]], o["air"], o["sea"], o["sea_of"]))
        except (KeyError, ValueError, TypeError, IndexError, AttributeError):
            return None
    return _kept


def fetch(waters):
    """Fetches now; raises OSError with a message for the user. Not on the main thread."""
    global _kept
    p = places(waters)

    def ask(host, l, what):
        return net.request(f"https://{host}?latitude={','.join(str(q[0]) for q in l)}&longitude={','.join(str(q[1]) for q in l)}&hourly={what}&timezone=Europe%2FIstanbul&forecast_days={DAYS}", timeout=30).decode()
    try:
        air = ask("api.open-meteo.com/v1/forecast", p, AIR + "&daily=sunrise,sunset")
    except (OSError, ValueError):
        raise OSError(tr("The weather service did not answer. Try again later.", "Hava durumu servisi yanıt vermedi. Daha sonra yeniden deneyin.")) from None
    coast = [i for i, q in enumerate(p) if q[2]]
    try:  # without the waves the rest is still good
        sea = ask("marine-api.open-meteo.com/v1/marine", [p[i] for i in coast], "wave_height") if coast else None
        parse([p[i][:2] for i in range(len(p))], air, sea, coast)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        sea = None
    o = {"at": time.time(), "places": [q[:2] for q in p], "sea_of": coast, "air": air, "sea": sea}
    try:
        d = Data(o["at"], parse(o["places"], air, sea, coast))
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        raise OSError(tr("The weather service's answer could not be read.", "Hava durumu servisinin yanıtı okunamadı.")) from None
    write(_file(), o)
    _kept = d
    return d


# ---- in words
def glyph(code):
    return ("☀️" if code == 0 else "🌤️" if code in (1, 2) else "☁️" if code == 3 else "🌫️" if code in (45, 48) else "🌧️" if 51 <= code <= 67 or 80 <= code <= 82 else
            "🌨️" if 71 <= code <= 77 or code in (85, 86) else "⛈️" if 95 <= code <= 99 else "🌡️")


def word(code):
    return (tr("clear", "açık") if code == 0 else tr("partly cloudy", "parçalı bulutlu") if code in (1, 2) else tr("overcast", "kapalı") if code == 3 else tr("fog", "sisli") if code in (45, 48) else
            tr("drizzle", "çisenti") if 51 <= code <= 57 else tr("rain", "yağmurlu") if 61 <= code <= 67 else tr("snow", "karlı") if 71 <= code <= 77 or code in (85, 86) else
            tr("showers", "sağanak") if 80 <= code <= 82 else tr("thunderstorm", "gök gürültülü") if 95 <= code <= 99 else "")


WINDS = (("N", "yıldız (K)"), ("NE", "poyraz (KD)"), ("E", "gündoğusu (D)"), ("SE", "keşişleme (GD)"), ("S", "kıble (G)"), ("SW", "lodos (GB)"), ("W", "günbatısı (B)"), ("NW", "karayel (KB)"))


def wind(dir):
    """The wind's name, by where it blows from."""
    return "" if isnan(dir) else tr(*WINDS[floor(dir / 45 + 0.5) % 8])
