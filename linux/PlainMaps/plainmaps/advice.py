"""Where to fish on a day, from which hour to which, and for what (Advice.kt): the month (Fish.chance), the hours each fish feeds at,
and the weather. Rules of thumb, no measurement; the same numbers as in the Android app. No window needed."""
from math import acos, cos, degrees, exp, floor, isnan, nan, pi, radians, sin, tan

from . import geo
from .lang import tr

ASK = {"eymir", "abant", "manyas"}  # fishing there needs a permit or is not allowed: never suggested
NOT = {"trakonya", "balon", "gumus"}  # dangerous ones, and small fry nobody travels for
FIRST, LAST = 5, 24  # the hours of a day that count


class Sky:
    """The weather within the best hours."""

    def __init__(self, code, temp, wind, gust, dir, rain, wave):
        self.code, self.temp, self.wind, self.gust, self.dir, self.rain, self.wave = code, temp, wind, gust, dir, rain, wave


class Day:
    """[score] 0 … 95 in fives. [start] … [end]: the best hours. [fish]: [(fish, score)]. [danger]: why not to go at all. [tips]: what the weather means."""

    def __init__(self, water, date, score, start, end, fish, danger, tips, sky):
        self.water, self.date, self.score, self.start, self.end, self.fish, self.danger, self.tips, self.sky = water, date, score, start, end, fish, danger, tips, sky


def suits(g, w):
    return w.kind != "sea" and w.id not in ASK and any(i not in NOT and not g.fish[i].forbidden for i in w.ids)


def sun(lat, lon, d):
    """Sunrise and sunset by the calendar (UTC+3), for when there is no forecast."""
    b = 2 * pi * (d.timetuple().tm_yday - 81) / 364
    decl = radians(23.45) * sin(b)
    eq = 9.87 * sin(2 * b) - 7.53 * cos(b) - 1.5 * sin(b)
    half = degrees(acos(min(1.0, max(-1.0, -tan(radians(lat)) * tan(decl) - .0145 / (cos(radians(lat)) * cos(decl)))))) / 15
    noon = 12 + 3 - lon / 15 - eq / 60
    return noon - half, noon + half


def hour(f, h, rise, set, cloud=nan):
    """How well a fish feeds in the hour from [h], 0 … 1. [cloud] in percent: under a grey sky the dusk lasts all day."""
    t = h + .5
    low = rise - 1 < t < rise + 2.5 or set - 2.5 < t < set + 1
    day, grey = rise < t < set, cloud > 75
    if f.time == "d":
        return 1 if low else (.75 if grey else .55) if day else .5
    if f.time == "n":
        return 1 if not day else .8 if low else .35
    if f.time == "g":
        return (.9 if low else 1) if day else .3
    return 1 if low else .85


def before(p, i):
    """The change of the pressure in the six hours up to [i]; NaN when not known."""
    return p.press[i] - p.press[i - 6] if i >= 6 else nan


def weather(f, p, i):
    """What the weather of an hour makes of it: 1 is neither good nor bad."""
    x, wind, rain, temp, wave, press = 1.0, p.wind[i], p.rain[i], p.temp[i], p.wave[i] if p.wave and i < len(p.wave) else nan, before(p, i)
    if not isnan(wind):
        x *= .95 if wind < 4 else 1 if wind <= 20 else .8 if wind <= 28 else .5 if wind <= 36 else .25
    if not isnan(rain):
        x *= 1 if rain < 1 else .75 if rain < 3 else .45
    if not isnan(temp):
        x *= .6 if temp < -3 else .8 if temp < 2 else .75 if temp > 33 else 1
    if not isnan(press):  # anglers swear by the pressure, but there is hardly any proof: it counts little
        x *= .9 if press < -6 else 1.05 if press < -1 else .95 if press > 5 else 1
    if not isnan(wave):
        if f.waves == "~":
            x *= .8 if wave < .3 else 1.15 if wave <= 1.2 else .5
        elif f.waves == "-":
            x *= 1.1 if wave <= .4 else .7 if wave <= .8 else .35
        else:
            x *= 1 if wave <= .8 else .7 if wave <= 1.3 else .35
    return x


def danger(p, i):
    """Why nobody should stand at the water in this hour, or None."""
    if p.code[i] >= 95:
        return tr("thunderstorm: a rod draws lightning", "gök gürültülü fırtına: kamış yıldırım çeker")
    if p.gust[i] > 60 or p.wind[i] > 42:
        return tr("storm wind", "fırtına")
    if p.wave and i < len(p.wave) and p.wave[i] > 2:
        return tr("high waves", "yüksek dalga")
    return None


def _five(x):
    """Good weather lifts a day above its month; from 60 up ever less of it counts, so that good days still differ and none is certain."""
    return min(95, max(0, floor((x if x <= 60 else 60 + 38 * (1 - exp((60 - x) / 38))) / 5 + .5) * 5))


