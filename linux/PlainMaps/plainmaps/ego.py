"""EGO (Ankara) publishes its timetables only as web pages. Reads them, and places the stops with OpenStreetMap's stops,
which carry EGO's stop numbers as "ref". Port of Ego.kt."""
from array import array
from concurrent.futures import ThreadPoolExecutor
import re
import time

from . import geo, native, net
from .gtfs import SHAPE_TOL, Pattern, Transit
from .lang import tr
from .text import norm, plain, title

PAGE = "https://www.ego.gov.tr/tr/hareketsaatleri"
POST = "https://www.ego.gov.tr/tr/HareketSaatleri"
NOTICES = "https://www.ego.gov.tr/tr/duyurular"
DAY_MASKS = (0x1F, 1 << 5, 1 << 6)  # weekdays, Saturday, Sunday


class Line:
    def __init__(self, code, name, minutes, times, stops):
        self.code, self.name, self.minutes = code, name, minutes
        self.times = times  # departures (seconds) on weekdays, Saturday, Sunday
        self.stops = stops  # (EGO stop number, name) in riding order

    def departures(self):
        return [(m, t) for m, ts in zip(DAY_MASKS, self.times) for t in ts]


def line_codes(page):
    a = page.find('id="hat_liste_otobus"')
    if a < 0:
        return []
    b = page.find("</select>", a)
    return [c.strip() for c in re.findall(r'<option value="([^"]*)"', page[a:b if b > 0 else None]) if c.strip() not in ("", "0")]


def after_midnight(ts):
    """A column that runs past midnight ("… 23:45, 00:15") lists the late trips last: they belong to the same service day (24:15)."""
    out, off = [], 0
    for t in ts:
        if out and t + off < out[-1] - 43_200:
            off += 86_400
        out.append(t + off)
    return out


def parse_line(code, page):
    """One line's page, or None if it has no stops."""
    def value(key):
        m = re.search(rf'<td class="key">\s*{re.escape(key)}\s*</td>\s*<td[^>]*>[^<]*</td>\s*<td>(.*?)</td>', page, re.S)
        return plain(m[1]) if m else ""

    def table(mark):
        a = page.find(mark)
        b = page.find("</table>", a)
        return page[a:b if b > 0 else None] if a >= 0 else ""

    times = [after_midnight([int(h) * 3600 + int(m) * 60 for h, m in re.findall(r"(\d{1,2}):(\d{2})", c)])
             for c in re.findall(r'<td class="hs-times">(.*?)</td>', table('class="hs-table"'), re.S)]
    stops = []
    for row in re.findall(r"<tr>(.*?)</tr>", table("route-table"), re.S):
        c = [plain(x) for x in re.findall(r"<td>(.*?)</td>", row, re.S)]
        if len(c) >= 3 and c[1]:
            stops.append((c[1], c[2]))
    minutes = re.search(r"\d+", value("Süresi"))
    return Line(code, value("Hat Adı"), int(minutes[0]) if minutes else 0, (times + [[], [], []])[:3], stops) if len(stops) > 1 else None


def fetch_line(code):
    for k in range(3):
        try:
            return parse_line(code, net.form(POST, hat_no1=code))
        except OSError:
            if k == 2:
                raise
            time.sleep(1.5 * (k + 1))


def fetch_lines(progress):
    """Every line, three at a time to go easy on ego.gov.tr."""
    codes = line_codes(net.request(PAGE).decode("utf-8", "replace"))
    if not codes:
        raise OSError(tr("EGO's timetable page lists no lines", "EGO saat sayfasında hat yok"))
    failed = []

    def one(c):
        try:
            return fetch_line(c)
        except OSError:
            failed.append(c)

    out = []
    with ThreadPoolExecutor(3) as pool:
        for i, l in enumerate(pool.map(one, codes)):
            progress(i + 1, len(codes))
            if l:
                out.append(l)
    if len(failed) > len(codes) / 2:
        raise OSError(tr(f"ego.gov.tr did not answer for most lines ({len(failed)} of {len(codes)}). Try again later.",
                         f"ego.gov.tr hatların çoğu için yanıt vermedi ({len(failed)} / {len(codes)}). Daha sonra yeniden deneyin."))
    return out


