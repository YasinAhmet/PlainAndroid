"""The map mode's pages: stops, lines, timetables, places, journeys and the cities to download."""
import json
import time

from gi.repository import Adw, Gdk, GLib, Gtk

from . import cities, geo, lang, osm, style
from .overture import TR as MORE_TR
from .db import HAIL, Mode, Times, mode_color, mode_name
from .journeypanel import JourneyPages
from .lang import tr
from .mapview import Dot, Line
from .text import norm
from .widgets import badge, bar, bg, button, dot, dropdown, label, note, row, section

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


class CityPanel(JourneyPages):
    """Pages for [panel]; [win] has the map view and the opened cities."""

    def __init__(self, win, panel):
        self.win, self.p, self.view = win, panel, win.view
        self.a = self.b = None  # the journey's ends: (lat, lon, name)
        self.picking = None  # "a" or "b": the next click on the map sets it
        self.when, self.at = "now", None  # or "leave", "arrive" with a time (seconds since the epoch)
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
