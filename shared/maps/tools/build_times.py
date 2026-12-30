#!/usr/bin/env python3
"""Builds shared/maps/times_<city>.json: when metro, tram, train, cable, ferry and dolmuş lines run. The city databases have no times for
them (OpenStreetMap knows only where they go), so the journey planner reads them from here, without a download.

  build_times.py FOLDER            reads what FOLDER holds (fetch_times.py fills it) and writes the files

A line has its stops with the seconds from the first one, and one of
  trips   [[days, [start, …]], …]            a timetable: seconds from midnight at the first stop, days as bits (Monday 1 … Sunday 64)
  every   [[days, from, to, headway], …]     the operator says how often it comes, not when
"guess": 1 marks the same when nobody publishes even that. "dolmus" gives the bands of dolmus_<city>.db's routes by their ids.
The apps match a line to the city's own by its kind and its stops, and add it when the city has none (İZBAN, many ferries)."""
from collections import Counter, defaultdict
from math import cos, hypot, radians
from pathlib import Path
import csv
import html
import io
import json
import re
import sqlite3
import sys
import time
import zipfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "linux/PlainMaps"))
from plainmaps import codec, text  # noqa: E402

METRO, TRAM, CABLE, FERRY, TRAIN = 1, 2, 3, 4, 5
WEEK, SAT, SUN, ALL = 0x1F, 0x20, 0x40, 0x7F
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
H = 3600


def dist(a, b):
    return hypot((a[0] - b[0]) * 111_320, (a[1] - b[1]) * 111_320 * cos(radians(a[0])))


def hms(s):
    p = [int(x) for x in s.strip().split(":")]
    return p[0] * H + p[1] * 60 + (p[2] if len(p) > 2 else 0)


def line(mode, ref, name, stops, trips=None, every=None, guess=0, src=""):
    """[stops]: (name, lat, lon, seconds)."""
    r = {"mode": mode, "ref": ref, "name": name, "src": src, "stops": [[n, round(la, 5), round(lo, 5), int(s)] for n, la, lo, s in stops]}
    if trips:
        r["trips"] = [[d, sorted(set(t))] for d, t in sorted(trips.items()) if t]
    if every:
        r["every"] = sorted(every)
    if guess:
        r["guess"] = 1
    return r


def merged(trips):
    """Day groups with the same times become one: {(days): times}."""
    by = defaultdict(int)
    for d, t in trips.items():
        by[tuple(sorted(set(t)))] |= d
    return {d: list(t) for t, d in by.items()}


# ---------------------------------------------------------------- GTFS
def table(raw):
    try:
        t = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        t = raw.decode("cp1254", "replace")
    h = t.split("\n", 1)[0]
    return csv.DictReader(io.StringIO(t), delimiter=";" if h.count(";") > h.count(",") else ",")