def _around(stops, k, pos):
    """The nearest placed stops before and after stop [k] of a line: their positions and places in the line."""
    p = next((i for i in range(k - 1, -1, -1) if stops[i][0] in pos), -1)
    n = next((i for i in range(k + 1, len(stops)) if stops[i][0] in pos), -1)
    return pos[stops[p][0]] if p >= 0 else None, pos[stops[n][0]] if n >= 0 else None


def place(lines, osm):
    """EGO stop number → (lat, lon). [osm]: (ref, name, lat, lon). First by number, then by the same name near the stop's
    placed neighbours. A number that exists in two towns goes to the copy nearest to its neighbours."""
    cands, pos, unsure, names = {}, {}, {}, {}
    for ref, name, la, lo in osm:
        for r in (ref or "").split(";"):
            if r.strip():
                cands.setdefault(r.strip(), []).append((la, lo))
        if name:
            names.setdefault(norm(name), []).append((la, lo))
    for k, l in cands.items():
        if all(geo.dist(*p, *l[0]) < 2000 for p in l):
            pos[k] = l[0]
        else:
            unsure[k] = l
    for _ in range(2 if unsure else 0):
        for l in lines:
            for k, (no, _n) in enumerate(l.stops):
                if no not in pos and no in unsure:
                    near = [p for p in _around(l.stops, k, pos) if p]
                    if near:
                        pos[no] = min(unsure[no], key=lambda c: min(geo.dist(*c, *p) for p in near))
    for k, l in unsure.items():
        pos.setdefault(k, l[0])
    for _ in range(3):
        for l in lines:
            for k, (no, name) in enumerate(l.stops):
                if no in pos:
                    continue
                a, b = _around(l.stops, k, pos)
                if not a and not b:
                    continue
                mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) if a and b else a or b
                reach = (geo.dist(*a, *b) / 2 if a and b else 0) + 700
                near = [(d, p) for p in names.get(norm(name), ()) if (d := geo.dist(*mid, *p)) <= reach]
                if near:
                    pos[no] = min(near)[1]
    return pos


def extent(lines, pos):
    """The box of every placed stop with a neighbour within 15 km on its line: a wrong match far away can't stretch the map."""
    good = []
    for l in lines:
        ps = [pos[s[0]] for s in l.stops if s[0] in pos]
        for a, b in zip(ps, ps[1:]):
            if geo.dist(*a, *b) < 15_000:
                good += a, b
    return geo.bbox(good)


