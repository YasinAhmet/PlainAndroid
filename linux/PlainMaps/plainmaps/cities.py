"""The cities that can be downloaded, and where their data comes from (the same sources as City.kt)."""
from .lang import tr
from .store import CITIES

IETT, EGO, GTFS, OSM = "iett", "ego", "gtfs", "osm"


class City:
    def __init__(self, id, en, tr_, area, search, center, region, bus, operator, mb, gtfs=None):
        self.id, self.en, self.tr = id, en, tr_
        self.area = area  # at least this much is kept: map, places, lines and stops
        self.search = search  # where the city's stops may lie; the final area is the box they span
        self.center = center
        self.region = region  # openstreetmap.fr's extract
        self.bus, self.operator, self.mb, self.gtfs = bus, operator, mb, gtfs

    @property
    def label(self):
        return tr(self.en, self.tr)

    @property
    def file(self):
        return CITIES / f"{self.id}.db"

    @property
    def map_url(self):
        return f"https://download.openstreetmap.fr/extracts/europe/turkey/{self.region}-latest.osm.pbf"

    @property
    def live(self):
        """The operator publishes announcements and today's times."""
        return self.bus in (IETT, EGO)


# The phone builds İstanbul from BBBike's extract and dozens of Overpass requests to save memory. openstreetmap.fr's Marmara
# extract (the one Kocaeli uses) holds the whole province in one file, so here it serves both cities.
ALL = [
    City("istanbul", "Istanbul", "İstanbul", (27.95, 40.78, 29.95, 41.60), (27.0, 40.3, 30.6, 41.9), (41.03, 28.98), "marmara", IETT, "İETT", 470),
    City("ankara", "Ankara", "Ankara", (31.85, 39.35, 33.55, 40.55), (30.75, 38.55, 34.15, 40.80), (39.92, 32.85), "central_anatolia", EGO, "EGO", 130),
    City("izmir", "Izmir", "İzmir", (26.70, 38.25, 27.40, 38.62), (26.20, 37.80, 28.50, 39.40), (38.42, 27.14), "aegean", GTFS, "ESHOT", 110,
         "https://www.eshot.gov.tr/gtfs/bus-eshot-gtfs.zip"),
    City("kocaeli", "Kocaeli", "Kocaeli", (29.70, 40.65, 30.10, 40.85), (29.00, 40.40, 30.50, 41.30), (40.765, 29.94), "marmara", GTFS, "Kocaeli BB", 280,
         "https://kavisacikveri.kocaeli.bel.tr/api/public/OpenDataPublic/e2a87342-d39a-4742-ae25-165e10d2bc72"),
    City("antalya", "Antalya", "Antalya", (30.50, 36.80, 30.95, 37.05), (29.20, 36.00, 32.70, 37.60), (36.89, 30.70), "mediterranean", OSM, "Antalya Ulaşım", 100),
]
BY_ID = {c.id: c for c in ALL}
