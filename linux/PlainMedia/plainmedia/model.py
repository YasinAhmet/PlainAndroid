"""Plain data shared by every layer. No GTK here."""
from dataclasses import asdict, dataclass, fields
import re
import unicodedata

from .lang import turkish


@dataclass
class Track:
    """[key] is a YouTube video id, or the absolute path of a local file."""
    key: str
    title: str
    artist: str = ""
    album: str = ""
    dur: int = 0
    thumb: str = ""
    artist_id: str = ""
    album_id: str = ""
    genre: str = ""
    no: int = 0  # track number, 1003 = disc 2, song 3 (disc 1 is left out)

    @property
    def local(self):
        return self.key.startswith("/")

    def to_dict(self):
        return {k: v for k, v in asdict(self).items() if v}

    @staticmethod
    def from_dict(d):
        names = {f.name for f in fields(Track)}
        d = {k: v for k, v in d.items() if k in names}
        if not d.get("key"):
            return None
        d.setdefault("title", d["key"])
        return Track(**d)


@dataclass
class Card:
    """An album, artist or playlist. [kind]: "album" / "artist" / "playlist"."""
    kind: str
    id: str
    title: str
    subtitle: str = ""
    thumb: str = ""


def duration(sec):
    if sec <= 0:
        return ""
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


_DUR = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{2})$")


def parse_duration(s):
    m = _DUR.match((s or "").strip())
    return int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3]) if m else 0


def fold(s):
    """Accent- and Turkish-insensitive letters and digits only: "Tanrı" -> "tanri"."""
    s = s.replace("ı", "i").replace("İ", "i").casefold()
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if c.isalnum())


def sort_key(s):
    """Dictionary order that keeps Turkish letters next to their base letters."""
    return unicodedata.normalize("NFKD", s.replace("ı", "i").casefold())


# YouTube Music is read in English (the parser knows those words); its info lines are shown in the app's language
_WORDS = {"Album": "Albüm", "Artist": "Sanatçı", "Playlist": "Liste", "Song": "Şarkı", "songs": "şarkı", "song": "şarkı", "tracks": "parça", "track": "parça",
          "hours": "saat", "hour": "saat", "minutes": "dakika", "minute": "dakika", "views": "görüntüleme", "monthly audience": "aylık dinleyici",
          "subscribers": "abone"}
_COUNT = re.compile(r"(\d[\d.,]*[KMB]? )(" + "|".join(sorted((w for w in _WORDS if w.islower()), key=len, reverse=True)) + r")\b")


def local_words(s):
    """"Album • Tarkan • 12 songs" -> "Albüm • Tarkan • 12 şarkı" when the app is in Turkish."""
    if not turkish():
        return s
    s = " • ".join(_WORDS.get(p, p) if p.istitle() else p for p in s.split(" • "))
    return _COUNT.sub(lambda m: m[1] + _WORDS[m[2]], s)