def _nearest(line, la, lo):
    return min(range(len(line) // 2), key=lambda i: ((line[2 * i] - lo) * 0.76) ** 2 + (line[2 * i + 1] - la) ** 2)


def _along(line, f):
    """The point (lat, lon) at fraction [f] of a line's length."""
    n = len(line) // 2
    d = [0.0]
    for i in range(1, n):
        d.append(d[-1] + geo.dist(line[2 * i - 1], line[2 * i - 2], line[2 * i + 1], line[2 * i]))
    want = d[-1] * f
    i = next((i for i in range(1, n) if d[i] >= want), n - 1)
    if i < 1:
        return line[1], line[0]
    t = (want - d[i - 1]) / (d[i] - d[i - 1]) if d[i] > d[i - 1] else 0.0
    return line[2 * i - 1] + (line[2 * i + 1] - line[2 * i - 1]) * t, line[2 * i - 2] + (line[2 * i] - line[2 * i - 2]) * t


def _between(shapes, a, b):
    """The part of a line's own shape from stop [a] to stop [b], if both lie near it."""
    for s in shapes:
        if len(s) < 4:
            continue
        i, j = _nearest(s, *a), _nearest(s, *b)
        if i == j or geo.dist(*a, s[2 * i + 1], s[2 * i]) > 150 or geo.dist(*b, s[2 * j + 1], s[2 * j]) > 150:
            continue
        ks = range(i, j + 1) if i < j else range(i, j - 1, -1)
        return array("d", (v for k in ks for v in (s[2 * k], s[2 * k + 1])))
    return None


def follow(lines, pos, shapes, roads):
    """Follows each line between its placed stops: its OpenStreetMap route shape, else the streets. Stops still without a
    position are spread along that way, and lines without a shape get it as theirs. Both dicts are extended."""
    for l in lines:
        st, own, way = l.stops, shapes.get(l.code), array("d")
        known = [i for i, s in enumerate(st) if s[0] in pos]
        for i, j in zip(known, known[1:]):
            a, b = pos[st[i][0]], pos[st[j][0]]
            seg = _between(own, a, b) if own else None
            d = geo.dist(*a, *b)
            if seg is None and d > 30:
                p = roads.path(a, b, 3 * d + 400)
                seg = p and array("d", (a[1], a[0])) + p + array("d", (b[1], b[0]))
            seg = seg or array("d", (a[1], a[0], b[1], b[0]))
            for k in range(i + 1, j):
                pos.setdefault(st[k][0], _along(seg, (k - i) / (j - i)))
            way += seg[2:] if way else seg
        if not own and len(way) >= 4:
            shapes[l.code] = [native.simplify(way, SHAPE_TOL)]


def base(code):
    """"102-1" → "102": EGO numbers directions and variants with a suffix."""
    return code.split("-")[0].strip() or code


def to_transit(lines, pos, shapes):
    t, index = Transit(), {}
    for l in lines:
        st = []
        for no, name in l.stops:
            if no in pos:
                if no not in index:
                    index[no] = len(t.stops)
                    t.stops.append((no, title(name), *pos[no]))
                if not st or st[-1] != index[no]:
                    st.append(index[no])
        if len(st) < 2:
            continue
        b = base(l.code)
        t.routes.append((b, title(l.name), l.code))
        suffix = l.code.partition("-")[2]
        p = Pattern(len(t.routes) - 1, st, 1 if suffix.isdigit() and int(suffix) % 2 == 0 else 0)  # "-2", "-4" … are usually the way back
        end = next((x.strip() for x in reversed(l.name.split("-")) if x.strip()), l.stops[-1][1])
        p.heads[title(end) + (f" ({l.code})" if l.code != b else "")] = 1
        p.trips = [(d, s, l.minutes * 60) for d, s in l.departures()]
        t.patterns.append(p)
        if l.code in shapes:
            t.shapes[l.code] = shapes[l.code]
    t.measure()
    return t


def notice_refs(text):
    """The lines an announcement is about: "434-458 …" → 434, 458; "102-1 …" → 102-1, 102; stop notices → "durak:12345"."""
    m = re.match(r"(\d{4,6})\s+NUMARALI", text.strip(), re.I)
    if m:
        return ["durak:" + m[1]]
    m = re.match(r"[\d\s,/\-–]+", text.strip())
    refs = []
    for part in re.split(r"[\s,/–]+", m[0]) if m else ():
        sub, i = [x for x in part.split("-") if x], 0
        while i < len(sub):
            a = sub[i]
            if i + 1 < len(sub) and len(sub[i + 1]) <= 2 <= len(a):  # a short piece after a line number is its variant
                refs += f"{a}-{sub[i + 1]}", a
                i += 2
            else:
                refs += [a] if len(a) >= 2 else []
                i += 1
    return list(dict.fromkeys(refs))


def parse_notices(page):
    """(refs, title, date) of every announcement."""
    out = []
    for b in re.findall(r'<div class="duyuru-info">(.*?)</a>', page, re.S):
        t, d = re.search(r'<div class="title">(.*?)</div>', b, re.S), re.search(r'<span class="date">(.*?)</span>', b, re.S)
        if t:
            out.append((notice_refs(plain(t[1])), plain(t[1]), plain(d[1]) if d else ""))
    return out
