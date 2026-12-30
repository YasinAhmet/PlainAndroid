"""The small sync for day-to-day changes (Situational.kt): the operator's announcements, and today's planned departures of every
bus line in place of the published timetable's. python3 -m plainmaps.live istanbul, output as in sync.py.
It works on a copy of the database and swaps it in at the end."""
from concurrent.futures import ThreadPoolExecutor
import html
import json
import os
import shutil
import sqlite3
import sys
import time

from . import cities, codec, ego, lang, net
from .db import RAIL_LINE0, RAIL_VAR0
from .lang import tr
from .store import CITIES, Settings
from .text import seconds

NOTICES = "https://api.ibb.gov.tr/iett/UlasimDinamikVeri/Duyurular.asmx"
PLANNED = "https://api.ibb.gov.tr/iett/UlasimAnaVeri/PlanlananSeferSaati.asmx"
DAYS = {"I": 0x1F, "İ": 0x1F, "C": 1 << 5, "P": 1 << 6}  # weekdays, Saturday, Sunday


def soap(url, action, inner=""):
    body = (f'<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
            f'<{action} xmlns="http://tempuri.org/">{inner}</{action}></soap:Body></soap:Envelope>').encode()
    xml = net.request(url, body, {"Content-Type": "text/xml; charset=utf-8", "SOAPAction": f'"http://tempuri.org/{action}"'}).decode("utf-8", "replace")
    r = html.unescape(xml.partition(f"<{action}Result>")[2].partition(f"</{action}Result>")[0])
    try:
        v = json.loads(r, strict=False)
    except ValueError:
        return []
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def planned(ref):
    """Route code → {(days, start second)} of one İETT line."""
    out = {}
    for m in soap(PLANNED, "GetPlanlananSeferSaati_json", f"<HatKodu>{html.escape(ref)}</HatKodu>"):
        code, days, t = m.get("SGUZERAH") or m.get("SGUZERGAH"), DAYS.get(str(m.get("SGUNTIPI") or "").strip().upper()), seconds(str(m.get("DT") or ""))
        if code and days and t is not None:
            out.setdefault(code.strip(), set()).add((days, t))
    return out


def notices(city):
    """(line number, kind, time, text)"""
    if city.bus == cities.EGO:
        return [(r, tr("Announcement", "Duyuru"), date, title) for refs, title, date in ego.parse_notices(net.request(ego.NOTICES).decode("utf-8", "replace")) for r in refs]
    return [(str(m["HATKODU"]).strip(), str(m.get("TIP") or ""), str(m.get("GUNCELLEME_SAATI") or "").replace("Kayit Saati:", "").strip(), str(m.get("MESAJ") or "").strip())
            for m in soap(NOTICES, "GetDuyurular_json") if m.get("HATKODU")]


def run(city, say):
    if not city.file.exists():
        raise OSError(tr("Download the city first.", "Önce şehri indirin."))
    is_ego, tmp = city.bus == cities.EGO, CITIES / f"{city.id}.live"
    say(0.01, tr(f"{city.operator} announcements", f"{city.operator} duyuruları"))
    found = notices(city)
    shutil.copyfile(city.file, tmp)
    try:
        db = sqlite3.connect(tmp, isolation_level=None)
        db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; BEGIN; DROP TABLE IF EXISTS notice; CREATE TABLE notice(ref TEXT, kind TEXT, at TEXT, msg TEXT);")
        db.executemany("INSERT INTO notice VALUES(?,?,?,?)", found)
        # İETT answers per line number, EGO has a page per route code
        refs = [r for r, in db.execute(f"SELECT DISTINCT code FROM variant WHERE id<{RAIL_VAR0}" if is_ego else f"SELECT ref FROM line WHERE id<{RAIL_LINE0}") if r]
        by_code = {}
        for id, code, n, d in db.execute("SELECT id,code,ntrips,dists FROM variant WHERE id<?", (RAIL_VAR0,)).fetchall():
            by_code.setdefault(code, []).append((n, id, (codec.numbers(d) or [0])[-1]))
        durs = {}
        for v, days, dur in db.execute("SELECT variant,days,dur FROM trip"):
            durs.setdefault((v, days), []).append(dur)
            durs.setdefault(v, []).append(dur)
        median = {k: sorted(l)[len(l) // 2] for k, l in durs.items()}
        failed, changed = 0, 0

        def one(ref):
            try:
                if is_ego:
                    l = ego.fetch_line(ref)
                    return {l.code: set(l.departures())} if l else {}
                return planned(ref)
            except OSError:
                return None

        with ThreadPoolExecutor(3 if is_ego else 4) as pool:
            for i, plan in enumerate(pool.map(one, refs), 1):
                if plan is None:
                    failed += 1
                for code, times in (plan or {}).items():
                    vs = by_code.get(code)
                    if not vs or not times:
                        continue
                    _, main, length = max(vs)
                    ids = ",".join(str(v[1]) for v in vs)
                    db.execute(f"DELETE FROM trip WHERE variant IN ({ids})")
                    # how long a ride takes: as in the published timetable, else about 18 km/h
                    db.executemany("INSERT INTO trip VALUES(?,?,?,?)", ((main, d, t, median.get((main, d), median.get(main, length // 5))) for d, t in sorted(times)))
                    db.execute(f"UPDATE variant SET ntrips=0 WHERE id IN ({ids})")
                    db.execute("UPDATE variant SET ntrips=? WHERE id=?", (len(times), main))
                    changed += 1
                if i % 10 == 0 or i == len(refs):
                    say(0.05 + 0.93 * i / len(refs), tr(f"Bus times: line {i} of {len(refs)}", f"Otobüs saatleri: hat {i} / {len(refs)}"))
        if failed > len(refs) / 2:
            raise OSError(tr(f"{city.operator}'s service did not answer for most lines ({failed} of {len(refs)}). Try again later.",
                             f"{city.operator} servisi hatların çoğu için yanıt vermedi ({failed} / {len(refs)}). Daha sonra yeniden deneyin."))
        db.executemany("INSERT OR REPLACE INTO meta VALUES(?,?)", (("live_at", str(int(time.time()))), ("live_lines", str(changed))))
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
