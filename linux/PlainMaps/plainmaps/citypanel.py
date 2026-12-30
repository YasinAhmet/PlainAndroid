"""The map mode's pages: stops, lines, timetables, places, journeys and the cities to download."""
import json
import time

from gi.repository import Adw, Gdk, GLib, Gtk

from . import cities, geo, lang, osm, router, style
from .overture import TR as MORE_TR
from .db import HAIL, Mode, Times, mode_color, mode_name
from .lang import tr
from .mapview import Dot, Line
from .text import norm
from .widgets import badge, bar, bg, button, dot, dropdown, label, note, row, section, spinner

GREEN, RED = 0x66BB6A, 0xEF5350
LEGS = (0xE8A447, 0x4FC3F7, 0xAED581, 0xF06292)
_TR = {"Restaurant": "Restoran", "Cafe": "Kafe", "Fast food": "Hızlı yemek", "Bar": "Bar", "Pub": "Pub", "Pharmacy": "Eczane", "Hospital": "Hastane", "Clinic": "Klinik",
       "Doctors": "Doktor", "Dentist": "Diş hekimi", "Veterinary": "Veteriner", "Bank": "Banka", "Atm": "ATM", "Fuel": "Akaryakıt", "Taxi": "Taksi", "Bus station": "Otogar",
       "Ferry terminal": "İskele", "Place of worship": "İbadet yeri", "School": "Okul", "University": "Üniversite", "College": "Yüksekokul", "Kindergarten": "Anaokulu",
       "Library": "Kütüphane", "Post office": "Postane", "Police": "Polis", "Fire station": "İtfaiye", "Townhall": "Belediye", "Courthouse": "Adliye",
       "Community centre": "Toplum merkezi", "Toilets": "Tuvalet", "Marketplace": "Pazar yeri", "Cinema": "Sinema", "Theatre": "Tiyatro", "Supermarket": "Süpermarket",
       "Convenience shop": "Bakkal", "Bakery": "Fırın", "Hairdresser shop": "Kuaför", "Clothes shop": "Giyim", "Hotel": "Otel", "Museum": "Müze", "Attraction": "Gezi yeri",
       "Viewpoint": "Manzara", "Information": "Bilgi noktası", "Park": "Park", "Garden": "Bahçe", "City": "Şehir", "Town": "İlçe / kasaba", "Suburb": "Semt", "Quarter": "Mahalle", "Neighbourhood": "Mahalle",
       "Village": "Köy", "Hamlet": "Mezra", "Island": "Ada", "Station": "İstasyon", "Sports centre": "Spor merkezi", "Stadium": "Stadyum", "Playground": "Oyun alanı"}
_TR.update(MORE_TR)
_INFO = (("opening_hours", "Hours", "Saatler"), ("phone", "Phone", "Telefon"), ("contact:phone", "Phone", "Telefon"), ("website", "Website", "Web sitesi"),
         ("contact:website", "Website", "Web sitesi"), ("email", "E-mail", "E-posta"), ("cuisine", "Cuisine", "Mutfak"), ("operator", "Operator", "İşletmeci"),
         ("brand", "Brand", "Marka"), ("wheelchair", "Wheelchair", "Tekerlekli sandalye"), ("internet_access", "Internet", "İnternet"),
         ("name:en", "Name in English", "İngilizce adı"), ("source", "Source", "Kaynak"), ("religion", "Religion", "Din"), ("denomination", "Denomination", "Mezhep"), ("description", "Description", "Açıklama"), ("population", "Population", "Nüfus"))


def kind(s):
    return _TR.get(s, s) if lang.turkish() else s


def day_now():
    t = time.localtime()
    return t.tm_hour * 3600 + t.tm_min * 60 + t.tm_sec, t.tm_wday


def day_name(ts):
    """The day of a time, for people."""
    t, days = time.localtime(ts), round((time.mktime(time.localtime(ts)[:3] + (12, 0, 0, 0, 0, -1)) - time.mktime(time.localtime()[:3] + (12, 0, 0, 0, 0, -1))) / 86_400)
    if days in (-1, 0, 1):
        return (tr("Today", "Bugün"), tr("Tomorrow", "Yarın"), tr("Yesterday", "Dün"))[days]
    return tr(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[t.tm_wday], ("Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz")[t.tm_wday]) + time.strftime(" %d.%m", t)


def at_day(sec):
    """A time counted from midnight of the day asked for, which may lie on the days next to it."""
    return Times.clock(sec) + (tr(" the next day", " (ertesi gün)") if sec >= 86_400 else tr(" the day before", " (önceki gün)") if sec < 0 else "")


def lasting(sec):
    m = max(1, round(sec / 60))
    return tr(f"{m} min", f"{m} dk") if m < 60 else tr(f"{m // 60} h {m % 60} min", f"{m // 60} sa {m % 60} dk")