def feed(read, mode_of, ref_of, src, keep=lambda r: True, every=None):
    """The lines of a GTFS feed: trips with the same stops become one line."""
    stops = {s["stop_id"]: (text.title(s["stop_name"]), float(s["stop_lat"]), float(s["stop_lon"])) for s in read("stops") if s.get("stop_lat")}
    days = {c["service_id"]: sum(1 << i for i, d in enumerate(DAYS) if c[d] == "1") for c in read("calendar")}
    routes = {r["route_id"]: r for r in read("routes") if r.get("route_id") and keep(r)}
    trips = {t["trip_id"]: t for t in read("trips") if t["route_id"] in routes and days.get(t["service_id"])}
    calls = defaultdict(list)
    for c in read("stop_times"):
        if c["trip_id"] in trips and c["stop_id"] in stops:
            calls[c["trip_id"]].append((int(c["stop_sequence"]), c["stop_id"], hms(c["departure_time"] or c["arrival_time"]) if (c["departure_time"] or c["arrival_time"] or "").strip() else None))
    bands = defaultdict(list)
    for f in read("frequencies") if every else ():
        bands[f["trip_id"]].append((hms(f["start_time"]), hms(f["end_time"]), int(f["headway_secs"])))
    groups = defaultdict(list)
    for tid, l in calls.items():
        l.sort()
        l = [x for i, x in enumerate(l) if not i or x[1] != l[i - 1][1]]
        while l and l[-1][2] is None:
            l.pop()
        if len(l) > 1 and l[0][2] is not None:
            for i, x in enumerate(l):  # stops without a time lie between those with one, by the distance
                if x[2] is None:
                    j = next(j for j in range(i, len(l)) if l[j][2] is not None)
                    d = [dist(stops[p[1]][1:], stops[q[1]][1:]) for p, q in zip(l[i - 1:j], l[i:j + 1])]
                    l[i] = x[0], x[1], l[i - 1][2] + int((l[j][2] - l[i - 1][2]) * d[0] / (sum(d) or 1))
            groups[trips[tid]["route_id"], tuple(x[1] for x in l)].append((tid, [x[2] for x in l]))
    out = []
    for (rid, seq), l in groups.items():
        r = routes[rid]
        off = [sorted(t[i] - t[0] for _, t in l)[len(l) // 2] for i in range(len(seq))]
        off = [max(off[:i + 1]) for i in range(len(off))]
        for i in range(1, len(off)):  # a slip of the pen in the feed: hours between two stations
            far = dist(stops[seq[i - 1]][1:], stops[seq[i]][1:])
            if off[i] - off[i - 1] > 1800 and far < 1.5 * (off[i] - off[i - 1]):
                cut = off[i] - off[i - 1] - int(60 + far / 15)
                off = off[:i] + [x - cut for x in off[i:]]
        if off[-1] <= 0:
            continue
        t, e = defaultdict(list), []
        for tid, at in l:
            d = days[trips[tid]["service_id"]]
            if bands.get(tid):
                e += [[d, a, b, h] for a, b, h in bands[tid]]
            else:
                t[d].append(at[0])
        st = [(*stops[s], o) for s, o in zip(seq, off)]
        name = f"{st[0][0]} – {st[-1][0]}"
        if e:
            out.append(line(mode_of(r), ref_of(r), name, st, every=[list(x) for x in {tuple(x) for x in e}], src=src))
        else:
            out.append(line(mode_of(r), ref_of(r), name, st, trips=merged(t), src=src))
    return out


def zipped(path):
    z = zipfile.ZipFile(path)
    return lambda n: table(z.read(n + ".txt")) if n + ".txt" in z.namelist() else []


# ---------------------------------------------------------------- Metro İstanbul
def plain(s):
    return re.sub(r"[^a-z0-9]", "", text.norm(s))


def hop(a, b):
    """Seconds from one station to the next, from the departures of both around the same time: the shift that fits most of them."""
    def m(l):
        return [int(x[:2]) * 60 + int(x[3:]) for x in l]
    a, b = m(a), set(m(b))
    if len(a) < 3 or len(b) < 3:
        return None
    a = [x for x in a if x + 6 <= max(b)] or a[:3]
    fit = {d: sum(x + d in b for x in a) for d in range(1, 7)}
    best = max(fit.values())
    good = [d for d, n in fit.items() if n >= best * 0.8]
    # rounded to minutes: when two neighbouring shifts fit equally well, it lies between them
    return (good[0] * 60 + (30 if len(good) > 1 and good[1] == good[0] + 1 and fit[good[1]] >= best * 0.9 else 0)) if best >= len(a) * 0.5 else None


def metro(f):
    read = lambda n: json.loads((f / "ibb" / f"{n}.json").read_text())  # noqa: E731
    stations = defaultdict(list)
    for s in read("stations")["Data"]:
        stations[s["LineId"]].append(s)
    names = {l["Id"]: re.sub(r"[^A-Z0-9]", "", l["Name"]) for l in read("lines")["Data"]}
    mid, full = defaultdict(dict), defaultdict(lambda: defaultdict(set))
    for (st, d, _, _), _, t in read("tt_mid"):
        if t:
            mid[d][st] = t
    for (st, d, day, h), _, t in read("tt_all"):
        for x in t or ():
            s = hms(x)
            # past midnight when asked for the evening; the small hours of a day (the night metro) are asked for by themselves
            full[d, st][day].add(s + 86_400 if s < 4 * H <= h * H else s)
    out = []
    for lid, dirs in read("dirs").items():
        for d in dirs.get("Data") or ():
            di, ref = d["DirectionId"], names[int(lid)]
            seq = sorted((s for s in stations[int(lid)] if s["Id"] in mid[di]), key=lambda s: s["Order"])
            starts = [st for (dd, st) in full if dd == di]
            if len(seq) < 2 or not starts:
                print("  no times:", ref, d["DirectionName"], len(seq), starts)
                continue
            if seq[0]["Id"] != starts[0]:
                seq.reverse()
            if seq[0]["Id"] != starts[0]:  # a ring
                k = next((i for i, s in enumerate(seq) if s["Id"] == starts[0]), 0)
                seq = seq[k:] + seq[:k]
            at, st = 0, []
            for i, s in enumerate(seq):
                if i:
                    p = seq[i - 1]
                    far = dist(*((float(q["DetailInfo"]["Latitude"]), float(q["DetailInfo"]["Longitude"])) for q in (p, s)))
                    h = hop(mid[di][p["Id"]], mid[di][s["Id"]])
                    typical = 60 + far / 5 if ref[0] == "F" or ref[:2] == "TF" else 25 + far / 12
                    # a shift that fits by chance (the headway is a multiple of it) is far from what the distance says
                    at += h if h and 0.5 * typical < h < 2.2 * typical + 60 else typical
                st.append((s["Description"], float(s["DetailInfo"]["Latitude"]), float(s["DetailInfo"]["Longitude"]), at))
            t = {b: sorted(full[di, starts[0]][day]) for b, day in ((WEEK, "2027-01-05"), (SAT, "2027-01-09"), (SUN, "2027-01-10"))}
            mode = CABLE if ref[0] == "F" or ref[:2] == "TF" else TRAM if ref[0] == "T" else METRO
            out.append(line(mode, ref, f"{st[0][0]} – {st[-1][0]}", st, trips=merged(t), src="Metro İstanbul"))
    return through(out)


def through(lines):
    """The M7 is published in pieces (to Nurtepe, to Çağlayan, from Mecidiyeköy). The trains that go on become trips of the whole line."""
    def step(a, b):
        return dist(a["stops"][-1][1:3], b["stops"][0][1:3])

    again = True
    while again:
        again = False
        for a in lines:
            for b in lines:
                if a is b or a["ref"] != b["ref"] or a["ref"] != "M7" or step(a, b) > 1600 or dist(a["stops"][0][1:3], b["stops"][-1][1:3]) < 1600 or a["stops"][-2][0] == (b["stops"] + [[""]])[1][0]:
                    continue
                gap = 0 if step(a, b) < 200 else int(25 + step(a, b) / 12)
                run = a["stops"][-1][3] + gap
                bt = {bit: [x for d, t in b["trips"] if d & bit for x in t] for bit in (1 << i for i in range(7))}
                on, off, taken = {}, {}, {}
                for bit in bt:
                    left = sorted(bt[bit])
                    for x in (x for d, t in a["trips"] if d & bit for x in t):
                        y = next((y for y in left if -90 <= y - x - run <= 300), None)
                        (off if y is None else on).setdefault(bit, []).append(x)
                        if y is not None:
                            left.remove(y)
                    taken[bit] = left
                if not on:
                    continue
                st = a["stops"] + [[n, la, lo, t + run] for n, la, lo, t in b["stops"][0 if gap else 1:]]
                whole = line(a["mode"], a["ref"], f"{st[0][0]} – {st[-1][0]}", st, trips=merged(on), src=a["src"])
                rest = [{**x, "trips": [[d, t] for d, t in sorted(merged(q).items())]} for x, q in ((a, off), (b, taken)) if any(q.values())]
                lines = [x for x in lines if x is not a and x is not b] + [whole] + [x for x in rest if sum(len(t) for _, t in x["trips"]) > 8]
                again = True
                break
            if again:
                break
    return lines


# ---------------------------------------------------------------- Şehir Hatları
STAR = re.compile(r"(\d\d)[:.](\d\d)\s*(\**)")


def day_bits(s):
    n = text.norm(s)
    n = re.sub(r"[^a-z ]", " ", n)
    if "geceler" in n:
        return 0x10 | 0x20  # the nights after Friday and after Saturday
    if "her gun" in n or "hergun" in n:
        return ALL
    b = 0
    if "hafta ici" in n or "haftaici" in n:
        b |= WEEK
    if "cumartesi" in n or "c tesi" in n:
        b |= SAT
    if "pazar" in n.replace("pazartesi", ""):
        b |= SUN
    return b


def rules(notes):
    """The days a table is for, and what one, two or three stars in it mean."""
    first, *stars = re.split(r"(?=(?<!\*)\*+\s*[^\s*])", notes)
    base = WEEK if "sadece hafta ici" in text.norm(first) else day_bits(re.split(r"\(|yap[ıi]lmaz", first, flags=re.I)[0] if "sadece" in text.norm(first) else first) or ALL
    rule = {}
    for r in stars:
        n, b = text.norm(r), day_bits(r)
        rule[len(re.match(r"\*+", r)[0])] = base if "yolcu almaz" in n else base & ~b if "yapilmaz" in n else b if b and "yapilir" in n else base
    return base, rule


def ferries(f, piers):
    out, bad = [], []
    for p in sorted((f / "sh").glob("*.html")):
        s = p.read_text(encoding="utf-8", errors="replace")
        groups, single = {}, []
        for t in re.findall(r"(?s)<table.*?</table>", s):
            rows = [[" ".join(html.unescape(re.sub(r"<[^>]*>", " ", c)).split()) for c in re.findall(r"(?s)<t[dh].*?</t[dh]>", r)] for r in re.findall(r"(?s)<tr.*?</tr>", t)]
            rows = [r for r in rows if any(r)]
            if all(len(r) == 1 for r in rows) and (at := next((i for i, r in enumerate(rows) if text.norm(r[0]) == "kalkis"), 0)):
                single.append((rows[at - 1][0], " ".join(r[0] for r in rows[:at - 1]), [r[0] for r in rows[at + 1:]]))
                continue
            head = next((r for r in rows if len(r) > 1 and not any(STAR.search(c) for c in r) and not set(map(text.norm, r)) <= {"kalkis", "varis", ""}), None)
            notes = " ".join(r[0] for r in rows if len(r) == 1)
            if not head:
                continue
            base, rule = rules(notes)
            for r in rows:
                if len(r) != len(head):
                    continue
                calls, bits = [], base
                for n, c in zip(head, r):
                    if m := STAR.search(c):
                        k = len(m[3])
                        at = int(m[1]) * H + int(m[2]) * 60
                        if calls and at < calls[-1][1] - 12 * H:
                            at += 86_400
                        if k:
                            bits &= rule.get(k, base)
                        calls.append((n, at))
                calls.sort(key=lambda c: c[1])  # some boats call at the piers in another order than the columns
                if len(calls) > 1 and bits:
                    if base == 0x30 and calls[0][1] < 6 * H:
                        calls = [(n, at + 86_400) for n, at in calls]  # after midnight
                    at = calls[0][1]
                    groups.setdefault(tuple(n for n, _ in calls), []).append((bits, [x - at for _, x in calls], at))
                elif len(calls) == 1 and len(head) == 2 and bits:  # only the departure is given
                    groups.setdefault(tuple(head), []).append((bits, None, calls[0][1]))
        # one column: only when it leaves one of the two piers
        for a, notes, times in single:
            b = next((x for x, *_ in single if x != a), None)
            base, rule = rules(notes)
            for m in map(STAR.search, times):
                if m and b and (bits := base & rule[len(m[3])] if len(m[3]) in rule else base):
                    groups.setdefault((a, b), []).append((bits, None, int(m[1]) * H + int(m[2]) * 60))
        for seq, l in groups.items():
            at = [piers(n) for n in seq]
            if None in at:
                bad.append(f"{p.stem}: {[n for n, a in zip(seq, at) if a is None]}")
                continue
            offs = [o for _, o, _ in l if o]
            off = [sorted(o[i] for o in offs)[len(offs) // 2] for i in range(len(seq))] if offs else [0, 180 + dist(*at) / 5.2]
            if any(b <= a for a, b in zip(off, off[1:])) or max(dist(a, b) / max(1, y - x) for (a, x), (b, y) in zip(zip(at, off), list(zip(at, off))[1:])) > 20:
                off = [0]
                for a, b in zip(at, at[1:]):
                    off.append(off[-1] + 240 + dist(a, b) / 5.2)
            trips = defaultdict(list)
            for bits, _, start in l:
                trips[bits].append(start)
            split = {b: [t for bits, ts in trips.items() if bits & b for t in ts] for b in (1 << i for i in range(7))}
            names = [text.title(n) for n in seq]
            out.append(line(FERRY, "Vapur", f"{names[0]} – {names[-1]}", [(n, *a, o) for n, a, o in zip(names, at, off)], trips=merged(split), src="Şehir Hatları"))
    # the same boat is on several pages (Boğaz, Adalar): each sailing once
    seen, uniq = set(), []
    for r in sorted(out, key=lambda r: -len(r["stops"])):
        ends = tuple(s[0] for s in r["stops"])
        r["trips"] = [[d, t2] for d, t in r["trips"] if (t2 := [x for x in t if (ends, d, x) not in seen and not seen.add((ends, d, x))])]
        if r["trips"]:
            uniq.append(r)
    print("  ferries:", len(uniq), "lines", sum(len(t) for r in uniq for _, t in r["trips"]), "sailings; not read:", bad)
    return uniq


def pier_finder(places):
    """[places]: (name, lat, lon). A pier by its name, abbreviated as the timetable likes to."""
    alias = {"büyükada": "buyukada", "a kavagi": "anadolu kavagi", "r kavagi": "rumeli kavagi", "a hisari": "anadolu hisari", "heybeli": "heybeliada", "kinali": "kinaliada", "burgaz": "burgazada"}
    by = {}
    for n, la, lo in places:
        by.setdefault(re.sub(r"\b(iskelesi|iskele|vapur|sehir hatlari|idk)\b", "", text.norm(n)).strip(), (la, lo))

    def find(n):
        k = re.sub(r"\(.*?\)|\*", "", n)
        k = re.sub(r"\b(iskelesi|iskele|yeni|eski)\b", "", re.sub(r"[^a-z ]", " ", text.norm(k))).strip()
        k = " ".join(k.split())
        k = alias.get(k, k)
        if k in by:
            return by[k]
        m = [v for x, v in by.items() if x.replace(" ", "") == k.replace(" ", "")] or [v for x, v in by.items() if len(k) > 4 and (x.startswith(k) or k.startswith(x) and len(x) > 4)]
        return m[0] if m else None
    return find


# ---------------------------------------------------------------- dolmuş
def dolmus(read, db_path):
    """Bands for the routes of dolmus_istanbul.db from İBB's feed: its shared taxis (agency 19) and minibuses (37). Matched by where they
    run: the feed's stops must lie along the route, in its direction."""
    stops = {s["stop_id"]: (float(s["stop_lat"]), float(s["stop_lon"])) for s in read("stops") if s.get("stop_lat")}
    days = {c["service_id"]: sum(1 << i for i, d in enumerate(DAYS) if c[d] == "1") for c in read("calendar")}
    routes = {r["route_id"]: r for r in read("routes") if r.get("agency_id") in ("19", "37")}
    trips = {t["trip_id"]: t for t in read("trips") if t["route_id"] in routes}
    bands, calls = defaultdict(set), defaultdict(list)
    for f in read("frequencies"):
        if f["trip_id"] in trips:
            bands[f["trip_id"]].add((hms(f["start_time"]), hms(f["end_time"]), int(f["headway_secs"])))
    for c in read("stop_times"):
        if c["trip_id"] in bands and c["stop_id"] in stops:
            calls[c["trip_id"]].append((int(c["stop_sequence"]), stops[c["stop_id"]]))
    lines = defaultdict(set)  # (route, direction) → bands with days
    path = {}
    for tid, b in bands.items():
        t = trips[tid]
        k = t["route_id"], t["direction_id"]
        if len(calls[tid]) > 1:
            path[k] = [p for _, p in sorted(calls[tid])]
        lines[k] |= {(days.get(t["service_id"], 0), *x) for x in b}
    d = sqlite3.connect(db_path)
    at = {i: (la, lo) for i, la, lo in d.execute("SELECT id,lat,lon FROM stop")}
    out, n = {}, 0
    for vid, st in d.execute("SELECT id,stops FROM variant").fetchall():
        s = [at[i] for i in codec.numbers(st)]
        n += 1
        best = None
        for k, p in path.items():
            a, z = dist(s[0], p[0]), dist(s[-1], p[-1])
            if max(a, z) > 1200:
                continue
            # how much of the feed's way lies on this one
            off = sum(min(1000, min(dist(q, x) for x in s)) for q in p[::max(1, len(p) // 12)]) / len(p[::max(1, len(p) // 12)])
            score = (a + z) / 2 + 2 * off
            if off < 350 and (best is None or score < best[0]):
                best = score, k
        if best:
            out[vid] = sorted([dd, *x] for dd, *x in lines[best[1]] if dd)
    print(f"  dolmuş: {len(out)} of {n} routes have published bands, {len(path)} in the feed")
    return out


def tidy(bands):
    """Bands of one day group must not overlap: the more frequent one wins, as passengers take whichever comes."""
    out = []
    for bit in (1 << i for i in range(7)):
        l = sorted((a, b, h) for d, a, b, h in bands if d & bit)
        cuts = sorted({x for a, b, _ in l for x in (a, b)})
        for a, b in zip(cuts, cuts[1:]):
            h = min((h for x, y, h in l if x <= a and y >= b), default=0)
            if h:
                if out and out[-1][0] == bit and out[-1][2] == a and out[-1][3] == h:
                    out[-1][2] = b
                else:
                    out.append([bit, a, b, h])
    by = defaultdict(int)
    for d, a, b, h in out:
        by[a, b, h] |= d
    return sorted([d, *k] for k, d in by.items())


def guess(db_line, every, stops, mode, ref, speed):
    """A line whose hours are known only roughly, as it is in a city's database."""
    at = [0]
    for a, b in zip(stops, stops[1:]):
        at.append(at[-1] + 25 + dist(a[1:], b[1:]) / speed)
    return line(mode, ref, db_line, [(*s, t) for s, t in zip(stops, at)], every=every, guess=1)


def write(city, lines, dol=None, note=""):
    for r in lines:
        if "every" in r:
            r["every"] = tidy(r["every"])
    groups = {}
    for v, b in (dol or {}).items():
        groups.setdefault(json.dumps(tidy(b)), []).append(v)
    d = {"v": 1, "date": time.strftime("%Y-%m-%d"), "source": note, "lines": lines, "dolmus": [[v, json.loads(b)] for b, v in groups.items()]}
    p = ROOT / f"shared/maps/times_{city}.json"
    p.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    c = Counter((r["mode"], "timetable" if "trips" in r else "guess" if r.get("guess") else "headway") for r in lines)
    print(p.name, p.stat().st_size // 1024, "KB", dict(c))


def istanbul(f):
    def read(n):
        return table((f / "ibb" / f"{n}.csv").read_bytes())
    out = metro(f)
    have = {r["ref"] for r in out}
    rail = {"11": "Metro İstanbul", "4": "TCDD Taşımacılık"}

    def mode(r):
        n = r["route_short_name"]
        return TRAIN if r["agency_id"] == "4" else CABLE if n[0] == "F" and n != "F3" or n[:2] == "TF" else TRAM if n[0] == "T" else METRO

    def ref(r):
        n = r["route_short_name"]
        return {"Marmaray": "B1", "Marmaray1": "B1", "Marmaray2": "B2"}.get(n, n)
    for ag in rail:
        for r in feed(read, mode, ref, f"{rail[ag]} (İBB)", lambda r: r["agency_id"] == ag, True):
            if r["ref"] not in have and r["ref"] not in ("M2A", "M3A"):
                out.append(r)
    boats = {r["route_id"] for r in read("routes") if r.get("route_type") == "4"}
    boat_trips = {t["trip_id"] for t in read("trips") if t["route_id"] in boats}
    used = {c["stop_id"] for c in read("stop_times") if c["trip_id"] in boat_trips}
    piers = [(s["stop_name"], float(s["stop_lat"]), float(s["stop_lon"])) for s in read("stops") if s["stop_id"] in used]
    out += ferries(f, pier_finder(extra_piers(f) + piers))
    who = {"33": "Dentur", "48": "Turyol", "20": "İDO"}
    for ag, n in who.items():
        got = feed(read, lambda r: FERRY, lambda r: n, f"{n} (İBB)", lambda r: r["agency_id"] == ag, True)
        out += got
    write("istanbul", out, dolmus(read, ROOT / "shared/maps/dolmus_istanbul.db"), "Metro İstanbul, Şehir Hatları, İBB Açık Veri Portalı")


def extra_piers(f):
    """More piers: from a city's database (name, lat, lon in piers.json), and a few that neither has."""
    p = f / "piers.json"
    return [("Kadıköy", 40.9925, 29.0205), ("Kabataş", 41.0337, 28.9925), ("Karaköy", 41.0205, 28.9765), ("Eminönü", 41.0170, 28.9755), ("Üsküdar", 41.0272, 29.0125), ("Beşiktaş", 41.0405, 29.0065), ("Eyüpsultan", 41.0473, 28.9378), ("Büyükdere", 41.1622, 29.0465), ("Pendik", 40.8753, 29.2348), ("Sedef Adası", 40.8527, 29.1452)] + \
        ([tuple(x) for x in json.loads(p.read_text())] if p.exists() else [])


def izmir(f):
    d = f / "izmir"
    out = feed(zipped(d / "rail-metro-gtfs.zip"), lambda r: METRO, lambda r: "M1", "İzmir Metro")
    tram = {"KONAK": "T2", "KARSIYAKA": "T1", "CIGLI": "T3"}
    out += feed(zipped(d / "rail-tramizmir-gtfs.zip"), lambda r: TRAM, lambda r: next((v for k, v in tram.items() if k in text.norm(r["route_id"] + r["route_long_name"]).upper()), "T"), "Tram İzmir")
    out += feed(zipped(d / "rail-izban-gtfs.zip"), lambda r: TRAIN, lambda r: "İZBAN", "İZBAN")
    j = json.loads((d / "ferry.json").read_text())
    at = {p["Adi"]: (p["Enlem"], p["Boylam"]) for p in j["piers"]}
    name = {p["IskeleId"]: p["Adi"] for p in j["piers"]}
    pairs = defaultdict(lambda: defaultdict(list))
    for (pier, day), r in j["times"]:
        for s in r.get("seferler", ()) if isinstance(r, dict) else ():
            to = [v["iskeleAdi"] for v in s.get("VarisYerleri") or ()]
            if to and all(t in at for t in to) and s.get("KalkisSaati") and not s.get("IptalMi") and not s.get("arabaliVapurSeferi"):
                pairs[(name[pier], *to)][{2: WEEK, 6: SAT, 7: SUN}[day]].append(hms(s["KalkisSaati"]))
    for seq, t in pairs.items():
        off = [0]
        for a, b in zip(seq, seq[1:]):
            off.append(off[-1] + 180 + dist(at[a], at[b]) / 6)
        out.append(line(FERRY, "Vapur", f"{seq[0]} – {seq[-1]}", [(n, *at[n], o) for n, o in zip(seq, off)], trips=merged(t), src="İZDENİZ"))
    write("izmir", out, note="İzmir Büyükşehir Belediyesi açık verileri (İzmir Metro, Tram İzmir, İZBAN, İZDENİZ)")


def kocaeli(f):
    write("kocaeli", feed(lambda n: table((f / "koc" / f"{n}.txt").read_bytes()), lambda r: {"0": TRAM, "1": METRO, "2": TRAIN, "4": FERRY}.get(r["route_type"], CABLE),
                          lambda r: r["route_short_name"].strip() or r["route_long_name"][:12], "Kocaeli BB", lambda r: r["route_type"] != "3" and r["route_short_name"] != "MEHTAP"), note="Kocaeli Büyükşehir Belediyesi Açık Veri Portalı (CC BY)")


def main():
    f = Path(sys.argv[1])
    for c in sys.argv[2:] or ("istanbul", "izmir", "kocaeli"):
        globals()[c](f)


if __name__ == "__main__":
    main()
