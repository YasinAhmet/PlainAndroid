"""The journey pages: where from and to and when, the ways found on one time axis, and one of them step by step with its forks."""
import threading
import time

from gi.repository import Adw, Gdk, GLib, Gtk

from . import geo, journeys
from .db import Mode, Times, mode_color
from .lang import tr
from .mapview import Dot, Line
from .strips import Axis, Forks, Strip
from .widgets import badge, bar, bg, button, dot, label, note, row, section, spinner

GREEN, RED, AMBER = 0x66BB6A, 0xEF5350, 0xF2A33A
LEGS = (0xE8A447, 0x4FC3F7, 0xAED581, 0xF06292, 0xBA9CF0)
KINDS = (("bus", (Mode.BUS, Mode.METROBUS)), ("rail", (Mode.METRO, Mode.TRAM, Mode.CABLE, Mode.TRAIN)), ("ferry", (Mode.FERRY,)), ("dolmus", (Mode.DOLMUS,)))


def lasting(sec):
    m = max(1, round(sec / 60))
    return tr(f"{m} min", f"{m} dk") if m < 60 else tr(f"{m // 60} h {m % 60} min", f"{m // 60} sa {m % 60} dk")


def at_day(sec):
    """A time counted from midnight of the day asked for, which may lie on the days next to it."""
    return Times.clock(sec) + (tr(" the next day", " (ertesi gün)") if sec >= 86_400 else tr(" the day before", " (önceki gün)") if sec < 0 else "")


def day_name(ts):
    """The day of a time, for people."""
    t, days = time.localtime(ts), round((time.mktime(time.localtime(ts)[:3] + (12, 0, 0, 0, 0, -1)) - time.mktime(time.localtime()[:3] + (12, 0, 0, 0, 0, -1))) / 86_400)
    if days in (-1, 0, 1):
        return (tr("Today", "Bugün"), tr("Tomorrow", "Yarın"), tr("Yesterday", "Dün"))[days]
    return tr(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[t.tm_wday], ("Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz")[t.tm_wday]) + time.strftime(" %d.%m", t)


def later(sec):
    """How much later than planned."""
    m = round(sec / 60)
    return tr("no later", "aynı saatte") if m == 0 else tr(f"{m} min later", f"{m} dk geç") if 0 < m < 60 else tr(f"{lasting(sec)} later", f"{lasting(sec)} geç") if m > 0 else tr(f"{lasting(-sec)} sooner", f"{lasting(-sec)} erken")


def about(l, t):
    return ("~" if l.about else "") + Times.clock(t)