def _mean(l):
    l = [v for v in l if not isnan(v)]
    return sum(l) / len(l) if l else nan


def _whole(v):
    return 0 if isnan(v) else floor(v + .5)


def day(g, w, date, data=None, now=0):
    """[now]: the hour it is, for today; what is past doesn't count. None when nothing can be caught there that day."""
    around = [w.id] if w.kind == "lake" else g.around(w.lat, w.lon)
    when = date.day, date.month
    fish = [(f, f.chance(when, around)) for f in (g.fish[i] for i in w.ids) if f.id not in NOT and not f.closed_now(w.lat, w.lon, when)]
    first = max(FIRST, now)
    if not fish or first > LAST - 2:
        return None
    p = data.near(w.lat, w.lon) if data else None
    at = p.day(date) if p else -1
    known = at >= 0
    rise, set = (p.rise[at // 24], p.set[at // 24]) if known else sun(w.lat, w.lon, date)
    risk = [danger(p, at + h) if known else None for h in range(LAST)]
    # what each fish is worth in each hour
    v = [[0 if risk[h] else n * hour(f, h, rise, set, p.cloud[at + h] if known else nan) * (weather(f, p, at + h) if known else 1) for h in range(LAST)] for f, n in fish]
    # the three best together make an hour
    hours = [sum(x * k for x, k in zip(sorted((l[h] for l in v), reverse=True), (.7, .2, .1))) for h in range(LAST)]
    best, start, end = 0, first, first + 2
    for n in (3, 2):
        for h in range(first, LAST - n + 1):
            m = sum(hours[h:h + n]) / n * (1.03 if n == 3 else 1)
            if not any(risk[h:h + n]) and m > best + .01:
                best, start, end = m, h, h + n
    l = sorted(((f, _five(sum(x[start:end]) / (end - start))) for (f, _), x in zip(fish, v)), key=lambda x: -x[1])
    any_risk = next((r for r in risk[first:] if r), None)
    bad, tips, sky = any_risk if best == 0 else None, [], None
    if known:
        r = range(at + start, at + end)
        mid = (r[0] + r[-1]) // 2
        wave = _mean([p.wave[i] for i in r if i < len(p.wave)]) if p.wave else nan
        wave = None if isnan(wave) else wave
        sky = Sky(max(_whole(p.code[i]) for i in r), _whole(_mean([p.temp[i] for i in r])), _whole(_mean([p.wind[i] for i in r])), max(_whole(p.gust[i]) for i in r),
                  p.dir[mid], sum(0 if isnan(p.rain[i]) else p.rain[i] for i in r), wave)
        press = before(p, mid)
        if press < -6:
            tips.append(tr("Pressure is dropping fast: the weather is breaking.", "Basınç hızla düşüyor: hava bozuyor."))
        elif press < -1:
            tips.append(tr("Pressure is falling slowly: many anglers take that for a good sign (unproven).", "Basınç yavaş yavaş düşüyor: balıkçılar iyiye yorar (kanıtlanmış değil)."))
        if sky.gust > 45 or sky.wind > 28:
            tips.append(tr("Strong wind: stay on the shore, find a sheltered side.", "Rüzgâr sert: tekneyle açılmayın, kuytu bir yer seçin."))
        if wave is not None and wave > 1.2:
            tips.append(tr("The sea is rough: keep off the rocks and moles.", "Deniz dalgalı: kayalık ve mendireklerden uzak durun."))
        elif wave is not None and wave > .5 and l[0][0].waves == "~":
            tips.append(tr(f"A moving sea suits {l[0][0].name}.", f"Hareketli deniz {l[0][0].name} için iyidir."))
        if _mean([p.cloud[i] for i in r]) > 75 and start > rise + 1 and end < set - 1:
            tips.append(tr("Under a grey sky fish feed in the day too.", "Kapalı havada balık gündüz de yemlenir."))
        if sky.temp <= 2:
            tips.append(tr("It is freezing: mind icy banks.", "Hava dondurucu: buzlu kıyıya dikkat edin."))
        if any_risk and not bad:
            tips.append(tr(f"Other hours that day: {any_risk}.", f"Günün başka saatlerinde: {any_risk}."))
    return Day(w, date, _five(best), start, end, l, bad, tips, sky)


def places(g, waters, date, data, lat, lon, now=0):
    """The places for a day, the best first. A far one has to be clearly better."""
    l = [d for w in waters if suits(g, w) and (d := day(g, w, date, data, now))]
    return sorted(l, key=lambda d: -(d.score - min(25, geo.dist(lat, lon, d.water.lat, d.water.lon) / 6000) - (100 if d.danger else 0)))
