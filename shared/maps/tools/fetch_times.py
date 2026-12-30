#!/usr/bin/env python3
"""Fetches what build_times.py reads into FOLDER: the operators' own timetables and open data. A few minutes, about 60 MB.

  fetch_times.py FOLDER [istanbul] [izmir] [kocaeli]

ibb/    İBB's GTFS (metro, trains, boats, dolmuş) and Metro İstanbul's own departure times, asked station by station
sh/     Şehir Hatları's timetable pages
izmir/  GTFS of İzmir Metro, Tram İzmir and İZBAN, and İZDENİZ's times pier by pier
koc/    Kocaeli's GTFS, only the rows of what is not a bus"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
import json
import re
import sqlite3
import sys
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_times import plain, table  # noqa: E402

METRO = "https://api.ibb.gov.tr/MetroIstanbul/api/MetroMobile/V2"
IZDENIZ = "https://openapi.izmir.bel.tr/api/izdeniz/"
KOCAELI = "https://kavisacikveri.kocaeli.bel.tr/api/public/OpenDataPublic/"


def get(url, body=None, tries=3):
    head = {"User-Agent": "Mozilla/5.0"} | ({"Content-Type": "application/json"} if body else {})
    for n in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, json.dumps(body).encode() if body else None, head), timeout=60)
        except OSError:
            if n == tries - 1:
                raise
            time.sleep(1 + n)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode())
    print(f"  {path}  {path.stat().st_size // 1024} KB", flush=True)


def metro(f):
    lines, stations = (json.load(get(f"{METRO}/{n}")) for n in ("GetLines", "GetStations"))
    dirs = {l["Id"]: json.load(get(f"{METRO}/GetDirectionById/{l['Id']}")) for l in lines["Data"]}
    for n, d in (("lines", lines), ("stations", stations), ("dirs", dirs)):
        save(f / "ibb" / f"{n}.json", d)
    # a Tuesday, a Saturday and a Sunday, some days ahead
    soon = date.today() + timedelta(days=5)
    days = [str(soon + timedelta(days=(w - soon.weekday()) % 7)) for w in (1, 5, 6)]

    def ask(a):
        st, d, day, h = a
        try:
            r = (json.load(get(METRO + "/GetTimeTable", {"BoardingStationId": st, "DirectionId": d, "DateTime": f"{day}T{h:02d}:00:00"})).get("Data") or [None])[0] or {}
            return a, r.get("LastStation"), (r.get("TimeInfos") or {}).get("Times") or []
        except (OSError, ValueError):
            return a, None, None
    mid, full = [], []
    for l in lines["Data"]:
        own = [s for s in stations["Data"] if s["LineId"] == l["Id"]]
        for d in dirs[l["Id"]].get("Data") or ():
            mid += [(s["Id"], d["DirectionId"], days[0], 10) for s in own]  # every station once: the ride times between them
            first = plain(d["DirectionName"].split("->")[0])
            m = [s for s in own if plain(s["Description"]) == first] or [s for s in own if plain(s["Description"])[:6] == first[:6]]
            if m:  # the first station: every hour of the three days
                full += [(m[0]["Id"], d["DirectionId"], day, h) for day in days for h in range(24)]
            else:
                print("  no first station:", l["Name"], d["DirectionName"])
    with ThreadPoolExecutor(6) as p:
        for n, jobs in (("tt_mid", mid), ("tt_all", full)):
            r = list(p.map(ask, jobs))
            save(f / "ibb" / f"{n}.json", r)
            print(f"  {len(r)} asked, {sum(x[2] is None for x in r)} without an answer")


def istanbul(f):
    for r in json.load(get("https://data.ibb.gov.tr/api/3/action/package_show?id=public-transport-gtfs-data"))["result"]["resources"]:
        if r["name"] != "shapes":
            save(f / "ibb" / f"{r['name']}.csv", get(r["url"]).read())
    metro(f)
    site = "https://sehirhatlari.istanbul"
    pages = sorted(set(re.findall(r"/tr/seferler/ic-hatlar/[a-z-]+/[a-z0-9-]+", get(site + "/tr/seferler").read().decode("utf-8", "replace"))))
    for p in pages:
        save(f / "sh" / f"{p.rsplit('/', 1)[1]}.html", get(site + p).read())
    db = Path.home() / ".local/share/plainmaps/cities/istanbul.db"  # the piers of OpenStreetMap, when Plain Maps has the city
    if db.exists():
        save(f / "piers.json", sqlite3.connect(f"file:{db}?mode=ro", uri=True).execute("SELECT name,lat,lon FROM stop WHERE mode=4 AND name<>''").fetchall())


def izmir(f):
    for u in ("https://www.izmirmetro.com.tr/gtfs/rail-metro-gtfs.zip", "https://www.tramizmir.com/gtfs/rail-tramizmir-gtfs.zip", "https://www.izban.com.tr/gtfs/rail-izban-gtfs.zip"):
        save(f / "izmir" / u.rsplit("/", 1)[1], get(u).read())
    piers = [p for p in json.load(get(IZDENIZ + "iskeleler")) if p["AktifMi"]]
    jobs = [(p["IskeleId"], day) for p in piers for day in (2, 6, 7)]
    with ThreadPoolExecutor(4) as p:
        save(f / "izmir/ferry.json", {"piers": piers, "times": list(zip(jobs, p.map(lambda a: json.load(get(f"{IZDENIZ}iskelesefersaatleri/{a[0]}/{a[1]}")), jobs)))})


def kocaeli(f):
    files = {a["fileName"]: a["id"] for a in json.load(get(KOCAELI + "e2a87342-d39a-4742-ae25-165e10d2bc72"))["attachments"]}

    def part(n):
        return get(f"{KOCAELI}attachments/{files[n + '.txt']}/download")
    got = {n: part(n).read() for n in ("routes", "trips", "stops", "calendar")}
    for n, b in got.items():
        save(f / "koc" / f"{n}.txt", b)
    rail = {r["route_id"] for r in table(got["routes"]) if r["route_type"] != "3"}
    trips = {t["trip_id"] for t in table(got["trips"]) if t["route_id"] in rail}
    src = part("stop_times")
    head = src.readline()
    sep = b";" if head.count(b";") > head.count(b",") else b","
    at = [c.strip().strip('"') for c in head.decode("utf-8-sig").split(sep.decode())].index("trip_id")
    save(f / "koc/stop_times.txt", head + b"".join(l for l in src if l.split(sep)[at].strip(b'"\r\n').decode() in trips))


if __name__ == "__main__":
    for c in sys.argv[2:] or ("istanbul", "izmir", "kocaeli"):
        print(c)
        {"istanbul": istanbul, "izmir": izmir, "kocaeli": kocaeli}[c](Path(sys.argv[1]))
