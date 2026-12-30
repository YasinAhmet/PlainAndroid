package app.plain.maps

import app.plain.lang.tr
import java.time.LocalDate
import kotlin.math.PI
import kotlin.math.acos
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.tan

/**
 * Where to fish on a day, from which hour to which, and for what: the month (Fishing.chance), the hours each fish feeds at, and the weather.
 * Rules of thumb, no measurement. Nothing here needs Android.
 */
object Advice {
    /** [score] 0 … 95 in fives. [from] … [to]: the best hours. [danger]: why not to go at all. [tips]: what the weather means. */
    class Day(
        val water: Fishing.Water, val date: LocalDate, val score: Int, val from: Int, val to: Int, val fish: List<Pair<Fishing.Fish, Int>>, val danger: String?, val tips: List<String>, val sky: Sky?,
    )
    /** The weather within the best hours. */
    class Sky(val code: Int, val temp: Int, val wind: Int, val gust: Int, val dir: Float, val rain: Float, val wave: Float?)

    /** Fishing there needs a permit or is not allowed: never suggested. */
    private val ASK = setOf("eymir", "abant", "manyas")
    /** Dangerous ones, and small fry nobody travels for. */
    private val NOT = setOf("trakonya", "balon", "gumus")
    private const val FIRST = 5
    private const val LAST = 24

    fun suits(w: Fishing.Water) = !w.sea && w.id !in ASK && w.fish.any { it.id !in NOT && it.closed != "X" }

    /** Sunrise and sunset by the calendar (UTC+3), for when there is no forecast. */
    fun sun(lat: Double, lon: Double, d: LocalDate): Pair<Float, Float> {
        val n = d.dayOfYear; val b = 2 * PI * (n - 81) / 364
        val decl = Math.toRadians(23.45) * sin(b)
        val eq = 9.87 * sin(2 * b) - 7.53 * cos(b) - 1.5 * sin(b)
        val half = Math.toDegrees(acos((-tan(Math.toRadians(lat)) * tan(decl) - .0145 / (cos(Math.toRadians(lat)) * cos(decl))).coerceIn(-1.0, 1.0))) / 15
        val noon = 12 + 3 - lon / 15 - eq / 60
        return (noon - half).toFloat() to (noon + half).toFloat()
    }

    /** How well a fish feeds in the hour from [h], 0 … 1. [cloud] in percent: under a grey sky the dusk lasts all day. */
    fun hour(f: Fishing.Fish, h: Int, rise: Float, set: Float, cloud: Float): Float {
        val t = h + .5f
        val low = t > rise - 1f && t < rise + 2.5f || t > set - 2.5f && t < set + 1f
        val day = t > rise && t < set
        val grey = !cloud.isNaN() && cloud > 75
        return when (f.time) {
            'd' -> if (low) 1f else if (day) (if (grey) .75f else .55f) else .5f
            'n' -> if (!day) 1f else if (low) .8f else .35f
            'g' -> if (day) (if (low) .9f else 1f) else .3f
            else -> if (low) 1f else .85f
        }
    }

    /** What the weather of an hour makes of it: 1 is neither good nor bad. */
    fun weather(f: Fishing.Fish, p: Weather.Point, i: Int): Float {
        var x = 1f
        val wind = p.wind[i]; val rain = p.rain[i]; val temp = p.temp[i]; val wave = p.wave?.getOrNull(i) ?: Float.NaN
        if (!wind.isNaN()) x *= if (wind < 4) .95f else if (wind <= 20) 1f else if (wind <= 28) .8f else if (wind <= 36) .5f else .25f
        if (!rain.isNaN()) x *= if (rain < 1) 1f else if (rain < 3) .75f else .45f
        if (!temp.isNaN()) x *= if (temp < -3) .6f else if (temp < 2) .8f else if (temp > 33) .75f else 1f
        val was = p.press.getOrNull(i - 6) ?: Float.NaN
        if (!was.isNaN() && !p.press[i].isNaN()) (p.press[i] - was).let { x *= if (it < -6) .75f else if (it < -1) 1.1f else if (it > 5) .85f else 1f }
        if (!wave.isNaN()) x *= when (f.waves) {
            '~' -> if (wave < .3) .8f else if (wave <= 1.2) 1.15f else .5f
            '-' -> if (wave <= .4) 1.1f else if (wave <= .8) .7f else .35f
            else -> if (wave <= .8) 1f else if (wave <= 1.3) .7f else .35f
        }
        return x
    }

    /** Why nobody should stand at the water in this hour. */
    fun danger(p: Weather.Point, i: Int): String? = when {
        p.code[i] >= 95 -> tr("thunderstorm: a rod draws lightning", "gök gürültülü fırtına: kamış yıldırım çeker")
        p.gust[i] > 60 || p.wind[i] > 42 -> tr("storm wind", "fırtına")
        (p.wave?.getOrNull(i) ?: 0f) > 2f -> tr("high waves", "yüksek dalga")
        else -> null
    }

