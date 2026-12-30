"""More places: shops, restaurants, clinics and the like from Overture Maps (Meta, Foursquare, Microsoft and others; open data).
OpenStreetMap stays first: what it has already is left out, and these are drawn only when zoomed in closely. A sync adds them
by itself; python3 -m plainmaps.overture istanbul adds them to a city that is already here, output as in sync.py.

Reading the files needs pyarrow (install.sh sees to it). Without it, or without an answer, a city simply has fewer places."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
import os
import re
import shutil
import sqlite3
import sys
import unicodedata

from . import cities, geo, lang, native, net, osm
from .db import MORE_ID as ID0, decode_box
from .lang import tr
from .store import CITIES, Settings
from .text import norm

BUCKET = "overturemaps-us-west-2"
LVL = 3  # their map cells: the grid of level 2, apart from it so that they cost nothing until they are drawn
SURE = 0.7  # Overture's own confidence, 0…1
_COLS = ("names.primary", "basic_category", "taxonomy.hierarchy", "confidence", "operating_status", "addresses", "phones", "websites", "sources", "bbox")

_GROUP = {"food_and_drink": osm.FOOD, "shopping": osm.SHOP, "health_care": osm.HEALTH, "lodging": osm.LODGING, "education": osm.EDUCATION,
          "arts_and_entertainment": osm.CULTURE, "cultural_and_historic": osm.CULTURE, "sports_and_recreation": osm.LEISURE,
          "travel_and_transportation": osm.TRANSPORT, "community_and_government": osm.PUBLIC, "geographic_entities": osm.LEISURE}
_CAT = {**dict.fromkeys("food_and_beverage_store convenience_store superstore farmers_market market".split(), osm.GROCERY),
        **dict.fromkeys("pharmacy_and_drug_store animal_hospital".split(), osm.HEALTH), **dict.fromkeys("atm bank_or_credit_union".split(), osm.MONEY),
        **dict.fromkeys("muslim_place_of_worship christian_place_of_worship jewish_place_of_worship place_of_worship religious_landmark religious_organization".split(), osm.WORSHIP)}
_LABEL = {"pharmacy_and_drug_store": "Pharmacy", "bank_or_credit_union": "Bank", "fast_food_restaurant": "Fast food", "gas_station": "Fuel", "muslim_place_of_worship": "Place of worship",
          "taxi_or_ride_share_service": "Taxi", "movie_theater": "Cinema", "theatre_venue": "Theatre", "dental_clinic": "Dentist", "college_university": "University"}
_SERVICE = {"services_and_business", "lifestyle_services", None}  # worth keeping only with an address
_STREET = re.compile(r"\d|\b(sok|sk|cad|cd|caddesi|sokak|bulvar\w*|blv|yolu|mah|mh|mahallesi|meydan\w*|avm|plaza|san|han|carsi\w*)\b")

# Overture's categories in Turkish
TR = {"Real estate service": "Emlakçı", "Event or party service": "Etkinlik / organizasyon", "Professional service": "Profesyonel hizmet",
      "Manufacturer": "Üretici", "Corporate or business office": "Şirket / ofis", "Home service": "Ev hizmetleri",
      "Financial service": "Finans / sigorta", "Printing service": "Matbaa", "Building or construction service": "İnşaat",
      "B2b service": "Kurumsal hizmet", "Technical service": "Teknik servis", "Media service": "Medya", "Storage facility": "Depo",
      "Attorney or law firm": "Avukat", "Rental service": "Kiralama", "B2b transportation and storage service": "Nakliye / lojistik",
      "Design service": "Tasarım", "Condominium": "Konut sitesi", "Supplier or distributor": "Tedarikçi", "Shipping or delivery service": "Kargo",
      "B2b industrial and machine service": "Sanayi / makine", "Housing or property service": "Konut hizmeti", "Legal service": "Hukuk",
      "Farm": "Çiftlik", "Laundry service": "Kuru temizleme", "Senior living facility": "Huzurevi", "Wholesaler": "Toptancı",
      "Elementary school": "İlkokul", "Specialty school": "Kurs", "Place of learning": "Eğitim yeri", "Education": "Eğitim", "Preschool": "Anaokulu",
      "High school": "Lise", "Campus building": "Kampüs binası", "Middle school": "Ortaokul", "Educational service": "Eğitim hizmeti",
      "Research institute": "Araştırma enstitüsü", "Tutoring service": "Özel ders", "Fashion and apparel store": "Giyim mağazası",
      "Hardware home and garden store": "Ev / yapı / bahçe mağazası", "Food and beverage store": "Gıda mağazası", "Electronics store": "Elektronik",
      "Auto dealer": "Oto galeri", "Vehicle dealer": "Araç satışı", "Shopping": "Alışveriş", "Flowers and gifts store": "Çiçek / hediye",
      "Second hand store": "İkinci el", "Vehicle parts store": "Yedek parça", "Personal care and beauty store": "Kozmetik",
      "Shopping mall": "Alışveriş merkezi", "Books music and video store": "Kitap / müzik", "Arts crafts and hobby store": "Hobi",
      "Sporting goods store": "Spor malzemeleri", "Department store": "Mağaza", "Convenience store": "Bakkal",
      "Animal and pet store": "Evcil hayvan mağazası", "Warehouse club store": "Toptan mağaza", "Specialty store": "Özel mağaza",
      "Toys and games store": "Oyuncakçı", "Office supply store": "Kırtasiye", "Superstore": "Hipermarket", "Farmers market": "Pazar",
      "Market": "Market", "Discount store": "İndirim mağazası", "Casual eatery": "Yeme içme", "Coffee shop": "Kahveci",
      "Non alcoholic beverage venue": "İçecek", "Lounge": "Lounge", "Food and drink": "Yeme içme", "Food court": "Yemek alanı",
      "Smoothie juice bar": "Meyve suyu", "Food truck stand": "Seyyar yemek", "Alcoholic beverage venue": "İçkili mekân",
      "Automotive service": "Oto servis", "Travel service": "Seyahat acentesi", "Travel and transportation": "Ulaşım", "Parking": "Otopark",
      "Public transit facility or service": "Toplu taşıma", "Airport": "Havalimanı", "Fueling station": "Akaryakıt",
      "Ev charging station": "Şarj istasyonu", "Vehicle service": "Araç hizmeti", "Train station": "Tren istasyonu", "Lodging": "Konaklama",
      "Campground": "Kamp alanı", "Resort": "Tatil köyü", "Bed and breakfast": "Pansiyon", "Private lodging": "Kiralık konaklama", "Inn": "Han / otel",
      "Gym": "Spor salonu", "Sport or fitness facility": "Spor tesisi", "Fitness studio": "Fitness", "Sport league": "Spor kulübü",
      "Swimming pool": "Yüzme havuzu", "Sport field": "Saha", "Sport or recreation club": "Spor kulübü", "Sports and recreation": "Spor",
      "Sport court": "Kort / saha", "Recreational trail or path": "Yürüyüş yolu", "National park": "Milli park", "Sport team": "Spor takımı",
      "Historic site": "Tarihi yer", "Religious organization": "Dini kuruluş", "Cultural center": "Kültür merkezi", "Monument": "Anıt",
      "Castle": "Kale", "Religious landmark": "Dini yapı", "Christian place of worship": "Kilise", "Jewish place of worship": "Sinagog",
      "Cemetery": "Mezarlık", "Personal or beauty service": "Kuaför / güzellik", "Wellness service": "Sağlıklı yaşam",
      "Animal or pet service": "Veteriner / evcil hayvan", "Food service": "Yemek hizmeti", "Arts and entertainment": "Sanat ve eğlence",
      "Art gallery": "Sanat galerisi", "Music venue": "Konser yeri", "Stadium arena": "Stadyum", "Dance club": "Gece kulübü", "Arcade": "Oyun salonu",
      "Event venue": "Etkinlik yeri", "Nightlife venue": "Gece hayatı", "Amusement park": "Lunapark",
      "Diagnostics imaging or lab service": "Laboratuvar / görüntüleme", "Outpatient care facility": "Poliklinik",
      "Behavioral or mental health clinic": "Psikoloji / psikiyatri", "Surgery": "Cerrahi", "Health care": "Sağlık",
      "Specialized health care": "Uzman sağlık", "Physical medicine and rehabilitation": "Fizik tedavi", "Medical service": "Tıbbi hizmet",
      "Reproductive perinatal and womens care": "Kadın doğum", "Vision or eye care clinic": "Göz", "Emergency department": "Acil servis",
      "Primary care or general clinic": "Aile hekimliği", "Pediatric clinic": "Çocuk doktoru", "Government office": "Resmi kurum",
      "Social or community service": "Sosyal hizmet", "Community and government": "Kamu", "Civic organization": "Dernek", "Public plaza": "Meydan",
      "Community center": "Toplum merkezi", "Police station": "Polis", "Political organization": "Siyasi kuruluş", "Military site": "Askeri alan",
      "Embassy": "Elçilik / konsolosluk", "Public utility": "Kamu hizmeti", "Fire station": "İtfaiye", "Beach": "Plaj", "Lake": "Göl",
      "Geographic entities": "Coğrafi yer", "Bridge": "Köprü", "Mountain": "Dağ", "Forest": "Orman", "Marina": "Marina", "Pier": "İskele",
      "Nature reserve": "Doğa koruma alanı", "River": "Nehir", "Place": "Yer"}


def available():
    try:
        import pyarrow.fs  # noqa: F401
        import pyarrow.parquet  # noqa: F401
        return True
    except ImportError:
        return False


def release():
    x = net.get(f"https://{BUCKET}.s3.us-west-2.amazonaws.com/?list-type=2&prefix=release/&delimiter=/").decode()
    r = re.findall(r"<Prefix>release/(\d{4}-\d\d-\d\d\.\d+)/</Prefix>", x)
    if not r:
        raise OSError("Overture: no release found")
    return max(r)


def wanted(name, group, conf, status, address):
    """Whether a place is kept: sure enough, not closed, and a business or service only with an address."""
    return bool(name) and conf >= SURE and status not in ("permanently_closed", "closed") and (group not in _SERVICE or bool(_STREET.search(norm(address))))


def _rows(t):
    """What the app keeps of a table: (name, lat, lon, confidence, category, label, info)."""
    out = []
    for r in t.to_pylist():
        h = (r["taxonomy"] or {}).get("hierarchy") or [None]
        a = (r["addresses"] or [{}])[0]
        name = " ".join(unicodedata.normalize("NFKC", (r["names"] or {}).get("primary") or "").split())
        street = " ".join((a.get("freeform") or "").split())
        if not norm(name) or not wanted(name, h[0], r["confidence"] or 0, r["operating_status"], street):
            continue
        k = r["basic_category"] or h[-1] or "place"
        tags = {"addr:street": street, "addr:city": a.get("locality") or "", "phone": (r["phones"] or [""])[0] or "", "website": (r["websites"] or [""])[0] or "",
                "source": ", ".join(sorted({{"meta": "Meta"}.get(s["dataset"], s["dataset"]) for s in r["sources"] or () if s["dataset"] and not s["dataset"].startswith("Overture")}))}
        info = "".join(f"{q}={' '.join(v.split())}\n" for q, v in tags.items() if v)
        b = r["bbox"]
        out.append((name, (b["ymin"] + b["ymax"]) / 2, (b["xmin"] + b["xmax"]) / 2, r["confidence"], _CAT.get(k, _GROUP.get(h[0], osm.OTHER)),
                    _LABEL.get(k) or k.replace("_", " ").capitalize(), info))
    return out


def fetch(area, rel, say):
    """All kept places of an area. Only the parts of the world-wide files that touch it are read."""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.fs as fs
    import pyarrow.parquet as pq
    pa.set_memory_pool(pa.system_memory_pool())  # gives memory back
    w, s, e, n = area
    s3 = fs.S3FileSystem(anonymous=True, region="us-west-2", connect_timeout=20, request_timeout=60)

    def scan(path):
        m = pq.ParquetFile(path, filesystem=s3).metadata
        col = {m.schema.column(k).path: k for k in range(m.num_columns)}
        out = []
        for g in range(m.num_row_groups):
            def st(c, r=m.row_group(g)):
                return r.column(col["bbox." + c]).statistics
            x0, x1, y0, y1 = st("xmin"), st("xmax"), st("ymin"), st("ymax")
            if None in (x0, x1, y0, y1) or x0.min <= e and x1.max >= w and y0.min <= n and y1.max >= s:
                out.append((path, g, m))
        return out

    def read(a):
        path, g, m = a
        f = pq.ParquetFile(path, filesystem=s3, metadata=m)
        t = f.read_row_group(g, columns=["confidence", "bbox"], use_threads=False)  # where and how sure first: most parts end here
        b = t["bbox"]
        x, y = pc.struct_field(b, "xmin"), pc.struct_field(b, "ymin")
        keep = pc.greater_equal(t["confidence"], SURE)
        for c in (pc.greater_equal(x, w), pc.less_equal(x, e), pc.greater_equal(y, s), pc.less_equal(y, n)):
            keep = pc.and_(keep, c)
        if not pc.any(keep).as_py():
            return []
        del t, b, x, y
        keep, out, at = keep.combine_chunks(), [], 0
        for b in f.iter_batches(16_384, row_groups=[g], columns=list(_COLS), use_threads=False):  # a whole part takes too much memory
            k = keep.slice(at, len(b))
            at += len(b)
            if pc.any(k).as_py():
                out += _rows(b.filter(k))
        return out

    try:
        files = [f.path for f in s3.get_file_info(fs.FileSelector(f"{BUCKET}/release/{rel}/theme=places/type=place")) if f.size]
        out = []
        with ThreadPoolExecutor(4) as pool:
            groups = [g for l in pool.map(scan, files) for g in l]
            for i, r in enumerate(pool.map(read, groups), 1):
                out += r
                say(0.1 + 0.6 * i / len(groups))
        return out
    except pa.ArrowException as x:
        raise OSError(f"Overture: {x}") from None


# ---------------------------------------------------------------- the same place twice
_COMMON = set("ve cafe kafe restaurant restoran lokantasi market eczanesi eczane sube subesi istanbul ankara izmir kocaeli antalya turkiye ltd sti as tic san otel hotel camii".split())


@lru_cache(20_000)
def _tri(n):
    p = f" {n} "
    return frozenset(p[i:i + 3] for i in range(len(p) - 2))


class _Name:
    __slots__ = "norm", "joined", "words", "lat", "lon"

    def __init__(self, name, lat, lon):
        n = norm(name)
        w = n.split()
        self.norm, self.joined, self.words, self.lat, self.lon = n, "".join(w), tuple({*w} - _COMMON), lat, lon

    @property
    def keys(self):
        return {x[:3] for x in self.words or self.norm.split()} | {self.joined[:3]}


def same(a, b):
    """Whether two names mean the same place, given that they are close together."""
    if a.joined == b.joined:
        return True
    x, y = {*a.words}, {*b.words}
    c = x & y
    if c and (x <= y or y <= x) and max(map(len, c)) >= 3:
        return True
    if not 0.55 < len(a.norm) / len(b.norm) < 1.8:
        return False
    x, y = _tri(a.norm), _tri(b.norm)
    k = len(x & y)
    return k >= 0.6 * (len(x) + len(y) - k)


class _Near:
    CELL = 0.0012  # 133 m north to south; further than any distance asked for, so the neighbours suffice

    def __init__(self, lat):
        self.g, self.kx = defaultdict(list), geo.dist(lat, 0, lat, 0.01) / geo.dist(0, 0, 0.01, 0)

    def add(self, p):
        for k in p.keys:
            self.g[int(p.lat / self.CELL), int(p.lon * self.kx / self.CELL), k].append(p)

    def has(self, p, m):
        a, b, d = int(p.lat / self.CELL), int(p.lon * self.kx / self.CELL), (m / 111_195) ** 2
        for k in p.keys:
            for i in (a - 1, a, a + 1):
                for j in (b - 1, b, b + 1):
                    for q in self.g.get((i, j, k), ()):
                        if (q.lat - p.lat) ** 2 + ((q.lon - p.lon) * self.kx) ** 2 <= d and same(p, q):
                            return True
        return False


def merge(places, known, lat):
    """The places that are not among [known] (name, lat, lon), each once; of two, the surer one."""
    old, own, out = _Near(lat), _Near(lat), []
    for k in known:
        old.add(_Name(*k))
    for r in sorted(places, key=lambda r: -r[3]):
        p = _Name(*r[:3])
        if not old.has(p, 120) and not own.has(p, 100):
            own.add(p)
            out.append(r)
    return out


# ---------------------------------------------------------------- into a city
def add(db, area, say):
    """Replaces a city's additional places. [db] is in a transaction; it is changed only when everything has arrived."""
    if not available():
        raise OSError(tr("The package pyarrow is missing; run install.sh again", "pyarrow paketi eksik; install.sh'ı yeniden çalıştırın"))
    text = tr("More places: Overture Maps", "Ek yerler: Overture Maps")
    say(0.02, text)
    rel = release()
    got = fetch(area, rel, lambda f: say(f, text))
    say(0.72, tr("More places: leaving out what the map has", "Ek yerler: haritada olanlar ayıklanıyor"))
    known = db.execute("SELECT name,lat,lon FROM poi WHERE name<>'' AND cat<>? AND id<?", (osm.SETTLEMENT, ID0)).fetchall()
    new = merge(got, known, (area[1] + area[3]) / 2)
    say(0.92, tr("More places: into the map", "Ek yerler: haritaya işleniyor"))
    db.execute("DELETE FROM poi WHERE id>=?", (ID0,))
    db.execute("DELETE FROM cell WHERE lvl=?", (LVL,))
    db.executemany("INSERT INTO poi VALUES(?,?,?,?,9,?,?,?,?)", ((ID0 + i, la, lo, cat, name, norm(name), label, info) for i, (name, la, lo, _, cat, label, info) in enumerate(new)))
    pc = native.Pieces()
    for name, la, lo, _, cat, *_ in new:
        pc.point(osm.POI, lo, la, 2, name, ref=32 + cat)  # 32: after OpenStreetMap's, see core.c
    db.executemany("INSERT INTO cell VALUES(?,?,?,?)", ((LVL, x, y, d) for l, x, y, d in pc.cells() if l == 2))
    db.executemany("INSERT OR REPLACE INTO meta VALUES(?,?)", (("more", str(len(new))), ("more_release", rel), ("more_error", "")))
    return len(new)


def run(city, say):
    if not city.file.exists():
        raise OSError(tr("Download the city first.", "Önce şehri indirin."))
    tmp = CITIES / f"{city.id}.more"
    shutil.copyfile(city.file, tmp)
    try:
        db = sqlite3.connect(tmp, isolation_level=None)
        db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; BEGIN;")
        add(db, decode_box(db.execute("SELECT v FROM meta WHERE k='area'").fetchone()[0]), say)
        db.execute("COMMIT")
        db.close()
        os.replace(tmp, city.file)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    def out(**d):
        print(json.dumps(d, ensure_ascii=False), flush=True)

    lang.init(sys.argv[2] if len(sys.argv) > 2 else Settings()["lang"])
    try:
        run(cities.BY_ID[sys.argv[1]], lambda f, s: out(f=round(f, 4), s=s))
        out(done=True)
    except (OSError, sqlite3.Error, ValueError, KeyError) as e:
        out(error=str(e) or type(e).__name__)
        sys.exit(1)


if __name__ == "__main__":
    main()
