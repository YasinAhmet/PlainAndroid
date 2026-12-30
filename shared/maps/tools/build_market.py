#!/usr/bin/env python3
"""Writes market.json: when in the year each fish reaches the fish markets, the evidence build_fishing.py corrects its months with.

  build_market.py CACHE          CACHE keeps the downloaded tables; needs pdftotext (poppler-utils)

İstanbul (Marmara, Bosphorus, Black Sea): kilograms per month and species, 12 years, İBB's statistics page.
İzmir (Aegean): the daily price lists since 2009, İzmir Büyükşehir open data. There: the share of market days with the fish, times how cheap it was
against farmed bass and bream (which have no season, so that inflation drops out).
Each fish gets 12 numbers, 1 = its best month: the median over the years of the month's share. "years" is how alike the single years are
(mean rank correlation with the median), "swing" the best year's catch over the worst's.
What this is not: anglers' catches. From 15 April to 31 August purse seiners and trawlers must stay in port, so little then says little."""
from pathlib import Path
import collections
import concurrent.futures
import html
import json
import re
import statistics as st
import subprocess
import sys
import urllib.parse
import urllib.request

IST = "http://tarim.ibb.istanbul/tr/istatistik/180/su-urunleri-istatistikleri.html"
IZM = "https://acikveri.bizizmir.com/api/3/action/package_search?rows=20&q=" + urllib.parse.quote("balık")
YEARS = (2009, 2014, 2015, 2016, 2017, 2019, 2020, 2021, 2022, 2023, 2024, 2025)  # 2018's table lacks January
MONTHS = "OCAK ŞUBAT MART NİSAN MAYIS HAZİRAN TEMMUZ AĞUSTOS EYLÜL EKİM KASIM ARALIK".split()
# our id: İstanbul's names | İzmir's names. Fish that İstanbul gets from the south or from fish farms have no names there.
NAMES = """
lufer:lüfer/lüfer 2. sınıf/lüfer 2.sınıf/lüfer, kofana/kofana|LÜFER ( DENİZ)/LÜFER (KÜÇÜK )/LÜFER(İRİ BOY)/KOFANA ( DENİZ )/LÜFER[ KÜÇÜK BOY]
palamut:palamut/palamut, vanoz/palamut-vanoz/torik|PALAMUT-TORİK (DENİZ
istavrit:istavrit/istavrit (karagöz)/yandroz istavrit|ISTAVRIT (DENİZ)/İSTAVRİT(SARI KANAT)/KRAÇA ( DENİZ )
levrek:deniz levreği|LEVREK (DENİZ)
cipura:|ÇIPURA (DENİZ)/LİDAKİ (DENİZ)
karagoz:karagöz|KARAGÖZ (DENİZ)
sargoz:|SARGOZ(DENİZ)
mercan:|MERCAN (BÜYÜKBOY)/MERCAN(KÜÇÜK BOY)
mirmir:mırmır|MIRMIR (DENİZ)
melanur:|MELANUR (DENİZ)
barbunya:barbunya|BARBUN(KAYA)/BARBUN (TEKİR)
tekir:tekir|TEKİR(DENİZ)
mezgit:mezgit|
bakalyaro:göçmen/göçmen (bakalyora)|BAKALYAR(BÜYÜKBOY)/BAKALYARO(KÜÇÜKBOY)/BAKALYARO(BÜYÜKBOY)
kefal:kefal|KEFAL (DENİZ)
zargana:zargana|ZARGANA (DENİZ)
sardalya:sardalya|SARDALYA (DENİZ)
hamsi:hamsi|HAMSI (DENİZ)
kolyoz:kolyoz/kolyos kolorit/kolorit|KOLYOZ (DENİZ)
uskumru:uskumru|USKUMRU (DENİZ)
kalkan:kalkan|
dil:dil|DIL/DİL(CANGIDEZ)
pisi:pisi/dere pisi|
kirlangic:kırlangıç|KIRLANGIÇ (DENİZ)
iskorpit:iskorpit|ISKORPIT (DENİZ)
lipsoz:lipsoz|
eskina:eşkina|
minekop:minekop|
izmarit:izmarit/izmarit, menekşe|IZMARIT (DENİZ)
kupes:|KUPEZ (DENİZ)
sinarit:|SİNARİT (DENİZ)
akya:|AKYA (DENİZ)
yaziliorkinos:|YAZILIORKINOS(DENİZ)
lagos:|LAHOZ (DENİZ)
kalamar:kalamar/kalamar, bülbüliye|KALAMAR (DENİZ)/YABANİ KALAMAR
supya:sübye|SÜBYE (DENİZ)
ahtapot:|AHTOPOT (DENİZ)
sariagiz:|GRANYOZ (DENİZ)
sudak:sudak|
gumus:gümüş|
"""


def load(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60).read()


def fetch(cache):
    cache.mkdir(parents=True, exist_ok=True)
    page = html.unescape(load(IST).decode("utf-8", "replace"))
    todo = [(cache / f"ist{t[:4]}.pdf", urllib.parse.quote(u, safe=":/_.")) for u, t in re.findall(r'href="(https://tarim[^"]+\.pdf)" title="(\d{4} Yılı G[^"]+Ort[^"]+)"', page)]
    for p in json.loads(load(IZM))["result"]["results"]:
        if "Balık Hal" in p["title"]:
            todo += [(cache / ("izm-" + r["url"].split("/")[-1]), r["url"]) for r in p["resources"] if r["url"].endswith(".csv")]
    todo = [x for x in todo if not x[0].exists()]
    with concurrent.futures.ThreadPoolExecutor(4) as e:
        for f, b in zip((x[0] for x in todo), e.map(lambda x: load(x[1]), todo)):
            f.write_bytes(b)