class CityPanel:
    """Pages for [panel]; [win] has the map view and the opened cities."""

    def __init__(self, win, panel):
        self.win, self.p, self.view = win, panel, win.view
        self.a = self.b = None  # the journey's ends: (lat, lon, name)
        self.picking = None  # "a" or "b": the next click on the map sets it
        self.when, self.at = "now", None  # or "leave", "arrive" with a time (seconds since the epoch)
        self.net_for = None
        self.job = None  # the progress shown now: (city, bar, label)

    @property
    def stores(self):
        return self.win.stores

    def many(self):
        return len(self.stores) > 1

    # ---------------------------------------------------------------- first page
    def home(self):
        self.view.overlay()
        self.view.set_mark()
        self.p._clear(self.p.top)
        self._start()

    def kind_name(self, h):
        """What a search result is, in the chosen language."""
        return kind(h.sub) if h.kind == "place" else h.sub

    @staticmethod
    def nearest_of_kind(h, hits, q):
        """For "eczane", the nearest pharmacy rather than one that is called just that."""
        if not h or h.kind == "line":
            return h
        n = norm(q)
        return min((x for x in hits if x.kind == "place" and n in (norm(x.sub), norm(_TR.get(x.sub, "")))), key=lambda x: x.dist, default=h)

    def _cities_button(self):
        return button(tr("Offline cities…", "Çevrimdışı şehirler…"), lambda: self.p.show(self.city_list), "folder-download-symbolic")

    def _start(self):
        p = self.p
        p.fill(bar(button(tr("Journey", "Yolculuk"), lambda: self.p.show(self.route), "mail-forward-symbolic", css=("suggested-action",)) if self.stores else None, self._cities_button()))
        favs = self.win.settings["favs"]
        if favs and self.stores:
            p.add(section(tr("My journeys", "Yolculuklarım")))
            for f in favs:
                rm = button(icon="user-trash-symbolic", tip=tr("Remove", "Kaldır"), css=("flat", "circular"), on_click=lambda f=f: self._unsave(f))
                p.add(row(f["name"], f["lines"].replace(">", " › "), dot(style.ACCENT), rm, lambda f=f: self.open_fav(f)))
        self.win.places.home(p)
        if self.stores:
            self.win.finders["map"].packs.home(p)
            live = [s for s in self.stores if s.meta.get("live_at")]
            p.add(note(tr("Click a stop, a place or anywhere on the map. Right-click for a journey from or to there.",
                          "Bir durağa, bir yere ya da haritada herhangi bir noktaya tıklayın. Oradan ya da oraya yolculuk için sağ tıklayın.")))
            for s in live:
                n = s.q("SELECT count(DISTINCT ref) FROM notice WHERE ref NOT LIKE 'durak:%'")[0][0]
                p.add(note(tr(f"{s.city.label}: {n} lines with announcements ({self.ago(s.meta['live_at'])})", f"{s.city.label}: duyurusu olan {n} hat ({self.ago(s.meta['live_at'])})")))
        else:
            p.add(note(tr("The street map below is loaded as you look at it and kept for later. Download a city to have its whole map, bus, metrobus, metro and ferry lines, stops, timetables and places without a connection.",
                          "Alttaki sokak haritası baktıkça yüklenir ve sonrası için saklanır. Bir şehri indirirseniz haritasının tamamı, otobüs, metrobüs, metro ve vapur hatları, durakları, saatleri ve yerleri bağlantısız da çalışır.")))

    @staticmethod
    def ago(ts):
        h = (time.time() - int(ts)) / 3600
        return tr("just now", "az önce") if h < 1 else tr(f"{int(h)} h ago", f"{int(h)} saat önce") if h < 48 else tr(f"{int(h / 24)} days ago", f"{int(h / 24)} gün önce")

    # ---------------------------------------------------------------- clicks on the map
    def tapped(self, lat, lon):
        if self.picking:
            return self.set_end(self.picking, lat, lon)
        z, m = self.view.zoom, self.view.meters_per_px()
        for s in self.stores:
            if not geo.inside(s.area, lat, lon):
                continue
            near = [(d, x) for d, x in s.stops_near(lat, lon, 16 * m, 10) if z >= (15 if x.mode in (Mode.BUS, Mode.DOLMUS) else 12) and self._shown(x)]
            if near:
                return self.p.show(self.stop, s, near[0][1].id)
        if z >= 16.75:
            best = min(((d, s, x) for s in self.stores for d, x in s.places_near(lat, lon, 12 * m, 1, z >= 17.75)), key=lambda x: x[0], default=None)
            if best:
                return self.p.show(self.place, best[1], best[2].id)
        self.point(lat, lon)

    def _shown(self, x):
        """A dolmuş stop that is hidden on the map is not what was clicked."""
        return x.mode != Mode.DOLMUS or not {"dolmus", "stops"} & set(self.win.settings["hidden"])

    def set_end(self, which, lat, lon, name=None):
        setattr(self, which, (lat, lon, name or self._name(lat, lon)))
        self.picking = None
        if self.p.pages[-1][0] == self.route:
            self.p.again()
        else:
            self.p.show(self.route)

    def _name(self, lat, lon):
        """The nearest stop's name, else the coordinates."""
        near = min(((d, x.name) for s in self.stores for d, x in s.stops_near(lat, lon, 400, 1)), default=None)
        return tr(f"Near {near[1]}", f"{near[1]} yakını") if near else f"{lat:.5f}, {lon:.5f}"

    def _actions(self, lat, lon, name, ref=""):
        """The buttons every place has."""
        def copy():
            Gdk.Display.get_default().get_clipboard().set(f"{lat:.6f}, {lon:.6f}")
            self.win.toast(tr("Coordinates copied", "Koordinatlar kopyalandı"))

        def link():
            Gdk.Display.get_default().get_clipboard().set(f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=17/{lat:.6f}/{lon:.6f}")
            self.win.toast(tr("Link copied", "Bağlantı kopyalandı"))
        return bar(button(tr("From here", "Buradan"), lambda: self.set_end("a", lat, lon, name)) if self.stores else None,
                   button(tr("To here", "Buraya"), lambda: self.set_end("b", lat, lon, name)) if self.stores else None,
                   self.win.places.button(lat, lon, name, ref),
                   button(icon="edit-copy-symbolic", tip=tr("Copy coordinates", "Koordinatları kopyala"), on_click=copy),
                   button(icon="insert-link-symbolic", tip=tr("Copy a map link", "Harita bağlantısını kopyala"), on_click=link))

    # ---------------------------------------------------------------- any point
    def point(self, lat, lon, name=None, more=None, move=False):
        self.p.show(self._point, lat, lon, name, more)
        if move:
            self.view.go(lat, lon, max(self.view.zoom, 16))

    def _point(self, lat, lon, name, more):
        p = self.p
        p.head(name or tr("Around here", "Burada"), more or f"{lat:.5f}, {lon:.5f} · {geo.plus_code(lat, lon)}")
        self.view.set_mark(lat, lon)
        here = [s for s in self.stores if geo.inside(s.area, lat, lon)]
        far = self.win.settings["near"]
        self.view.overlay(circle=(lat, lon, far) if here else None)
        p.fill(self._actions(lat, lon, name), self.win.places.card(lat, lon))
        if not here:
            c = self.win.city_at(lat, lon)
            if c:
                p.add(note(tr(f"Download {c.label} to see the stops, lines and places here.", f"Buradaki duraklar, hatlar ve yerler için {c.label} şehrini indirin.")), self._cities_button())
            return
        t = p.token
        g = Adw.ToggleGroup(css_classes=["flat", "kinds"], homogeneous=True, margin_top=6, tooltip_text=tr("How far to look for lines and stops", "Hat ve duraklara ne kadar uzağa bakılsın"))
        for m in (100, 200, 300, 400):
            g.add(Adw.Toggle(name=str(m), label=f"{m} m"))
        g.set_active_name(str(far))
        g.connect("notify::active-name", lambda *_: (self.win.settings.__setitem__("near", int(g.get_active_name())), GLib.idle_add(lambda: p.again() and False)))
        p.add(g)

        def load():
            stops, lines, places = [], self.lines_near(here, lat, lon, far), []
            for s in here:
                stops += [x for x in s.stops_near(lat, lon, far, 120, True) if x[1].name != HAIL]
                places += s.places_near(lat, lon, 250, 30)
            return sorted(stops, key=lambda x: x[0]), lines, sorted(places, key=lambda x: x[0])

        def done(r, err):
            if t != p.token:
                return
            stops, lines, places = r or ([], [], [])
            if lines:
                self._web(lines, (lat, lon, far))
                p.add(*self._line_rows(lines, far))
            seen = set()
            if stops:
                p.add(section(tr("Stops", "Duraklar")))
            for d, x in stops:
                if (x.name, x.mode) not in seen and len(seen) < 12:
                    seen.add((x.name, x.mode))
                    p.add(row(x.name, mode_name(x.mode), dot(mode_color(x.mode)), label(geo.fmt(d), "sub"), lambda x=x: p.show(self.stop, x.store, x.id, True)))
            if places:
                p.add(section(tr("Places", "Yerler")))
            for d, x in places[:20]:
                p.add(row(x.title, kind(x.label), dot(osm.CAT_COLORS[x.cat]), label(geo.fmt(d), "sub"), lambda x=x: p.show(self.place, x.store, x.id, True)))
            if err or not (lines or stops or places):
                p.add(note(err or tr("No stops or places close by.", "Yakında durak ya da yer yok.")))
        bg(load, done)

    def lines_near(self, stores, lat, lon, r):
        """[(metres, store, variant, stop, next departures, how many are known)] of every line and direction within [r], from its nearest stop. Off the main thread."""
        now, day = day_now()
        out = []
        for s in stores:
            by = {x.id: (d, x) for d, x in s.stops_near(lat, lon, r, 120, True)}
            found = {}
            for st, v, i in s.serving(by) if by else ():
                v = s.variant(v)
                if v and (i < len(v.stops) - 1 or v.mode not in (*Mode.BUSES, Mode.DOLMUS)):  # else it ends here
                    found.setdefault((v.line, v.head), []).append((by[st][0], st, v, i))
            for l in found.values():
                d, st, v, _ = min(l, key=lambda x: (x[0], -x[2].ntrips))
                at = {t for _, q, w, i in l if q == st and w.ntrips for t in Times.next(s.trips(w.id), w.dists, i, now, day, 4)}
                out.append((d, s, v, by[st][1], sorted(at)[:4], any(w.ntrips for _, q, w, _ in l if q == st)))
        return sorted(out, key=lambda x: (x[2].mode in (Mode.BUS, Mode.DOLMUS), x[0], len(x[2].ref), x[2].ref))

    @staticmethod
    def departures(at, now, shown=3):
        """The first [shown] of [at], which was asked for one more: without that one the last of them is the day's last."""
        return " · ".join(Times.mins(t, now) + (tr(" (last)", " (son)") if i == len(at) - 1 and len(at) <= shown else "") for i, t in enumerate(at[:shown]))

    def _leaves(self, v, at, known, now):
        return self.departures(at, now) if at else tr("leaves when full", "dolunca kalkar") if v.anywhere else tr("no timetable offline", "çevrimdışı saat yok") if not known else tr("no more today", "bugün sefer kalmadı")

    def _line_rows(self, lines, r):
        now, more = day_now()[0], Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        def one(x):
            d, s, v, st, at, known = x
            return row("→ " + (v.head or v.name), f"{self._leaves(v, at, known, now)}\n{st.name if st.name != HAIL else s.where(st)}, {geo.fmt(d)}", badge(v.ref, v.color), None, lambda: self.p.show(self.line, s, v.id, st.id))
        out = [section(tr(f"Lines within {r} m ({len(lines)})", f"{r} m içindeki hatlar ({len(lines)})")), *(one(x) for x in lines[:10])]
        if len(lines) > 10:
            b = button(tr(f"{len(lines) - 10} more…", f"{len(lines) - 10} tane daha…"), css=("flat",))
            b.connect("clicked", lambda *_: (b.set_visible(False), [more.append(one(x)) for x in lines[10:80]]))
            out += [b, more]
        return out

    def _web(self, lines, circle=None):
        """Draws the nearest lines."""
        seen = {}
        for _, s, v, *_ in lines:
            seen.setdefault((s, v.line), v)
        self.view.overlay([Line(s.geometry(v), v.color, 2.5, casing=False, alpha=0.55) for (s, _), v in list(seen.items())[:12]], circle=circle)

    def _chip(self, s, v, stop=None):
        b = Gtk.Button(child=badge(v.ref, v.color), css_classes=["flat", "chip"], tooltip_text=v.name or v.head)
        b.connect("clicked", lambda *_: self.p.show(self.line, s, v.id, stop))
        return b

    # ---------------------------------------------------------------- a stop
    def stop(self, s, id, move=False):
        p = self.p
        x = s.stop(id)
        if not x:
            return p.back()
        name, ref = s.where(x), f"stop:{s.city.id}:{id}"
        p.head(x.name if name == x.name or x.name != HAIL else name[:1].upper() + name[1:], mode_name(x.mode) + (f" · {x.code}" if x.code else "") + (f" · {s.city.label}" if self.many() else ""), dot(mode_color(x.mode), 14))
        self.view.set_mark(x.lat, x.lon)
        if move and p.pages[-1][1][-1:] == (True,):
            self.view.go(x.lat, x.lon, max(self.view.zoom, 16))
            p.pages[-1][1] = s, id  # only when it is opened
        now, day = day_now()
        p.fill(self._actions(x.lat, x.lon, name, ref), self.win.places.card(x.lat, x.lon, ref))
        for n in self._notices(s, "durak:" + x.code) if x.code else ():
            p.add(n)
        rows, seen, geoms = [], set(), []
        for _, v, i in s.serving([id]):
            v = s.variant(v)
            if i >= len(v.stops) - 1 and v.mode in (*Mode.BUSES, Mode.DOLMUS):
                continue  # it ends here
            at = Times.next(s.trips(v.id), v.dists, i, now, day, 4) if v.ntrips else []
            rows.append((at[0] if at else 1e9 if v.ntrips else 5e8, v, at))
            if v.line not in seen and len(geoms) < 14:
                geoms.append(Line(s.geometry(v), v.color, 2.5, casing=False, alpha=0.55))
            seen.add(v.line)
        self.view.overlay(geoms, fade=bool(geoms))
        # one row per line and direction: variants of a line share it
        merged = {}
        for k, v, at in sorted(rows, key=lambda r: (r[0], len(r[1].ref), r[1].ref)):
            m = merged.setdefault((v.line, v.head), (v, set()))
            m[1].update(at)
        p.add(section(tr("Departures", "Kalkışlar")))
        for v, at in merged.values():
            at = sorted(at)[:4]
            if at:
                sub = self.departures(at, now)
            else:
                sub = tr("leaves when full, no published times", "dolunca kalkar, yayımlanmış saati yok") if v.anywhere else tr("no timetable offline", "çevrimdışı saat yok") if not v.ntrips else tr("no more today", "bugün sefer kalmadı")
            warn = Gtk.Image(icon_name="dialog-warning-symbolic", css_classes=["warn"], tooltip_text=tr("Has an announcement", "Duyurusu var")) if self._noticed(s, v.ref) else None
            p.add(row("→ " + (v.head or v.name), sub, badge(v.ref, v.color), warn, lambda v=v: p.show(self.line, s, v.id, id)))
        if not merged:
            p.add(note(tr("No line departs here.", "Buradan kalkan hat yok.")))
        if any(v.ntrips for v, _ in merged.values()):
            p.add(note(tr("Times between the ends of a line are estimated from its timetable.", "Hattın iki ucu arasındaki saatler, tarifeye göre tahmindir.")))
        p.refresh = p.again

    def _notices(self, s, ref):
        try:
            r = s.q("SELECT kind,at,msg FROM notice WHERE ref=?", ref)
        except Exception:  # no small sync yet
            return []
        return [note("⚠ " + " · ".join(x for x in (k, at) if x) + "\n" + msg, "warn") for k, at, msg in r]

    def _noticed(self, s, ref):
        if not hasattr(s, "noticed"):
            try:
                s.noticed = {r for r, in s.q("SELECT DISTINCT ref FROM notice")}
            except Exception:
                s.noticed = set()
        return ref in s.noticed

    # ---------------------------------------------------------------- a line
    def open_line(self, s, line):
        vs = s.variants(line)
        if vs:
            self.p.show(self.line, s, vs[0].id, None, True)

    def line(self, s, vid, stop=None, fit=False):
        p, v = self.p, s.variant(vid)
        if not v:
            return p.back()
        p.head(v.name or v.head, mode_name(v.mode) + (f" · {s.city.label}" if self.many() else ""), badge(v.ref, v.color))
        parts, stops = s.geometry(v), s.stops(v.stops)
        seq = [stops[i] for i in v.stops if i in stops]
        self.view.set_mark()
        color = style.ACCENT if v.mode == Mode.BUS else v.color
        marked = [(i, x) for i, x in enumerate(seq) if x.name != HAIL or x.id == stop or i in (0, len(seq) - 1)]
        self.view.overlay([Line(parts, color, 5)], [Dot(x.lat, x.lon, 0xFFFFFF, 3.2 if x.id != stop else 5, color, None if x.name == HAIL else x.name, 0 if i in (0, len(seq) - 1) else 11 if v.mode in (Mode.BUS, Mode.DOLMUS) else 9) for i, x in marked], fade=True)
        if fit and p.pages[-1][1][-1:] == (True,):
            p.pages[-1][1] = s, vid, stop
            if box := geo.bbox((q[i + 1], q[i]) for q in parts for i in range(0, len(q) - 1, 2)):
                self.view.fit(box, 16)
        now, day = day_now()
        vs = s.variants(v.line)
        p.fill()
        for n in self._notices(s, v.ref):
            p.add(n)
        if len(vs) > 1:
            def name(x):
                a = s.stops([x.stops[0], x.stops[-1]]) if x.stops else {}
                ends = f"{a[x.stops[0]].name} → {a[x.stops[-1]].name}" if len(a) else x.head
                return ends if x.anywhere else ends + tr(f" ({len(x.stops)} stops", f" ({len(x.stops)} durak") + (tr(f", {x.ntrips} trips)", f", {x.ntrips} sefer)") if x.ntrips else ")")
            # the busiest variant of each direction first; the many others behind them
            d = dropdown([name(x) for x in vs])
            d.set_selected(next(i for i, x in enumerate(vs) if x.id == vid))
            d.set_hexpand(True)
            d.connect("notify::selected", lambda *_: p.replace(self.line, s, vs[d.get_selected()].id, stop, True))
            other = next((x for x in vs if x.dir != v.dir or x.stops and v.stops and x.stops[0] == v.stops[-1]), None)
            h = Gtk.Box(spacing=6, margin_top=6)
            h.append(d)
            if other:
                h.append(button(icon="object-flip-horizontal-symbolic", tip=tr("Other direction", "Diğer yön"), on_click=lambda: p.replace(self.line, s, other.id, None, True)))
            p.add(h)
        trips = s.trips(v.id) if v.ntrips else []
        if trips:
            i = v.stops.index(stop) if stop in v.stops else 0
            nx = Times.next(trips, v.dists, i, now, day, 4)
            at = stops[v.stops[i]].name if v.stops[i] in stops else ""
            p.add(note((tr(f"Next at {at}: ", f"{at} kalkışları: ") + ", ".join(Times.mins(t, now) for t in nx)) if nx else tr("No more departures today.", "Bugün sefer kalmadı.")))
            p.add(bar(button(tr("Timetable", "Saatler"), lambda: p.show(self.times, s, vid, i), "x-office-calendar-symbolic")))
        elif v.mode in Mode.BUSES and s.city.bus != cities.OSM:
            p.add(note(tr("This variant has no trips in the timetable.", "Bu güzergâhın tarifede seferi yok.")))
        elif v.anywhere:
            p.add(note(tr("No published times: it leaves when it is full, and stops wherever you ask on its way.", "Yayımlanmış saati yok: dolunca kalkar, güzergâh boyunca istenen yerde durur.")),
                  note(tr(f"Source: {s.dolmus_source}", f"Kaynak: {s.dolmus_source}")))
        p.add(section((tr(f"{len(marked)} marked stops", f"{len(marked)} işaretli durak") + f" · {v.dists[-1] / 1000 if v.dists else 0:.1f} km") if v.anywhere else tr(f"{len(seq)} stops · {v.dists[-1] / 1000 if v.dists else 0:.1f} km", f"{len(seq)} durak · {v.dists[-1] / 1000 if v.dists else 0:.1f} km")))
        for i, x in marked:
            nx = Times.next(trips, v.dists, i, now, day, 1) if trips else ()
            t = label(Times.clock(nx[0]), "time", "sub") if nx else None
            b = row(s.where(x) if x.name == HAIL else x.name, None, dot(color, 13 if x.id == stop else 8), t, lambda x=x: p.show(self.stop, s, x.id, True))
            if x.id == stop:
                b.add_css_class("big")
            p.add(b)
        p.refresh = p.again if trips else None

    def times(self, s, vid, i, mask=None):
        p, v = self.p, s.variant(vid)
        now, day = day_now()
        x = s.stop(v.stops[i])
        p.head(tr("Timetable", "Saatler"), f"{v.ref} → {v.head}\n{x.name if x else ''}", badge(v.ref, v.color))
        trips = s.trips(vid)
        g = Adw.ToggleGroup(homogeneous=True, margin_top=6, margin_bottom=6)
        groups = (("w", tr("Weekdays", "Hafta içi"), 0x1F), ("s", tr("Saturday", "Cumartesi"), 1 << 5), ("u", tr("Sunday", "Pazar"), 1 << 6))
        for k, t, _ in groups:
            g.add(Adw.Toggle(name=k, label=t))
        g.set_active_name("w" if day < 5 else "s" if day == 5 else "u")
        grid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        def show(*_):
            k = g.get_active_name()
            mask = next(m for n, _, m in groups if n == k)
            p._clear(grid)
            hours = {}
            for t in Times.all(trips, v.dists, i, mask):
                hours.setdefault(t // 3600, []).append(t)
            for h, ts in hours.items():
                r = Gtk.Box(spacing=8)
                r.append(label(f"{h % 24:02d}", "time", width_chars=3, valign=Gtk.Align.START, margin_top=2))
                w = Adw.WrapBox(child_spacing=6, hexpand=True)
                for t in ts:
                    past = mask >> day & 1 and t < now
                    w.append(label(Times.clock(t), "grid-time", *(("past",) if past else ())))
                r.append(w)
                grid.append(r)
            if not hours:
                grid.append(note(tr("No departures on this day.", "Bu gün sefer yok.")))
        g.connect("notify::active-name", show)
        show()
        other = [w for w in s.variants(v.line) if w.id != vid and w.dir == v.dir and w.ntrips]
        date = s.meta.get("live_at") and time.strftime("%Y-%m-%d", time.localtime(int(s.meta["live_at"]))) or s.meta.get("gtfs_date", "")
        p.fill(g, grid, note(tr(f"{s.city.operator} data of {date}.", f"{s.city.operator}, {date} verisi.")
                             + (tr(f" {len(other)} other variants of this direction have their own departures.", f" Bu yönün {len(other)} başka güzergâhının ayrı seferleri var.") if other else "")))

    # ---------------------------------------------------------------- a place
    def place(self, s, id, move=False):
        p, x = self.p, s.place(id)
        if not x:
            return p.back()
        tags = dict(l.partition("=")[::2] for l in x.info.splitlines())
        p.head(x.title, kind(x.label), dot(osm.CAT_COLORS[x.cat], 14))
        self.view.overlay()
        self.view.set_mark(x.lat, x.lon)
        if move and p.pages[-1][1][-1:] == (True,):
            p.pages[-1][1] = s, id
            town = x.cat == osm.SETTLEMENT and x.rank < 4  # seen as a whole, not its middle from close by
            self.view.go(x.lat, x.lon, min(max(self.view.zoom, 13), 14) if town else max(self.view.zoom, 17))
        ref = f"place:{s.city.id}:{id}"
        p.fill(self._actions(x.lat, x.lon, x.title, ref), self.win.places.card(x.lat, x.lon, ref))
        street = " ".join(tags[k] for k in ("addr:street", "addr:housenumber") if k in tags)
        area = ", ".join(tags[k] for k in ("addr:neighbourhood", "addr:district", "addr:city") if k in tags)
        if street or area:
            p.add(row(", ".join(a for a in (street, area) if a), tr("Address", "Adres")))
        seen = set()
        for k, en, t in _INFO:
            if k not in tags or tags[k] in seen:
                continue
            seen.add(tags[k])
            v = tags[k]
            if "website" in k:
                u = v if v.startswith(("http://", "https://")) else "https://" + v
                p.add(Gtk.LinkButton(uri=u, label=v[:48], halign=Gtk.Align.START))
            else:
                p.add(row(v, tr(en, t)))
        t = p.token

        def done(r, err):
            near, lines = r or ((), ())
            if t == p.token and near:
                p.add(section(tr("Nearest stops", "En yakın duraklar")))
                names = set()
                for d, y in near:
                    if y.name not in names and len(names) < 5:
                        names.add(y.name)
                        p.add(row(y.name, mode_name(y.mode), dot(mode_color(y.mode)), label(geo.fmt(d), "sub"), lambda y=y: p.show(self.stop, s, y.id, True)))
            if t == p.token and lines:
                p.add(*self._line_rows(lines, 400))
        town = x.cat == osm.SETTLEMENT
        bg(lambda: (s.stops_near(x.lat, x.lon, 700, 20), () if town else self.lines_near([s], x.lat, x.lon, 400)), done)

    # ---------------------------------------------------------------- a journey
    def network(self):
        """The lines of all cities as one network; built once (off the main thread)."""
        k = *self.stores, self.win.settings["dolmus"]
        if self.net_for != k:
            self.net, self.net_for = router.Network(self.stores, k[-1]), k
        return self.net

    def route(self, prefer=None):
        p = self.p
        p.head(tr("Journey", "Yolculuk"), tr("Fewest changes first, ending close to the destination", "En az aktarma, hedefe yakın bitiş"))
        self.view.set_mark()

        def end(which, name, color):
            v = getattr(self, which)
            pick = self.picking == which
            b = button(icon="find-location-symbolic", tip=tr("Pick on the map", "Haritadan seç"), css=("suggested-action",) if pick else ("flat",),
                       on_click=lambda: (setattr(self, "picking", None if pick else which), p.again()))
            if self.win.places.data.all:
                h = Gtk.Box(spacing=2)
                h.append(self._mine(which))
                h.append(b)
                b = h
            return row(tr("Click the map…", "Haritaya tıklayın…") if pick else v[2] if v else tr("Not set", "Seçilmedi"), name, dot(color, 13), b,
                       (lambda: self.view.go(v[0], v[1], 16)) if v and not pick else None)

        def swap():
            self.a, self.b = self.b, self.a
            p.pages[-1][1] = ()
            p.again()
        p.fill(end("a", tr("From", "Nereden"), GREEN), end("b", tr("To", "Nereye"), RED))
        h = Gtk.Box(spacing=6, margin_top=4)
        h.append(button(tr("Swap", "Yer değiştir"), swap, "object-flip-vertical-symbolic", css=("flat",)))
        h.append(self._when_choice())
        p.add(h, self._clock_row() if self.when != "now" else None)
        dots = [Dot(q[0], q[1], c, 6, 0x101214) for q, c in ((self.a, GREEN), (self.b, RED)) if q]
        self.view.overlay(dots=dots)
        if not self.a or not self.b:
            if not self.picking and (not self.a or not self.b):
                p.add(note(tr("Pick both ends on the map (or press its button and search for it), or use “From here” and “To here” on a stop, a place or with a right-click.",
                              "İki ucu haritadan seçin (ya da düğmesine basıp arayın) ya da bir durakta, bir yerde veya sağ tıklayarak “Buradan” ve “Buraya” deyin.")))
            return
        d = geo.dist(*self.a[:2], *self.b[:2])
        if d < 250:
            return p.add(note(tr(f"Both ends are only {geo.fmt(d)} apart: no line needed.", f"İki uç arası yalnızca {geo.fmt(d)}: hat gerekmez.")))
        self.out = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        p.add(self.out)
        self._search(prefer)

    def _mine(self, which):
        """My places, to begin or end a journey at."""
        v, pop = Gtk.Box(orientation=Gtk.Orientation.VERTICAL), Gtk.Popover()
        for q in self.win.places.data.all:
            v.append(button(q["name"] or tr("Saved place", "Kayıtlı yer"), lambda q=q: (pop.popdown(), GLib.idle_add(lambda: self.set_end(which, q["lat"], q["lon"], q["name"]) and False)), css=("flat",)))
        pop.set_child(Gtk.ScrolledWindow(child=v, propagate_natural_height=True, propagate_natural_width=True, max_content_height=320, hscrollbar_policy=Gtk.PolicyType.NEVER))
        return Gtk.MenuButton(icon_name="starred-symbolic", popover=pop, css_classes=["flat"], tooltip_text=tr("From My places", "Yerlerimden seç"), valign=Gtk.Align.CENTER)

    def _when_choice(self):
        g = Adw.ToggleGroup(css_classes=["flat", "kinds"], hexpand=True, halign=Gtk.Align.END, valign=Gtk.Align.CENTER)
        for k, t in (("now", tr("Now", "Şimdi")), ("leave", tr("Leave at", "Kalkış")), ("arrive", tr("Arrive by", "Varış"))):
            g.add(Adw.Toggle(name=k, label=t))
        g.set_active_name(self.when)

        def changed(*_):
            self.when = g.get_active_name()
            if self.when != "now" and (not self.at or self.at < time.time()):
                self.at = (int(time.time()) // 300 + (2 if self.when == "leave" else 12)) * 300  # a little, or an hour, from now
            GLib.idle_add(lambda: self.p.again() and False)  # not while the button is still handling its click
        g.connect("notify::active-name", changed)
        return g

    def _clock_row(self):
        """The day and the time to leave or to be there."""
        def moved(**kw):
            t = time.localtime(self.at)
            y, m, d = kw.get("date", t[:3])
            self.at = time.mktime((y, m, d, kw.get("hour", t.tm_hour), kw.get("minute", t.tm_min), 0, 0, 0, -1))
            day.set_label(day_name(self.at))
            if self.timer:
                GLib.source_remove(self.timer)
            token = self.p.token

            def search():
                self.timer = 0
                if token == self.p.token and getattr(self, "out", None):
                    self._search()
                return GLib.SOURCE_REMOVE
            self.timer = GLib.timeout_add(450, search)

        t = time.localtime(self.at)
        cal = Gtk.Calendar(year=t.tm_year, month=t.tm_mon - 1, day=t.tm_mday)
        pop = Gtk.Popover(child=cal)
        day = Gtk.MenuButton(label=day_name(self.at), popover=pop, valign=Gtk.Align.CENTER)

        def picked(*_):
            moved(date=cal.get_date().get_ymd())
            pop.popdown()
        cal.connect("day-selected", picked)

        def spin(value, top, step, name, tip):
            b = Gtk.SpinButton.new_with_range(0, top, step)
            b.set_wrap(True)
            b.set_value(value)
            b.set_width_chars(2)
            b.set_max_width_chars(2)
            b.set_valign(Gtk.Align.CENTER)
            b.set_tooltip_text(tip)
            b.connect("output", lambda b: (b.set_text(f"{b.get_value_as_int():02d}"), True)[1])
            b.connect("value-changed", lambda b: moved(**{name: b.get_value_as_int()}))
            return b
        h = Gtk.Box(spacing=5, margin_top=6)
        for w in (day, spin(t.tm_hour, 23, 1, "hour", tr("Hour", "Saat")), label(":"), spin(t.tm_min, 59, 5, "minute", tr("Minute", "Dakika"))):
            h.append(w)
        return h

    timer = 0

    def _search(self, prefer=None):
        """Looks for journeys for the chosen time and lists them in [out]."""
        p, out = self.p, self.out
        prefer = prefer or next(iter(p.pages[-1][1]), None)
        p._clear(out)
        out.append(spinner(tr("Finding journeys…", "Yolculuklar aranıyor…")))
        self.asked = ask = getattr(self, "asked", 0) + 1
        t, a, b, clock, arrive = p.token, self.a, self.b, time.localtime(None if self.when == "now" else self.at), self.when == "arrive"

        def done(r, err):
            if t == p.token and ask == self.asked:
                p._clear(out)
                for o in r or ():
                    o.when, o.day0 = self.when, time.mktime((*clock[:3], 0, 0, 0, 0, 0, -1))
                self._options(out, r, err, prefer)
        bg(lambda: router.options(self.network(), a[:2], b[:2], prefer, clock, arrive), done)

    def _trip(self, o):
        """When to leave and when one is there, or that nothing goes."""
        if not o.plan:
            return tr("Nothing goes at that time", "O saatte sefer yok") if o.when != "now" else tr("No more trips today or tomorrow", "Bugün ve yarın sefer kalmadı")
        about = "" if o.sure else "~"
        took = lasting((o.arrive // 60 - o.leave // 60) * 60)
        if o.when == "arrive":
            return tr(f"Leave {about}{at_day(o.leave)}, there {about}{at_day(o.arrive)} · {took}", f"Çıkış {about}{at_day(o.leave)}, varış {about}{at_day(o.arrive)} · {took}")
        return f"{about}{at_day(o.leave)} → {about}{at_day(o.arrive)} · {took}"

    @staticmethod
    def _unsure(o):
        """Which of its rides have no timetable."""
        refs = " · ".join(dict.fromkeys(l.v.ref for l, _, _, _, sure in o.plan or () if not sure))
        night = any(not sure and dep % 86_400 < 5.5 * 3600 for _, _, dep, _, sure in o.plan or ())
        return (tr(f"Estimate: no timetable for {refs}", f"Tahmin: {refs} için tarife yok") + (tr("; it may not run at night", "; gece çalışmayabilir") if night else "")) if refs else ""

    @staticmethod
    def _late(o):
        """For arriving: the time to leave is over."""
        return o.when == "arrive" and o.plan and o.day0 + o.leave < time.time() - 60

    def _options(self, out, opts, err, prefer):
        p = self.p
        add = lambda w: out.append(w)  # noqa: E731
        if not opts:
            return add(note(err or tr("No line connects these places.", "Bu iki yeri bağlayan hat yok.")))
        if self.when == "leave" and self.at < time.time() - 120:
            add(note(tr("This time is in the past.", "Bu saat geçmişte kaldı."), "warn"))
        if not any(o.plan for o in opts):
            add(note(tr("No trips around that time.", "O saatlerde sefer yok."), "warn"))
        elif all(self._late(o) for o in opts if o.plan):
            add(note(tr("It is too late to be there by then.", "O saatte orada olmak için geç kalındı."), "warn"))
        if prefer and not any(o.matches(prefer) for o in opts):
            add(note(tr(f"The saved lines ({prefer.replace('>', ' › ')}) don't connect these places any more. These are today's.",
                          f"Kayıtlı hatlar ({prefer.replace('>', ' › ')}) artık bu iki yeri bağlamıyor. Bugünküler bunlar."), "warn"))
        if opts[0].widened:
            add(note(tr("No line stops within 500 m of both ends; these get as close as the lines go.", "İki uca 500 m mesafede hat yok; bunlar hatların gidebildiği en yakın yere gider.")))
        now, _ = day_now()
        timed = [o for o in opts if o.plan and not self._late(o)]
        quick = min(timed, key=lambda o: (-o.leave if o.when == "arrive" else o.arrive, o.arrive - o.leave)) if len(timed) > 1 else None
        for i, o in enumerate(opts):
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            v.append(self._legs_line(o))
            v.append(label(self._trip(o) + (tr(" · quickest", " · en hızlı") if o is quick else ""), "big" if o.plan else "warn", wrap=True))
            nx = o.next_any(0)
            times = tr("next ", "sonraki ") + " · ".join(f"{self._due(o, t, now)} ({l.v.ref})" for t, l in nx[:2]) if nx else ""
            v.append(label(self._changes(o) + f" · {o.j.ride / 1000:.1f} km" + (f" · {times}" if times else ""), "sub", wrap=True))
            v.append(label(tr(f"Board at {o.legs[0].board.name}", f"Biniş: {o.legs[0].board.name}") + " · " + self._walk(o.j.end, tr("to the end", "sonra varış")), "sub", wrap=True))
            if u := self._unsure(o):
                v.append(label(u, "sub", wrap=True))
            b = Gtk.Button(child=v, css_classes=["card-row", "flat"], margin_top=6)
            b.connect("clicked", lambda *_, o=o: p.show(self.legs, o))
            add(b)
        self._draw(opts[0], 0.75)
        self._fit_ends()
        p.refresh = p.again if self.when == "now" else None

    @staticmethod
    def _due(o, t, now):
        """A departure: in how many minutes when leaving now, else the time."""
        return Times.mins(t, now) if o.when == "now" and o.day0 + 86_400 > time.time() else at_day(t)

    @staticmethod
    def _walk(m, what):
        return f"{geo.fmt(m)} {what}" + (tr(f" (~{max(1, round(m * 1.3 / 80))} min walk)", f" (~{max(1, round(m * 1.3 / 80))} dk yürüme)") if m > 150 else "")

    @staticmethod
    def _walk_to(name, m):
        return f"{name}, {geo.fmt(m)}" + (tr(f" (~{max(1, round(m * 1.3 / 80))} min)", f" (~{max(1, round(m * 1.3 / 80))} dk)") if m > 150 else "")

    @staticmethod
    def _changes(o):
        n = o.j.changes
        return tr("Direct", "Aktarmasız") if not n else tr(f"{n} change{'s' if n > 1 else ''}", f"{n} aktarma")

    @staticmethod
    def _color(l, i):
        return LEGS[i % len(LEGS)] if l.v.mode == Mode.BUS else l.v.color

    def _legs_line(self, o):
        h = Adw.WrapBox(child_spacing=5, line_spacing=4)
        for i, l in enumerate(o.legs):
            if i:
                h.append(label("›"))
            h.append(badge(l.v.ref, self._color(l, i)))
            if o.alts[i]:
                h.append(label("/" + "/".join(a.v.ref for a in o.alts[i][:3]) + ("…" if len(o.alts[i]) > 3 else ""), "sub"))
        return h

    def _draw(self, o, alpha=1.0):
        lines = [Line(l.shape(), self._color(l, i), 5, alpha=alpha) for i, l in enumerate(o.legs)]
        seq = [(self.a, (o.legs[0].board.lat, o.legs[0].board.lon)), ((o.legs[-1].alight.lat, o.legs[-1].alight.lon), self.b)]
        seq += [((x.alight.lat, x.alight.lon), (y.board.lat, y.board.lon)) for x, y in zip(o.legs, o.legs[1:])]
        for q, r in seq:
            if geo.dist(q[0], q[1], r[0], r[1]) > 40:
                lines.append(Line([[q[1], q[0], r[1], r[0]]], 0x9AA3AD, 3, casing=False, dashed=True))
        dots = []
        for i, l in enumerate(o.legs):
            dots += [Dot(l.board.lat, l.board.lon, 0xFFFFFF, 4, self._color(l, i), l.board.name), Dot(l.alight.lat, l.alight.lon, 0xFFFFFF, 4, self._color(l, i), l.alight.name)]
        dots += [Dot(self.a[0], self.a[1], GREEN, 6, 0x101214), Dot(self.b[0], self.b[1], RED, 6, 0x101214)]
        self.view.overlay(lines, dots, fade=True)

    def _fit_ends(self):
        k = self.a, self.b
        if getattr(self, "fitted", None) != k:
            self.fitted = k
            self.view.fit(geo.bbox((self.a, self.b)), 16)

    def legs(self, o):
        p = self.p
        p.head(self._changes(o), f"{self.a[2]} → {self.b[2]}")
        self._draw(o)
        now, _ = day_now()
        p.fill(label(self._trip(o), "big" if o.plan else "warn", wrap=True, margin_top=8))
        if o.when != "now":
            p.add(label((tr("To be there by ", "En geç varış: ") if o.when == "arrive" else tr("Leaving from ", "En erken çıkış: ")) + f"{day_name(self.at)} {time.strftime('%H:%M', time.localtime(self.at))}", "sub"))
        if self._late(o):
            p.add(note(tr("It is too late to be there by then.", "O saatte orada olmak için geç kalındı."), "warn"))
        if u := self._unsure(o):
            p.add(note(u + tr(". Waiting and riding times are typical ones for its kind.", ". Bekleme ve yol süreleri türüne göre ortalamadır.")))
        walk = router.walk_time(o.j.start) + router.walk_time(o.j.end) + sum(g - 60 for g in o.gaps[:-1])
        p.add(label(tr(f"About {lasting(walk)} of it on foot", f"Yaklaşık {lasting(walk)} kadarı yürüme"), "sub"))
        p.add(note(tr("Walk to ", "Yürüyün: ") + self._walk_to(o.legs[0].board.name, o.j.start)))
        for i, l in enumerate(o.legs):
            if i:
                q = o.legs[i - 1].alight
                gap = geo.dist(q.lat, q.lon, l.board.lat, l.board.lon)
                p.add(note(tr("Change at ", "Aktarma: ") + (l.board.name if gap < 40 else f"{q.name} → {l.board.name} ({geo.fmt(gap)})")))
            nx = o.next_any(i)[:3]
            dep = " · ".join(f"{self._due(o, t, now)} ({x.v.ref})" for t, x in nx) if nx else \
                tr("leaves when full", "dolunca kalkar") if l.v.anywhere else tr("no timetable offline", "çevrimdışı saat yok") if not l.v.ntrips else tr("no more trips", "sefer kalmadı")
            if o.plan:
                x, _, out, arr, sure = o.plan[i]
                k = "" if sure else "~"
                dep += "\n" + tr(f"{x.v.ref}: {k}{at_day(out)}, there {k}{at_day(arr)} ({lasting(arr - out)})", f"{x.v.ref}: {k}{at_day(out)} kalkış, {k}{at_day(arr)} varış ({lasting(arr - out)})")
            n = f"{l.meters / 1000:.1f} km" if l.v.anywhere else tr(f"{l.j - l.i} stops ({l.meters / 1000:.1f} km)", f"{l.j - l.i} durak ({l.meters / 1000:.1f} km)")
            p.add(row("→ " + (l.v.head or l.v.name), tr(f"Board at {l.board.name} · {dep}\n{n} to {l.alight.name}",
                                                       f"Biniş: {l.board.name} · {dep}\n{n}, iniş: {l.alight.name}"),
                      badge(l.v.ref, self._color(l, i)), on_click=lambda l=l: p.show(self.line, l.store, l.v.id, l.board.id), sub_lines=5))
            if o.alts[i]:
                p.add(bar(label(tr("or", "ya da"), "sub"), *(self._chip(a.store, a.v, a.board.id) for a in o.alts[i][:12]), spacing=2))
        p.add(note(tr(f"Get off at {o.legs[-1].alight.name}, ", f"{o.legs[-1].alight.name} durağında inin, ") + self._walk(o.j.end, tr("to the destination.", "sonra varış."))))
        p.add(note(tr("Walking distances are straight lines; the way on foot is longer.", "Yürüme mesafeleri kuş uçuşudur; yürünecek yol daha uzundur.")))
        p.add(button(tr("Save to My journeys", "Yolculuklarıma kaydet"), lambda: self._save(o), "starred-symbolic"))

    def _save(self, o):
        a, b = list(self.a), list(self.b)
        e = Gtk.Entry(text=f"{a[2]} → {b[2]}", activates_default=True)
        d = Adw.AlertDialog(heading=tr("Name of the journey", "Yolculuğun adı"), body=tr("For example “Home → Work”", "Örneğin “Ev → İş”"), extra_child=e)
        d.add_response("no", tr("Cancel", "Vazgeç"))
        d.add_response("yes", tr("Save", "Kaydet"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("yes")

        def answer(_, r):
            if r == "yes":
                f = {"name": e.get_text().strip() or f"{a[2]} → {b[2]}", "a": a, "b": b, "lines": o.key}
                self.win.settings["favs"] = [f, *(x for x in self.win.settings["favs"] if (x["name"], x["lines"]) != (f["name"], f["lines"]))]
                self.win.toast(tr("Saved", "Kaydedildi"))
        d.connect("response", answer)
        d.present(self.win)

    def _unsave(self, f):
        self.win.settings["favs"] = [x for x in self.win.settings["favs"] if x is not f]
        self.p.again()

    def open_fav(self, f):
        try:
            self.a, self.b = tuple(f["a"]), tuple(f["b"])
            self.fitted = None
            self.p.show(self.route, f["lines"])
        except (KeyError, TypeError):
            self._unsave(f)

    # ---------------------------------------------------------------- cities to download
    def city_list(self):
        p, jobs = self.p, self.win.jobs
        p.head(tr("Offline cities", "Çevrimdışı şehirler"), tr("Whole map, lines, stops, timetables and places", "Tüm harita, hatlar, duraklar, saatler ve yerler"))
        p.fill()
        self.job = None
        have = {s.city.id: s for s in self.stores}
        lack = [c for c in cities.ALL if c.id in have and not have[c.id].more and not jobs.state(c)]
        if len(lack) > 1:
            p.add(bar(button(tr("Add more places to all", "Hepsine ek yer getir"), lambda: [jobs.start(c, "overture") for c in lack], "list-add-symbolic", tip=tr("From Overture Maps, without downloading the maps again", "Overture Maps'ten; haritaları yeniden indirmez"))))
        if len(have) > 1:
            areas = [s.area for s in self.stores]
            p.add(bar(button(tr("Show all on the map", "Hepsini haritada göster"), lambda: self.view.fit((min(a[0] for a in areas), min(a[1] for a in areas), max(a[2] for a in areas), max(a[3] for a in areas)), 12), "zoom-fit-best-symbolic", css=("flat",))))
        for c in cities.ALL:
            s, state = have.get(c.id), jobs.state(c)
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, css_classes=["card-row"], margin_top=8)
            v.append(label(c.label, "big"))
            if s:
                size = c.file.stat().st_size >> 20 if c.file.exists() else 0
                v.append(label(s.counts(), "sub", wrap=True))
                v.append(label(tr(f"Map from {self.ago(s.meta['synced_at'])}, {c.operator} times of {s.meta.get('gtfs_date', '?')} · {size} MB on disk",
                                  f"Harita {self.ago(s.meta['synced_at'])}, {c.operator} saatleri {s.meta.get('gtfs_date', '?')} · diskte {size} MB"), "sub", wrap=True))
                if s.more:
                    v.append(label(tr(f"{s.more} of the places are from Overture Maps", f"Yerlerin {s.more} tanesi Overture Maps'ten"), "sub", wrap=True))
                elif s.meta.get("more_error"):
                    v.append(label(tr(f"Overture's places could not be added: {s.meta['more_error']}", f"Overture yerleri eklenemedi: {s.meta['more_error']}"), "sub", "warn", wrap=True))
                if s.meta.get("live_at"):
                    v.append(label(tr(f"Announcements and times {self.ago(s.meta['live_at'])}", f"Duyurular ve saatler {self.ago(s.meta['live_at'])}"), "sub", wrap=True))
                if "ego" in s.meta:
                    e = json.loads(s.meta["ego"])
                    v.append(label(tr(f"{e['lines']} of {e['of']} EGO lines on the map. {e['along']} stops were placed along the street, {e['missing']} could not be placed.",
                                      f"{e['of']} EGO hattından {e['lines']} tanesi haritada. {e['along']} durak sokak boyunca yerleştirildi, {e['missing']} durak yerleştirilemedi."), "sub", wrap=True))
            else:
                v.append(label(tr(f"Downloads about {c.mb} MB", f"Yaklaşık {c.mb} MB indirir") + (tr(" · bus lines as mapped in OpenStreetMap, without times", " · otobüs hatları OpenStreetMap'teki kadar, saatsiz") if c.bus == cities.OSM else f" · {c.operator}"), "sub", wrap=True))
            if state:
                b, t = Gtk.ProgressBar(fraction=jobs.part if state == "running" else 0), label(jobs.text if state == "running" else tr("Waiting…", "Sırada…"), "sub", wrap=True)
                v.append(b)
                v.append(t)
                v.append(bar(button(tr("Stop", "Durdur"), lambda c=c: jobs.cancel(c))))
                if state == "running":
                    self.job = c, b, t
            elif s:
                v.append(bar(button(tr("Show", "Göster"), lambda c=c: self.view.go(*c.center, 12)),
                             button(tr("Announcements and times", "Duyurular ve saatler"), lambda c=c: jobs.start(c, "live"), tip=tr("Today's planned departures and the operator's announcements, without downloading the map again", "Bugünün planlı kalkışları ve işletmenin duyuruları; haritayı yeniden indirmez")) if c.live else None,
                             button(tr("Update", "Güncelle"), lambda c=c: jobs.start(c)),
                             button(tr("Add more places", "Ek yerleri getir"), lambda c=c: jobs.start(c, "overture"), tip=tr("Shops, restaurants, clinics and more from Overture Maps, without downloading the map again", "Overture Maps'ten dükkân, restoran, klinik ve başkaları; haritayı yeniden indirmez")) if not s.more else None,
                             button(icon="user-trash-symbolic", tip=tr("Remove", "Kaldır"), on_click=lambda c=c: self._remove(c))))
            else:
                v.append(bar(button(tr("Download", "İndir"), lambda c=c: jobs.start(c), css=("suggested-action",))))
            p.add(v)
        p.add(note(tr("Everywhere else the map is loaded as you look at it and kept for later.", "Başka her yerde harita baktıkça yüklenir ve sonrası için saklanır.")))
        p.add(note(tr("Sources: OpenStreetMap contributors (openstreetmap.fr extracts), İBB open data, EGO, ESHOT, Kocaeli open data, Overture Maps (Meta, Foursquare, Microsoft and others).",
                      "Kaynaklar: OpenStreetMap katkıcıları (openstreetmap.fr), İBB açık veri, EGO, ESHOT, Kocaeli açık veri, Overture Maps (Meta, Foursquare, Microsoft ve başkaları).")))

    def _remove(self, c):
        d = Adw.AlertDialog(heading=tr(f"Remove {c.label}?", f"{c.label} kaldırılsın mı?"), body=tr("Its offline map, lines and timetables are deleted from this computer. You can download it again.",
                                                                                                "Çevrimdışı haritası, hatları ve saatleri bu bilgisayardan silinir. Yeniden indirebilirsiniz."))
        d.add_response("no", tr("Cancel", "Vazgeç"))
        d.add_response("yes", tr("Remove", "Kaldır"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)

        def answer(_, r):
            if r == "yes":
                c.file.unlink(missing_ok=True)
                self.win.reload_stores()
        d.connect("response", answer)
        d.present(self.win)

    def progress(self):
        """The running download moved on."""
        if self.p.pages and self.p.pages[-1][0] == self.city_list:
            jobs = self.win.jobs
            if self.job and jobs.now and jobs.now[0] is self.job[0]:
                self.job[1].set_fraction(jobs.part)
                self.job[2].set_label(jobs.text)
            else:
                self.p.again()
