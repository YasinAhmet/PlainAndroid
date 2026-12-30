"""What to try today and this week (AdvicePages.kt): the page for all waters, the part of it on a water's own page, and the weather behind both."""
from datetime import datetime, timedelta
import time

from gi.repository import Adw, Gio, Gtk

from . import advice, fishing, geo, weather
from .fishart import Plate, score, stay
from .fishing import both, percent
from .lang import tr
from .widgets import badge, bar, bg, button, label, note, row, section

DAYS = (("Monday", "Pazartesi"), ("Tuesday", "Salı"), ("Wednesday", "Çarşamba"), ("Thursday", "Perşembe"), ("Friday", "Cuma"), ("Saturday", "Cumartesi"), ("Sunday", "Pazar"))


def day_name(d):
    n = (d - weather.today()).days
    return tr("Today", "Bugün") if n == 0 else tr("Tomorrow", "Yarın") if n == 1 else tr(*DAYS[d.weekday()])


def hours(d):
    return f"{d.start % 24:02d}:00–{d.end % 24:02d}:00"


def short(f):
    return f.name.split(" (")[0]


def names(d, n):
    """What to go for: the best, and what is at least half as good."""
    return ", ".join(short(f) for f, v in ([x for x in d.fish if x[1] >= max(10, d.fish[0][1] // 2)] or d.fish[:1])[:n])


def sky(s, brief=False):
    if not s:
        return ""
    wind, w = weather.wind(s.dir), s.wave is not None and (not brief or s.wave >= .3)
    return (f"{weather.glyph(s.code)} {s.temp}°" + (" · " if brief else f" {weather.word(s.code)} · " + tr("wind ", "rüzgâr ")) + f"{s.wind} km/h {wind.split(chr(32) + chr(40))[0] if brief else wind}"
            + (tr(" · waves ", " · dalga ") + f"{s.wave:.1f} m" if w else "") + (tr(" · rain ", " · yağış ") + f"{s.rain:.1f} mm" if s.rain >= .2 else ""))


class AdvicePage:
    def __init__(self, mode):
        self.mode, self.win, self.view = mode, mode.win, mode.view
        self.busy, self.failed, self.tried = False, None, 0

    @property
    def g(self):
        return self.mode.g

    # ---------------------------------------------------------------- the weather
    def tick(self):
        """Fetches the weather by itself once a day while fishing mode is on, without a word when it fails."""
        if not self.win.settings["weather"] or self.win.settings["offline"] or time.time() - self.tried < 3600:
            return
        n = Gio.NetworkMonitor.get_default()
        if n.get_network_available() and not n.get_network_metered():
            self.sync(False)

    def sync(self, asked):
        if self.busy:
            return
        if self.win.settings["offline"]:
            self.failed = tr("Offline mode is on (Settings)", "Çevrimdışı kip açık (Ayarlar)")
            return self._again()
        self.busy, self.failed, self.tried = True, None, time.time()
        if asked:
            self._again()

        def work():
            d = weather.data()  # read here: not on the main thread
            return weather.fetch(self.g.waters) if asked or not d or d.day != weather.today() else None

        def done(r, err):
            self.busy = False
            if asked:
                self.failed = err
            if r or asked:
                self._again()
        bg(work, done)

    def _again(self):
        p = self.win.panels["map"]
        if p is self.win.panel and p.pages and p.pages[-1][0] in (self.page, self.mode.home, self.mode.water, self.mode.sea):
            p.again()

    def _bar(self):
        """When the weather is from, and the button to fetch it."""
        d = weather.data()
        text = self.failed or (tr("Fetching the weather…", "Hava durumu çekiliyor…") if self.busy else tr("No weather yet: the advice goes by the season only.", "Hava durumu henüz yok: öneriler yalnızca mevsime göre.") if not d else
                               tr("Weather of ", "Hava durumu: ") + datetime.fromtimestamp(d.at, weather.ZONE).strftime("%d.%m.%Y %H:%M") + ("" if d.day == weather.today() else tr(" (old)", " (eski)")))
        h = Gtk.Box(spacing=8, margin_top=6)
        h.append(label(text, "sub", *(("warn",) if self.failed else ()), wrap=True, hexpand=True))
        b = button(tr("Get weather", "Havayı çek"), lambda: self.sync(True))
        b.set_sensitive(not self.busy)
        h.append(b)
        return h

    # ---------------------------------------------------------------- the page
    def _now(self, i):
        """What is past of day [i] doesn't count."""
        return weather.now().hour + 1 if i == 0 else 0

    def _best(self, i, la, lo):
        return advice.places(self.g, self.mode.nearby(la, lo), weather.today() + timedelta(days=i), weather.data(), la, lo, self._now(i))

    def _line(self, start, name, d, sub, go):
        return row(name, sub, start, stay() if d.danger else score(d.score), go, sub_lines=5, wrap=True)

    def page(self, i=0):
        p, (la, lo), today = self.win.panel, self.view.center, weather.today()
        p.head(tr("What to try", "Öneriler"), tr("Where, when and for what, by the season and the weather", "Mevsime ve havaya göre nereye, kaçta, hangi balığa"))
        self.view.overlay()
        self.view.set_mark()

        def pick(n):
            p.pages[-1][1] = (n,)
            p.again()
        chips = bar(*(button(day_name(today + timedelta(days=n)), lambda n=n: pick(n), css=("chip", *(("suggested-action",) if n == i else ()))) for n in range(weather.DAYS)), spacing=4)
        p.fill(self._bar(), chips)
        l = self._best(i, la, lo)
        if not l:
            p.add(note(tr("Nothing more for today. See tomorrow.", "Bugün için geç oldu. Yarına bakın.") if i == 0 else tr("Nothing can be caught here that day.", "O gün burada avlanabilecek balık yok.")))
        else:
            top = l[0]
            if top.danger:
                p.add(note(tr(f"Better stay at home: {top.danger}.", f"Evde kalmak daha iyi: {top.danger}."), "warn"))
            elif top.score < 30:
                p.add(note(tr("A weak day everywhere; this is the best of it.", "Her yerde zayıf bir gün; en iyileri bunlar.")))
            else:
                f = top.fish[0][0]
                p.add(self.mode.wiki.text(tr(f"Try {top.water.name} between {hours(top)}, for {f.name}. ", f"{top.water.name}, {hours(top)} arası, {short(f)} denenir. ") + tr("Bait: ", "Yem: ") + both(f.bait) + "." + "".join(f" {t}" for t in top.tips)))
            for name, kind in ((tr("By the sea", "Denizde"), "spot"), (tr("Lakes and reservoirs", "Göl ve barajlarda"), "lake")):
                x = [d for d in l if d.water.kind == kind][:6]
                if x:
                    p.add(section(name), *(self._line(Plate(d.fish[0][0].id, 88), d.water.name, d, (d.danger or f"{hours(d)} · {names(d, 3)}") + "\n" + geo.fmt(geo.dist(la, lo, d.water.lat, d.water.lon))
                                                      + (" · " + sky(d.sky, True) if d.sky and not d.danger else ""), lambda d=d: p.show(self.mode.water, d.water, True)) for d in x))
        p.add(section(tr("The best of each day this week", "Bu hafta gün gün en iyisi")))
        for n in range(weather.DAYS):
            if b := next(iter(self._best(n, la, lo) if n != i else l), None):
                p.add(self._line(label(weather.glyph(b.sky.code) if b.sky else "🎣", "big", width_chars=3, xalign=0.5), day_name(b.date), b, b.danger or f"{b.water.name} · {hours(b)} · {names(b, 2)}", lambda n=n: pick(n)))
        auto = Adw.SwitchRow(title=tr("Get the weather every day", "Havayı her gün kendisi çeksin"), subtitle=tr("While Plain Maps is open and fishing mode is on; not on a metered connection", "Plain Maps ve balık modu açıkken; kotalı bağlantıda çekmez"), active=self.win.settings["weather"])
        auto.connect("notify::active", lambda *_: (self.win.settings.__setitem__("weather", auto.get_active()), self.tick()))
        g = Adw.PreferencesGroup(margin_top=14)
        g.add(auto)
        p.add(g, note(tr("An estimate from rules of thumb: season, feeding hours, wind, rain, pressure and waves. Check the rules of the place and the official storm warnings before you go. Weather: Open-Meteo.com (CC BY 4.0).",
                         "Genel kurallardan çıkan bir tahmindir: mevsim, yemlenme saatleri, rüzgâr, yağış, basınç ve dalga. Gitmeden yerin kurallarına ve resmî fırtına uyarılarına bakın. Hava durumu: Open-Meteo.com (CC BY 4.0)."), "sub"))

    def link(self):
        """The way to the page, on fishing mode's first page."""
        b = next(iter(self._best(0, *self.view.center)), None)
        return row(tr("What to try", "Öneriler"), tr("Where to go today and this week", "Bugün ve bu hafta nereye gidilir") if not b or b.danger else tr("Today: ", "Bugün: ") + f"{b.water.name} · {hours(b)} · {names(b, 2)}",
                   Gtk.Image(icon_name="starred-symbolic"), None, lambda: self.win.panel.show(self.page))

    # ---------------------------------------------------------------- on a water's page
    def of(self, w):
        """Today or the next day it is worth going, and the week."""
        if not advice.suits(self.g, w):
            return []
        week = [d for n in range(weather.DAYS) if (d := advice.day(self.g, w, weather.today() + timedelta(days=n), weather.data(), self._now(n)))]
        best = max((d for d in week if not d.danger), key=lambda d: d.score, default=None)
        if not best:
            return []
        f, days = best.fish[0][0], Adw.WrapBox(child_spacing=6, line_spacing=6, margin_top=8)
        for d in week:
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["day", *(("on",) if d is best else ())])
            v.append(label(day_name(d.date), "tiny", xalign=0.5))
            h = Gtk.Box(spacing=5, halign=Gtk.Align.CENTER)
            if d.sky:
                h.append(label(weather.glyph(d.sky.code)))
            h.append(badge("⚠" if d.danger else percent(d.score), 0xD9534F if d.danger else fishing.color(d.score)))
            v.append(h)
            v.append(label(tr("don't go", "gitmeyin") if d.danger else hours(d), "tiny", xalign=0.5))
            v.set_tooltip_text(d.danger or names(d, 3) + ("\n" + sky(d.sky) if d.sky else ""))
            days.append(v)
        text = self.mode.wiki.text
        return [section(tr("What to try here", "Burası için öneri")),
                text(f"{day_name(best.date)} {hours(best)} · {names(best, 3)}" + (tr(" (a weak week)", " (zayıf bir hafta)") if best.score < 30 else ""), "big"),
                note(sky(best.sky), "sub") if best.sky else None, text(tr("Bait: ", "Yem: ") + both(f.bait)), text(both(f.how)), *(note(t, "sub") for t in best.tips), days, self._bar()]