def table(pdf):
    """name → 12 monthly kilograms. The quantity is the first number under each month's name, its price the second."""
    lines = subprocess.run(["pdftotext", "-tsv", pdf, "-"], capture_output=True, text=True, check=True).stdout.splitlines()[1:]
    words = [(p[1], float(p[6]), float(p[7]), float(p[8]), float(p[9]), p[11]) for p in (l.split("\t") for l in lines) if len(p) > 11 and p[11] and not p[11].startswith("###")]
    out = {}
    for page in {w[0] for w in words}:
        ws = [w for w in words if w[0] == page]
        head = {}
        for w in ws:
            n = w[5].upper()
            if n in MONTHS and (n not in head or w[2] < head[n][1]):
                head[n] = w[1] + w[3] / 2, w[2]
        if len(head) < 12:
            continue
        c = [head[m][0] for m in MONTHS]
        edge = [(a + b) / 2 for a, b in zip(c, c[1:])]
        edge = [2 * c[0] - edge[0], *edge, 2 * c[11] - edge[-1]]
        rows = []
        for w in sorted(ws, key=lambda w: w[2] + w[4] / 2):
            y = w[2] + w[4] / 2
            if rows and abs(rows[-1][0] - y) < 1.6:
                rows[-1][1].append(w)
            else:
                rows.append((y, [w]))
        for _, r in rows:
            r.sort(key=lambda w: w[1])
            name = " ".join(w[5] for w in r if w[1] + w[3] < edge[0] + 2 and not re.fullmatch(r"\d+|[A-Z]{3}\d?", w[5])).replace("İ", "i").replace("I", "ı").lower()
            kg = []
            for a, b in zip(edge, edge[1:]):
                n = [w[5] for w in r if a - 1 <= w[1] + w[3] / 2 < b and re.fullmatch(r"[\d.]+(,\d+)?", w[5])]
                kg.append(float(n[0].replace(".", "").replace(",", ".")) if n else 0)
            if name and sum(kg):
                out[name] = [a + b for a, b in zip(out.get(name, [0] * 12), kg)]
    return out


def ranks(v):
    return [sum(x < y for x in v) + (sum(x == y for x in v) - 1) / 2 for y in v]


def alike(a, b):
    try:
        return st.correlation(ranks(a), ranks(b))
    except st.StatisticsError:
        return 0


def summed(year, names):
    return [sum(year.get(n, [0] * 12)[m] for n in names) for m in range(12)]


def istanbul(tables, names, least=5):
    """(12 numbers, how alike the years are, best year over worst, tonnes a year)"""
    v = {y: summed(t, names) for y, t in tables.items()}
    v = {y: x for y, x in v.items() if sum(x) > 500}
    if len(v) < least:
        return None
    share = [[a / sum(x) for a in x] for x in v.values()]
    med = [st.median(s[m] for s in share) for m in range(12)]
    late = [sum(x) for y, x in v.items() if y >= 2014]
    return [m / max(med) for m in med], st.mean(alike(s, med) for s in share), max(late) / min(late), st.mean(late) / 1000


def izmir(cache, names):
    """id → (12 numbers, days with the fish)"""
    of = {n: i for i, l in names.items() for n in l}
    days = collections.defaultdict(lambda: collections.defaultdict(list))
    for f in cache.glob("izm-*.csv"):
        for l in f.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            p = l.split(";")
            if len(p) < 7 or not re.match(r"20(09|1\d|2\d)-", p[0]):
                continue
            try:
                price = float(p[6].replace(",", "."))
            except ValueError:
                continue
            n = p[2].strip()
            if price > 0:
                days[p[0][:10]]["farmed" if "KÜLTÜR" in n and ("LEVREK" in n or "PURA" in n) else of.get(n)].append(price)
    days = {d: x for d, x in days.items() if len(x) >= 12 and "farmed" in x}
    out = {}
    for i in names:
        there = [st.mean(i in x for d, x in days.items() if int(d[5:7]) == m) for m in range(1, 13)]
        by = collections.defaultdict(lambda: collections.defaultdict(list))
        for d, x in days.items():
            if i in x:
                by[d[:4]][int(d[5:7]) - 1].append(st.mean(x[i]) / st.mean(x["farmed"]))
        rel = [[] for _ in range(12)]
        for mm in by.values():
            if len(mm) > 5:
                mean = st.mean(st.median(v) for v in mm.values())
                for m, v in mm.items():
                    rel[m].append(st.median(v) / mean)
        v = [t / st.median(r) if r else 0 for t, r in zip(there, rel)]
        if max(v) and max(there) > .3:
            out[i] = [x / max(v) for x in v]
    print("İzmir:", len(days), "market days")
    return out


def main():
    cache = Path(sys.argv[1])
    fetch(cache)
    names = {i: [[n for n in p.split("/") if n] for p in l.split("|")] for i, l in (r.split(":") for r in NAMES.strip().splitlines())}
    tables = {y: table(cache / f"ist{y}.pdf") for y in YEARS}
    west = izmir(cache, {i: n[1] for i, n in names.items() if n[1]})
    out = {}
    for i, (a, _) in names.items():
        e = {}
        if a and (r := istanbul(tables, a)):
            e["istanbul"], e["years"], e["swing"], e["tonnes"] = [round(x, 2) for x in r[0]], round(r[1], 2), round(r[2], 1), round(r[3], 1)
        if i in west:
            e["izmir"] = [round(x, 2) for x in west[i]]
        out[i] = e
    (Path(__file__).parent / "market.json").write_text("{\n" + ",\n".join(f'"{i}": {json.dumps(e)}' for i, e in out.items()) + "\n}\n")
    print(len(out), "fish")


if __name__ == "__main__":
    main()