    /** [now]: the hour it is, for today; what is past doesn't count. Null when nothing can be caught there that day. */
    fun day(g: Fishing, w: Fishing.Water, date: LocalDate, data: Weather.Data?, now: Int = 0): Day? {
        val around = if (w.lake) listOf(w.id) else g.around(w.lat, w.lon)
        val fish = w.fish.filter { it.id !in NOT && !Fishing.closedOn(Fishing.season(it, w.lat, w.lon), date.dayOfMonth, date.monthValue) }
            .map { it to Fishing.chance(it, date.dayOfMonth, date.monthValue, around) }
        val first = maxOf(FIRST, now)
        if (fish.isEmpty() || first > LAST - 2) return null
        val p = data?.near(w.lat, w.lon)
        val at = p?.day(date) ?: -1
        val (rise, set) = if (at >= 0) p!!.rise[at / 24] to p.set[at / 24] else sun(w.lat, w.lon, date)
        val risk = Array(LAST) { h -> if (at >= 0) danger(p!!, at + h) else null }
        // what each fish is worth in each hour
        val v = fish.map { (f, n) -> FloatArray(LAST) { h ->
            if (risk[h] != null) 0f else n * hour(f, h, rise, set, if (at >= 0) p!!.cloud[at + h] else Float.NaN) * (if (at >= 0) weather(f, p!!, at + h) else 1f)
        } }
        // the three best together make an hour
        val hours = FloatArray(LAST) { h -> v.map { it[h] }.sortedDescending().let { it[0] * .7f + (it.getOrNull(1) ?: 0f) * .2f + (it.getOrNull(2) ?: 0f) * .1f } }
        var best = 0f; var from = first; var to = first + 2
        for (n in 3 downTo 2) for (h in first..LAST - n) {
            val m = (h until h + n).sumOf { hours[it].toDouble() }.toFloat() / n * (if (n == 3) 1.03f else 1f)
            if ((h until h + n).none { risk[it] != null } && m > best + .01f) { best = m; from = h; to = h + n }
        }
        val l = fish.indices.map { i -> fish[i].first to five((from until to).sumOf { v[i][it].toDouble() } / (to - from)) }.sortedByDescending { it.second }
        val bad = if (best == 0f) (first until LAST).firstNotNullOfOrNull { risk[it] } else null
        val tips = ArrayList<String>()
        var sky: Sky? = null
        if (at >= 0) {
            val r = at + from until at + to
            fun mean(a: FloatArray) = r.map { a[it] }.filter { !it.isNaN() }.let { if (it.isEmpty()) Float.NaN else it.average().toFloat() }
            fun int(x: Float) = if (x.isNaN()) 0 else x.roundToInt()
            val mid = (r.first + r.last) / 2
            val wave = p!!.wave?.let { mean(it) }?.takeIf { !it.isNaN() }
            sky = Sky(int(r.maxOf { p.code[it] }), int(mean(p.temp)), int(mean(p.wind)), int(r.maxOf { p.gust[it] }), p.dir[mid], r.sumOf { (if (p.rain[it].isNaN()) 0f else p.rain[it]).toDouble() }.toFloat(), wave)
            val was = p.press.getOrNull(mid - 6) ?: Float.NaN
            if (!was.isNaN()) (p.press[mid] - was).let {
                if (it < -6) tips.add(tr("Pressure is dropping fast: the weather is breaking, fish may stop feeding.", "Basınç hızla düşüyor: hava bozuyor, balık kesilebilir."))
                else if (it < -1) tips.add(tr("Pressure is falling slowly: fish tend to feed well.", "Basınç yavaş yavaş düşüyor: balık genelde iştahlı olur."))
                else if (it > 5) tips.add(tr("Pressure is rising fast: fish may be sluggish.", "Basınç hızla yükseliyor: balık durgun olabilir."))
            }
            if (sky.gust > 45 || sky.wind > 28) tips.add(tr("Strong wind: stay on the shore, find a sheltered side.", "Rüzgâr sert: tekneyle açılmayın, kuytu bir yer seçin."))
            if (wave != null && wave > 1.2) tips.add(tr("The sea is rough: keep off the rocks and moles.", "Deniz dalgalı: kayalık ve mendireklerden uzak durun."))
            else if (wave != null && wave > .5 && l.first().first.waves == '~') tips.add(tr("A moving sea suits ${l.first().first.name}.", "Hareketli deniz ${l.first().first.name} için iyidir."))
            if (r.map { p.cloud[it] }.average() > 75 && from > rise + 1 && to < set - 1) tips.add(tr("Under a grey sky fish feed in the day too.", "Kapalı havada balık gündüz de yemlenir."))
            if (sky.temp <= 2) tips.add(tr("It is freezing: mind icy banks.", "Hava dondurucu: buzlu kıyıya dikkat edin."))
            (first until LAST).firstNotNullOfOrNull { risk[it] }?.let { if (bad == null) tips.add(tr("Other hours that day: $it.", "Günün başka saatlerinde: $it.")) }
        }
        return Day(w, date, five(best.toDouble()), from, to, l, bad, tips, sky)
    }

    /** Good weather lifts a day above its month; from 60 up ever less of it counts, so that good days still differ and none is certain. */
    private fun five(x: Double) = (((if (x <= 60) x else 60 + 38 * (1 - exp((60 - x) / 38))) / 5).roundToInt() * 5).coerceIn(0, 95)

    /** The places for a day, the best first. A far one has to be clearly better. */
    fun places(g: Fishing, waters: List<Fishing.Water>, date: LocalDate, data: Weather.Data?, lat: Double, lon: Double, now: Int = 0): List<Day> =
        waters.filter(::suits).mapNotNull { day(g, it, date, data, now) }.sortedByDescending { it.score - minOf(25.0, Geo.dist(lat, lon, it.water.lat, it.water.lon) / 6000) - (if (it.danger != null) 100 else 0) }
}