class JourneyPages:
    """Mixed into the CityPanel, which has the panel [p], the map [view], the window [win] and the two ends [a] and [b]."""
    timer, asked, nets, building = 0, 0, None, threading.Lock()

    # ---------------------------------------------------------------- the network and what is asked
    def network(self):
        """The lines of the cities the two ends are in, as one network; built once (off the main thread)."""
        def there(s):
            w, so, e, n = s.area
            return any(w - .3 < q[1] < e + .3 and so - .3 < q[0] < n + .3 for q in (self.a, self.b) if q)
        k = tuple(s for s in self.stores if there(s)) or tuple(self.stores)
        with self.building:  # asked for by the page and by a search at once: built once
            if not self.nets or self.nets[0] != k:
                self.nets = k, journeys.Network(k)
            return self.nets[1]

    def _want(self):
        """The search's options from the settings."""
        s = self.win.settings
        skip = {*s["skip"], *(() if s["dolmus"] else ("dolmus",))}
        return {"modes": sum(1 << m for k, l in KINDS if k not in skip for m in l), "margin": journeys.MARGIN.get(s["margin"], 60), "rides": min(4, max(1, s["rides"]))}

    def _clock(self):
        """The time asked for: seconds from midnight, the day (0 = Monday), and that midnight as a time stamp."""
        t = time.localtime(None if self.when == "now" else self.at)
        return t.tm_hour * 3600 + t.tm_min * 60 + t.tm_sec, t.tm_wday, time.mktime((*t[:3], 0, 0, 0, 0, 0, -1))

    # ---------------------------------------------------------------- first page: from, to, when
    def route(self, prefer=None):
        p = self.p
        p.head(tr("Journey", "Yolculuk"), tr("By public transport, by the clock", "Toplu taşımayla, saatine göre"))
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
        h.append(button(icon="object-flip-vertical-symbolic", tip=tr("Swap", "Yer değiştir"), on_click=swap, css=("flat",)))
        h.append(self._options_button())
        h.append(self._when_choice())
        p.add(h, self._clock_row() if self.when != "now" else None)
        dots = [Dot(q[0], q[1], c, 6, 0x101214) for q, c in ((self.a, GREEN), (self.b, RED)) if q]
        self.view.overlay(dots=dots)
        if self.a or self.b or not self.nets:
            bg(self.network, lambda *_: None)  # ready by the time both ends are set
        if not self.a or not self.b:
            if not self.picking:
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

    def _again_soon(self, ms=450):
        """Searches again in a moment, unless something else is changed until then."""
        if self.timer:
            GLib.source_remove(self.timer)
        token = self.p.token

        def search():
            self.timer = 0
            if token == self.p.token and getattr(self, "out", None):
                self._search()
            return GLib.SOURCE_REMOVE
        self.timer = GLib.timeout_add(ms, search)

    def _options_button(self):
        """What may be ridden, how careful changes are, and how many."""
        s = self.win.settings
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
        m = Gtk.MenuButton(icon_name="preferences-system-symbolic", popover=Gtk.Popover(child=box), css_classes=["flat"], tooltip_text=tr("Which lines, and how careful", "Hangi hatlar, ne kadar ihtiyatlı"))
        names = {"bus": tr("Bus and metrobüs", "Otobüs ve metrobüs"), "rail": tr("Metro, tram and train", "Metro, tramvay ve tren"), "ferry": tr("Ferry", "Vapur"), "dolmus": tr("Dolmuş and minibus", "Dolmuş ve minibüs")}

        def allow(k, on):
            if k == "dolmus":
                s["dolmus"] = on
            else:
                s["skip"] = [x for x in s["skip"] if x != k] + ([] if on else [k])
            self._again_soon()
        for k, modes in KINDS:
            c = Gtk.CheckButton(active=s["dolmus"] if k == "dolmus" else k not in s["skip"])
            h = Gtk.Box(spacing=8)
            h.append(dot(mode_color(modes[0]), 10))
            h.append(label(names[k]))
            c.set_child(h)
            c.connect("toggled", lambda c, k=k: allow(k, c.get_active()))
            box.append(c)

        def choice(title, key, items):
            box.append(section(title))
            g = Adw.ToggleGroup(css_classes=["kinds"])
            for k, t in items:
                g.add(Adw.Toggle(name=str(k), label=t))
            g.set_active_name(str(s[key]))
            g.connect("notify::active-name", lambda *_: (s.__setitem__(key, type(s[key])(g.get_active_name())), self._again_soon()))
            box.append(g)
        choice(tr("Time to spare at a change", "Aktarmada pay"), "margin", (("hasty", tr("None", "Yok")), ("normal", tr("1 min", "1 dk")), ("careful", tr("3 min", "3 dk"))))
        choice(tr("Changes at most", "En çok aktarma"), "rides", ((1, "0"), (2, "1"), (3, "2"), (4, "3")))
        return m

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
            self._again_soon()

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

    def _shift(self, sec):
        """The same search a little earlier or later."""
        if self.when == "now":
            self.when, self.at = "leave", int(time.time()) // 60 * 60
        self.at += sec
        self.p.pages[-1][1] = ()
        self.p.again()

    # ---------------------------------------------------------------- the ways found
    def _search(self, prefer=None):
        """Looks for journeys for the chosen time and lists them in [out]."""
        p, out = self.p, self.out
        prefer = prefer or next(iter(p.pages[-1][1]), None)
        if not out.get_first_child():
            out.append(spinner(tr("Finding journeys…", "Yolculuklar aranıyor…")))
        out.set_opacity(.55 if self.asked and out.get_first_child() else 1)
        self.asked = ask = self.asked + 1
        t, a, b, (sec, day, day0), want, arrive = p.token, self.a, self.b, self._clock(), self._want(), self.when == "arrive"

        def done(r, err):
            if t == p.token and ask == self.asked:
                p._clear(out)
                out.set_opacity(1)
                if r:
                    r.day, r.day0, r.asked, r.want, r.when = day, day0, sec, want, self.when
                self._ways(out, r, err, prefer)
        bg(lambda: journeys.plan(self.network(), a[:2], b[:2], sec, day, arrive, **want), done)

    def _colors(self, j):
        """A colour for every ride: the line's own on rails and water, one of a few for buses."""
        return [LEGS[i % len(LEGS)] if l.p.mode in (Mode.BUS, Mode.DOLMUS) else l.color for i, l in enumerate(j.legs)]

    def _ways(self, out, r, err, prefer):
        p, add = self.p, out.append
        if not r or not r.journeys:
            add(note(err or tr("Nothing goes between these places with what is allowed.", "İzin verilenlerle bu iki yer arasında sefer yok.")))
            return
        if self.when == "leave" and self.at < time.time() - 120:
            add(note(tr("This time is in the past.", "Bu saat geçmişte kaldı."), "warn"))
        js = r.journeys
        if self.when == "arrive" and all(r.day0 + j.leave < time.time() - 60 for j in js):
            add(note(tr("It is too late to be there by then.", "O saatte orada olmak için geç kalındı."), "warn"))
        if prefer:
            mine = [j for j in js if j.matches(prefer)]
            for j in mine[:1]:
                j.tags.insert(0, "saved")
            js = mine[:1] + [j for j in js if j not in mine[:1]]
            if not mine:
                add(note(tr(f"The saved lines ({prefer.replace('>', ' › ')}) are not a good way at this time. These are.",
                              f"Kayıtlı hatlar ({prefer.replace('>', ' › ')}) bu saatte iyi bir yol değil. İyi olanlar bunlar."), "warn"))
        if any(r.far):
            add(note(tr("No line stops near ", "Yakınında durak yok: ") + tr(" and ", " ve ").join(n for n, f in ((tr("the start", "başlangıç"), r.far[0]), (tr("the end", "varış"), r.far[1])) if f)
                     + tr("; the rest is on foot.", "; kalanı yürüyerek.")))
        lo, hi = min(j.leave for j in js), max(j.arrive for j in js)
        if self.when != "arrive" and lo > r.asked + 5400:
            add(note(tr(f"Nothing gets there sooner by leaving earlier: the first way leaves at {Times.clock(lo)}.", f"Daha erken çıkmak daha erken varmayı sağlamıyor: ilk yol {Times.clock(lo)} çıkışlı."), "warn"))
        hi = max(hi, min(max(j.late for j in js), hi + (hi - lo) // 3))
        h = Gtk.Box(margin_top=6)
        h.append(button(tr("Earlier", "Önce"), lambda: self._shift(-1200), "go-previous-symbolic", tr("20 minutes earlier", "20 dakika önce"), ("flat",)))
        h.append(Gtk.Box(hexpand=True))
        h.append(button(tr("Later", "Sonra"), lambda: self._shift(1200), "go-next-symbolic", tr("20 minutes later", "20 dakika sonra"), ("flat",)))
        add(h)
        axis = Axis(lo, hi)
        axis.set_margin_start(9)
        axis.set_margin_end(9)
        add(axis)
        now = time.time() - r.day0
        for j in js:
            add(self._card(r, j, lo, hi, now))
        if r.last is not None and r.last >= r.asked - 60:
            add(row(tr(f"Last way tonight: leave by {Times.clock(r.last)}", f"Bu gece son yol: en geç {Times.clock(r.last)} çıkış"), None,
                    dot(AMBER if r.last - r.asked < 7200 else GREEN), None, lambda: self._last(r)))
        if any(not j.sure for j in js):
            add(note(tr("“~”: the line goes every few minutes and only that is published, or it is an estimate.", "“~”: hattın yalnızca kaç dakikada bir geçtiği yayımlanıyor ya da saat tahmindir.")))
        self._draw(js[0], .75)
        self._fit_ends()
        p.refresh = p.again if self.when == "now" else None

    def _last(self, r):
        """The ways around the last one of the night."""
        self.when, self.at = "leave", r.day0 + r.last - 1200
        self.p.pages[-1][1] = ()
        self.p.again()

    def _head(self, j):
        a = "" if j.sure else "~"
        return f"{a}{Times.clock(j.leave)} → {a}{at_day(j.arrive)}"

    @staticmethod
    def _changes(j):
        n = len(j.legs) - 1
        return tr("Direct", "Aktarmasız") if not n else tr(f"{n} change{'s' if n > 1 else ''}", f"{n} aktarma")

    def _card(self, r, j, lo, hi, now):
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        h = Gtk.Box(spacing=6)
        h.append(label(self._head(j), "big", "time", hexpand=True))
        h.append(label(lasting(j.arrive - j.leave), "time"))
        v.append(h)
        v.append(Strip(j, self._colors(j), lo, hi, now if self.when == "now" else None))
        v.append(self._lines(j))
        first = j.legs[0]
        more = [self._changes(j), tr(f"{lasting(j.walk)} on foot", f"{lasting(j.walk)} yürüme")]
        if self.when == "now" and first.dep - now < 3600:
            m = int(j.leave - now) // 60
            more.insert(0, tr("leave now", "hemen çıkın") if m <= 0 else tr(f"leave in {m} min", f"{m} dk sonra çıkın"))
        v.append(label(" · ".join(more), "sub", wrap=True))
        if len(j.legs) > 1:
            v.append(self._trust(r, j))
        if any(l.last for l in j.legs):
            l = next(l for l in j.legs if l.last)
            v.append(label(self._dont_miss(j, l), "sub", "warn", wrap=True))
        if j.tags:
            w = Adw.WrapBox(child_spacing=5, line_spacing=4)
            for t in j.tags:
                w.append(label(tr("Saved", "Kayıtlı") if t == "saved" else journeys.tag_name(t), "tag"))
            v.append(w)
        b = Gtk.Button(child=v, css_classes=["card-row", "flat"], margin_top=6)
        b.connect("clicked", lambda *_: self.p.show(self.legs, r, j))
        m = Gtk.EventControllerMotion()
        m.connect("enter", lambda *_: self._draw(j, .85))
        b.add_controller(m)
        return b

    def _lines(self, j):
        h = Adw.WrapBox(child_spacing=5, line_spacing=4)
        for i, (l, c) in enumerate(zip(j.legs, self._colors(j))):
            if i:
                h.append(label("›"))
            h.append(badge(l.ref, c))
            if l.also:
                h.append(label("/ " + " / ".join(p.ref or p.name for p, _, _ in l.also[:3]) + (f" +{len(l.also) - 3}" if len(l.also) > 3 else ""), "sub"))
        return h

    @staticmethod
    def _dont_miss(j, l):
        """A ride that costs much when it is missed."""
        t = about(l, l.dep)
        if not l.missed:
            return tr(f"{l.ref} at {t} is the last one", f"{t} {l.ref} son sefer")
        cost = lasting(l.missed[0].arrive - j.arrive)
        return tr(f"Don't miss {l.ref} at {t}: the next way is there {cost} later", f"{t} {l.ref} kaçmasın: sonraki yol {cost} geç varır")

    def _trust(self, r, j):
        """How sure the changes are, and what happens otherwise."""
        h = Gtk.Box(spacing=7)
        over = r.when == "arrive" and j.arrive <= r.asked < j.late
        h.append(dot((AMBER if over else GREEN, AMBER, AMBER, RED)[j.risk], 9))
        t = (tr("Safe changes", "Rahat aktarma"), tr("Safe changes, but don't miss the last one", "Aktarmalar rahat, ama sonuncuyu kaçırmayın"),
             tr("Changes are a bit tight", "Aktarmalar biraz sıkışık"), tr("A change is likely missed", "Aktarma kaçabilir"))[j.risk]
        if j.late > j.arrive + 60:
            t += tr(f"; if one fails: {at_day(j.late)}", f"; kaçarsa varış {at_day(j.late)}") + (tr(", too late", ", geç kalırsınız") if over else "")
        h.append(label(t, "sub", wrap=True))
        return h

    # ---------------------------------------------------------------- on the map
    def _draw(self, j, alpha=1.0, fork=None):
        """[fork]: (the leg's number, a way) drawn dashed beside the journey."""
        lines, colors = [], self._colors(j)
        if fork:
            for l, c in zip(fork[1].legs, self._colors(fork[1].j)):
                lines.append(Line(l.shape(), c, 4, dashed=True))
        lines += [Line(l.shape(), c, 5, alpha=.35 if fork and i >= fork[0] else alpha) for i, (l, c) in enumerate(zip(j.legs, colors))]
        seq = [self.a[:2]]
        for l in j.legs:
            seq += [l.place(l.i), l.place(l.j)]
        seq.append(self.b[:2])
        for q, r in zip(seq[::2], seq[1::2]):
            if geo.dist(*q, *r) > 40:
                lines.append(Line([[q[1], q[0], r[1], r[0]]], 0x9AA3AD, 3, casing=False, dashed=True))
        dots = []
        for l, c in zip(j.legs, colors):
            dots += [Dot(*l.place(l.i), 0xFFFFFF, 4, c, l.board), Dot(*l.place(l.j), 0xFFFFFF, 4, c, l.alight)]
        dots += [Dot(*self.a[:2], GREEN, 6, 0x101214), Dot(*self.b[:2], RED, 6, 0x101214)]
        self.view.overlay(lines, dots, fade=True)

    def _fit_ends(self):
        k = self.a, self.b
        if getattr(self, "fitted", None) != k:
            self.fitted = k
            self.view.fit(geo.bbox((self.a, self.b)), 16)

    # ---------------------------------------------------------------- one journey, step by step
    def legs(self, r, j):
        p = self.p
        p.head(self._head(j), f"{self.a[2]} → {self.b[2]}")
        self._draw(j)
        colors = self._colors(j)
        self.live = []  # what goes on with the clock: functions of the seconds since midnight
        clock = label("", "note", wrap=True, margin_top=4)
        p.fill(Strip(j, colors, j.leave, max(j.arrive, min(j.late, j.arrive + (j.arrive - j.leave) // 2))),
               label(f"{lasting(j.arrive - j.leave)} · {self._changes(j)} · " + tr(f"{lasting(j.walk)} on foot", f"{lasting(j.walk)} yürüme"), "sub", wrap=True, margin_top=4),
               self._trust(r, j) if len(j.legs) > 1 else None, clock)
        if r.when != "now":
            clock.set_label((tr("To be there by ", "En geç varış: ") if r.when == "arrive" else tr("Leaving from ", "En erken çıkış: ")) + f"{day_name(r.day0 + r.asked)} {Times.clock(r.asked)}")
        self.live.append(lambda now: self._say(clock, j, now) if 0 <= now - j.leave + 5400 and now < j.arrive + 600 else None)
        p.add(self._step(Times.clock(j.leave), tr(f"Leave, {lasting(j.legs[0].walk)} on foot", f"Çıkın, {lasting(j.legs[0].walk)} yürüyün"), GREEN, j.leave))
        for n, (l, c) in enumerate(zip(j.legs, colors)):
            self._leg(r, j, n, l, c)
        p.add(self._step(about(j.legs[-1], j.arrive), tr(f"There, after {lasting(j.end)} on foot", f"Varış, {lasting(j.end)} yürüdükten sonra"), RED, j.arrive))
        if j.guessed:
            refs = " · ".join(dict.fromkeys(l.ref for l in j.legs if l.kind == journeys.GUESS))
            p.add(note(tr(f"No times are published for {refs}: usual hours and gaps for its kind are assumed.", f"{refs} için yayımlanmış saat yok: türünün olağan saatleri ve sıklığı varsayıldı.")))
        p.add(note(tr("How late vehicles usually are is assumed, not measured. Walking times are from straight lines.", "Araçların olağan gecikmesi ölçüm değil varsayımdır. Yürüme süreleri kuş uçuşu mesafeden hesaplanır.")))
        p.add(bar(button(tr("Save", "Kaydet"), lambda: self._save(j), "starred-symbolic"), button(tr("Copy as text", "Metin olarak kopyala"), lambda: self._copy(j), "edit-copy-symbolic")))

        def tick():
            now = time.time() - r.day0
            for f in self.live:
                f(now)
        tick()
        p.refresh = tick

    def _step(self, clock, text, color, t, css=()):
        """A point of the way: its time, a mark and what to do."""
        h = Gtk.Box(spacing=9, css_classes=["item", *css])
        h.append(label(clock, "time", width_chars=6, xalign=1))
        h.append(dot(color))
        h.append(label(text, wrap=True, hexpand=True))
        self.live.append(lambda now: h.add_css_class("past") if now > t + 60 else h.remove_css_class("past"))
        return h

    def _say(self, out, j, now):
        """What to do now, while the journey goes on."""
        def m(t):
            return max(0, int(t - now + 30) // 60)
        if now < j.leave:
            t = tr(f"Leave in {m(j.leave)} min", f"{m(j.leave)} dk sonra çıkın")
        else:
            t = tr(f"There in {m(j.arrive)} min", f"{m(j.arrive)} dk sonra varış")
            for l in j.legs:
                if now < l.dep:
                    t = tr(f"{l.ref} leaves {l.board} in {m(l.dep)} min", f"{l.ref} {m(l.dep)} dk sonra kalkıyor: {l.board}")
                    break
                if now < l.arr:
                    t = tr(f"Get off at {l.alight} in {m(l.arr)} min", f"{m(l.arr)} dk sonra inin: {l.alight}")
                    break
        out.set_label(t)
        out.add_css_class("big")

    def _leg(self, r, j, n, l, color):
        p = self.p
        # the change before it
        if n:
            q = j.legs[n - 1]
            gap = tr(f"{lasting(l.walk)} on foot to {l.board}", f"{lasting(l.walk)} yürüyün: {l.board}") if l.walk > 60 else tr("Change here", "Burada aktarma")
            spare = (l.dep - l.at) // 60
            s = Gtk.Box(spacing=9, css_classes=["item"])
            s.append(label("", width_chars=6))
            s.append(dot(GREEN if l.sure >= 85 or l.missed and l.missed[0].arrive <= j.arrive + 600 else AMBER if l.sure >= 60 else RED, 9))
            s.append(label(gap + " · " + (tr(f"comes about every {l.every // 60} min", f"yaklaşık {l.every // 60} dk'da bir") if l.about else tr(f"{spare} min to spare", f"{spare} dk pay")), "sub", wrap=True, hexpand=True))
            p.add(s)
        # the ride
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["card-row"], margin_top=4, margin_bottom=2)
        h = Gtk.Box(spacing=8)
        h.append(badge(l.ref, color))
        h.append(label("→ " + l.head, wrap=True, hexpand=True))
        if s := l.p.store and (l.p.store, l.p.variant) or l.p.variant:
            of = l.net.of[l.p.stops[l.i]]
            h.append(button(icon="go-next-symbolic", tip=tr("The line, its stops and times", "Hat, durakları ve saatleri"), css=("flat", "circular"), on_click=lambda: p.show(self.line, *s, of and of[1])))
        v.append(h)
        v.append(self._step(about(l, l.dep), l.board, color, l.dep))
        calls = l.calls()
        if len(calls) > 2:
            x = Gtk.Expander(label=tr(f"{len(calls) - 1} stops, {lasting(l.arr - l.dep)}", f"{len(calls) - 1} durak, {lasting(l.arr - l.dep)}"), margin_start=10, css_classes=["sub"])

            def fill(*_):
                if not x.get_child():
                    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=4)
                    for name, t in calls[1:-1]:
                        c = Gtk.Box(spacing=9)
                        c.append(label(about(l, t), "time", width_chars=6, xalign=1))
                        c.append(label(name, hexpand=True))
                        b.append(c)
                    x.set_child(b)
            x.connect("notify::expanded", fill)
            v.append(x)
        v.append(self._step(about(l, l.arr), l.alight, color, l.arr))
        if l.also:
            w = Adw.WrapBox(child_spacing=5, line_spacing=4)
            w.append(label(tr("Whichever comes first, also", "Hangisi önce gelirse, ayrıca"), "sub"))
            for q, i, _ in l.also[:12]:
                w.append(badge(q.ref or q.name, q.color))
            v.append(w)
        self._forks(v, r, j, n, l)
        p.add(v)

    def _forks(self, v, r, j, n, l):
        """What to do when one is late for a ride, or early."""
        if l.last:
            v.append(label(self._dont_miss(j, l), "warn", wrap=True))
        if not l.missed and not l.early:
            return
        x = Gtk.Expander(css_classes=["fork"], expanded=n > 0 and j.risk > 1)
        best = l.missed[0] if l.missed else None
        own = self._colors(j)[n]
        others = [c for c in LEGS if c != own]
        lines = list(dict.fromkeys(w.legs[0].p.line for w in (*l.missed, *l.early, *l.ways) if not w.same and w.legs[0].p.mode in (Mode.BUS, Mode.DOLMUS)))

        def color(w):
            """One line, one colour, in the strip and in the rows."""
            x = w.legs[0]
            return own if w.same else others[lines.index(x.p.line) % len(others)] if x.p.line in lines else x.color
        t = tr("If you miss it", "Kaçırırsanız") + (f": {best.legs[0].ref} {about(best.legs[0], best.dep)}, {later(best.arrive - j.arrive)}" if best else tr(": nothing goes any more", ": başka sefer yok"))
        x.set_label_widget(label(t, "sub", wrap=True))
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=6)

        def ways(title, l_):
            if l_:
                b.append(label(title, "section"))
                for w in l_:
                    b.append(self._way(r, j, n, w, color(w)))

        def fill(*_):
            if b.get_first_child():
                return
            if len(l.ways) > 1:
                b.append(label(tr("When do you get to the stop? Drag the handle.", "Durağa kaçta varıyorsunuz? Tutamacı sürükleyin."), "sub", wrap=True))
                f, say = Forks(l, color), label("", wrap=True)

                def at(_, t):
                    w = l.best(t)
                    say.set_label(tr("There at ", "Durakta ") + Times.clock(t) + ": " + ((tr("nothing more in this hour", "bu saat içinde başka sefer yok")) if not w else
                                  f"{w.legs[0].ref} {about(w.legs[0], w.dep)} → {about(w.legs[-1], w.arrive)}, {later(w.arrive - j.arrive)}"))
                f.connect("at", at)
                at(f, l.at)
                b.append(f)
                b.append(say)
            ways(tr("Missed it", "Kaçırdıysanız"), l.missed)
            ways(tr("Earlier than planned", "Erken vardıysanız"), l.early)
            b.append(bar(button(tr("I missed it: search from this stop", "Kaçırdım: bu duraktan ara"), lambda: self._from_here(r, l), "mail-forward-symbolic", css=("flat",))))
        x.set_child(b)
        x.connect("notify::expanded", fill)
        if x.get_expanded():
            fill()
        v.append(x)

    def _way(self, r, j, n, w, first):
        """A fork as a row: its rides, when it leaves and is there; a click takes it."""
        h = Adw.WrapBox(child_spacing=4, line_spacing=3)
        for i, (l, c) in enumerate(zip(w.legs, [first, *self._colors(w.j)[1:]])):
            if i:
                h.append(label("›"))
            h.append(badge(l.ref, c))
        o = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        o.append(h)
        t = f"{about(w.legs[0], w.dep)} → {about(w.legs[-1], w.arrive)} · " + (tr(f"catches the same {w.back}: nothing lost", f"aynı {w.back} seferine yetişir: kayıp yok") if w.back else later(w.arrive - j.arrive))
        if w.same:
            t = (tr("The next one: ", "Bir sonraki: ") if w.dep > j.legs[n].dep else tr("The one before: ", "Bir önceki: ")) + t
        o.append(label(t, "sub", wrap=True))
        if (first := w.legs[0]).walk > 120:
            o.append(label(tr(f"from {first.board}, {lasting(first.walk)} on foot", f"{first.board} durağından, {lasting(first.walk)} yürüme"), "sub", wrap=True))
        b = Gtk.Button(child=o, css_classes=["flat", "item"], tooltip_text=tr("Take this way instead", "Bunun yerine bu yolu seç"))
        b.connect("clicked", lambda *_: self._take(r, j, n, w))
        m = Gtk.EventControllerMotion()
        m.connect("enter", lambda *_: self._draw(j, fork=(n, w)))
        m.connect("leave", lambda *_: self._draw(j))
        b.add_controller(m)
        return b

    def _take(self, r, j, n, w):
        t, b, net = self.p.token, self.b, j.net

        def done(x, err):
            if t == self.p.token:
                self.p.show(self.legs, r, x) if x else self.win.toast(err)
        bg(lambda: journeys.switch(net, j, n, w, b[:2], r.day, **r.want), done)

    def _from_here(self, r, l):
        """The ride is gone and one stands at its stop: now, or when it is planned for."""
        self.a = (*l.place(l.i), l.board)
        if r.when == "now":
            self.when = "now"
        else:
            self.when, self.at = "leave", r.day0 + l.dep + 60
        self.fitted = None
        self.p.show(self.route)

    def _copy(self, j):
        out = [f"{self.a[2]} → {self.b[2]}, {self._head(j)}"]
        for l in j.legs:
            out.append(f"{about(l, l.dep)} {l.board}: {l.ref} → {l.head}" + (tr(" (or ", " (ya da ") + ", ".join(p.ref or p.name for p, _, _ in l.also[:6]) + ")" if l.also else ""))
            out.append(f"{about(l, l.arr)} {l.alight}")
        Gdk.Display.get_default().get_clipboard().set("\n".join(out))
        self.win.toast(tr("Copied", "Kopyalandı"))

    # ---------------------------------------------------------------- saved journeys
    def _save(self, j):
        a, b = list(self.a), list(self.b)
        e = Gtk.Entry(text=f"{a[2]} → {b[2]}", activates_default=True)
        d = Adw.AlertDialog(heading=tr("Name of the journey", "Yolculuğun adı"), body=tr("For example “Home → Work”", "Örneğin “Ev → İş”"), extra_child=e)
        d.add_response("no", tr("Cancel", "Vazgeç"))
        d.add_response("yes", tr("Save", "Kaydet"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("yes")

        def answer(_, r):
            if r == "yes":
                f = {"name": e.get_text().strip() or f"{a[2]} → {b[2]}", "a": a, "b": b, "lines": j.key}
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
