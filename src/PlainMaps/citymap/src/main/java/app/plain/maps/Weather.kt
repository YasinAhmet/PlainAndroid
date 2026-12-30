package app.plain.maps

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import app.plain.lang.tr
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import kotlin.math.roundToInt

/**
 * The week's weather at the guide's waters, for the fishing advice: Open-Meteo (CC BY 4.0), over Wi-Fi only, kept in a file. It is asked
 * for the waters' own places, never for where the user is.
 */
object Weather {
    val ZONE: ZoneId = ZoneId.of("Europe/Istanbul")
    const val DAYS = 7
    private const val AIR = "temperature_2m,precipitation,cloud_cover,wind_speed_10m,wind_direction_10m,wind_gusts_10m,pressure_msl,weather_code"

    /** Hour by hour from midnight of [first]; an hour nothing is known about is NaN. [wave] in metres, null inland. */
    class Point(
        val lat: Double, val lon: Double, val first: LocalDate, val temp: FloatArray, val rain: FloatArray, val cloud: FloatArray, val wind: FloatArray,
        val dir: FloatArray, val gust: FloatArray, val press: FloatArray, val code: FloatArray, val rise: FloatArray, val set: FloatArray, var wave: FloatArray? = null,
    ) {
        /** The index of a day's midnight, or -1 when the forecast doesn't hold the whole day. */
        fun day(d: LocalDate): Int { val n = java.time.temporal.ChronoUnit.DAYS.between(first, d).toInt(); return if (n < 0 || n * 24 + 24 > temp.size || n >= rise.size) -1 else n * 24 }
    }

    class Data(val at: Long, val points: List<Point>) {
        /** The forecast for a place: the closest within 40 km. */
        fun near(lat: Double, lon: Double) = points.minByOrNull { Geo.dist(lat, lon, it.lat, it.lon) }?.takeIf { Geo.dist(lat, lon, it.lat, it.lon) < 40_000 }
        val day: LocalDate get() = Instant.ofEpochMilli(at).atZone(ZONE).toLocalDate()
    }

    fun today(): LocalDate = LocalDate.now(ZONE)

    // ------------------------------------------------------------------ reading the answers
    private fun floats(a: JSONArray?) = FloatArray(a?.length() ?: 0) { a!!.optDouble(it, Double.NaN).toFloat() }
    private fun list(json: String): List<JSONObject> = if (json.trimStart().startsWith("[")) JSONArray(json).let { a -> List(a.length()) { a.getJSONObject(it) } } else listOf(JSONObject(json))
    private fun hour(iso: String) = iso.substringAfter('T').split(':').let { it[0].toInt() + it[1].toInt() / 60f }

    /** [places]: the lat, lon the answers were asked for, in their order; [seaIdx]: which of them [sea] holds. */
    fun parse(places: List<Pair<Double, Double>>, air: String, sea: String?, seaIdx: List<Int>): List<Point> {
        val out = list(air).mapIndexed { i, o ->
            val h = o.getJSONObject("hourly"); val d = o.getJSONObject("daily")
            fun day(k: String) = d.getJSONArray(k).let { a -> FloatArray(a.length()) { hour(a.getString(it)) } }
            Point(places[i].first, places[i].second, LocalDate.parse(h.getJSONArray("time").getString(0).take(10)), floats(h.optJSONArray("temperature_2m")), floats(h.optJSONArray("precipitation")),
                floats(h.optJSONArray("cloud_cover")), floats(h.optJSONArray("wind_speed_10m")), floats(h.optJSONArray("wind_direction_10m")), floats(h.optJSONArray("wind_gusts_10m")),
                floats(h.optJSONArray("pressure_msl")), floats(h.optJSONArray("weather_code")), day("sunrise"), day("sunset"))
        }
        if (sea != null) list(sea).forEachIndexed { n, o ->
            val w = floats(o.getJSONObject("hourly").optJSONArray("wave_height"))
            if (w.any { !it.isNaN() }) out[seaIdx[n]].wave = w
        }
        return out
    }

    // ------------------------------------------------------------------ keeping and getting
    @Volatile private var kept: Data? = null
    private fun file(ctx: Context) = File(ctx.filesDir, "fishing_weather.json")
    private fun prefs(ctx: Context) = ctx.getSharedPreferences("fishing_weather", Context.MODE_PRIVATE)

    fun data(ctx: Context): Data? = kept ?: synchronized(this) {
        kept ?: try {
            val o = JSONObject(file(ctx).readText()); val p = o.getJSONArray("places"); val s = o.getJSONArray("sea_of")
            Data(o.getLong("at"), parse(List(p.length() / 2) { p.getDouble(it * 2) to p.getDouble(it * 2 + 1) }, o.getString("air"), o.optString("sea").ifEmpty { null }, List(s.length()) { s.getInt(it) }))
        } catch (_: Exception) { null }.also { kept = it }
    }

    /** Fetches on its own once a day (Wi-Fi). */
    fun auto(ctx: Context) = prefs(ctx).getBoolean("auto", true)
    fun setAuto(ctx: Context, on: Boolean) { prefs(ctx).edit().putBoolean("auto", on).apply() }

    /** Which waters to ask for: those on the downloaded cities' maps, neighbours together. */
    fun choose(ctx: Context, waters: List<Fishing.Water>) {
        prefs(ctx).edit().putString("places", places(waters).joinToString(";") { "${it.first},${it.second},${if (it.third) 1 else 0}" }).apply()
    }

    /** (lat, lon, by the sea), one for the waters of each fifth of a degree. */
    fun places(waters: List<Fishing.Water>) = waters.filter { !it.sea && it.fish.isNotEmpty() }
        .groupBy { Triple(Math.floor(it.lat * 5).toInt(), Math.floor(it.lon * 5).toInt(), it.spot) }
        .map { (k, l) -> l.minByOrNull { Geo.dist(it.lat, it.lon, l.sumOf { w -> w.lat } / l.size, l.sumOf { w -> w.lon } / l.size) }!!.let { Triple(it.lat, it.lon, k.third) } }.take(60)

    /** Fetches now; throws with a message for the user. Not on the main thread. */
    @Synchronized fun fetch(ctx: Context): Data {
        val net = Net.wifi(ctx) ?: throw IOException(tr("Connect to Wi-Fi first. The weather never uses mobile data.", "Önce Wi-Fi'a bağlanın. Hava durumu mobil veri kullanmaz."))
        val p = prefs(ctx).getString("places", "")!!.split(';').filter { it.isNotEmpty() }.map { it.split(',').let { q -> Triple(q[0].toDouble(), q[1].toDouble(), q[2] == "1") } }
        if (p.isEmpty()) throw IOException(tr("No waters on the downloaded maps", "İndirilen haritalarda göl ya da mera yok"))
        fun ask(host: String, l: List<Triple<Double, Double, Boolean>>, what: String) = Net.text(net, "https://$host?latitude=${l.joinToString(",") { "${it.first}" }}&longitude=${l.joinToString(",") { "${it.second}" }}" +
            "&hourly=$what&timezone=Europe%2FIstanbul&forecast_days=$DAYS")
        val air = try { ask("api.open-meteo.com/v1/forecast", p, "$AIR&daily=sunrise,sunset") }
            catch (e: IOException) { throw IOException(tr("The weather service did not answer. Try again later.", "Hava durumu servisi yanıt vermedi. Daha sonra yeniden deneyin."), e) }
        val coast = p.indices.filter { p[it].third }
        // without the waves the rest is still good
        val sea = if (coast.isEmpty()) null else try { ask("marine-api.open-meteo.com/v1/marine", coast.map { p[it] }, "wave_height") } catch (_: IOException) { null }
        val at = System.currentTimeMillis()
        val d = try { Data(at, parse(p.map { it.first to it.second }, air, sea, coast)) } catch (e: Exception) { throw IOException(tr("The weather service's answer could not be read.", "Hava durumu servisinin yanıtı okunamadı."), e) }
        val o = JSONObject().put("at", at).put("places", JSONArray(p.flatMap { listOf(it.first, it.second) })).put("sea_of", JSONArray(coast)).put("air", air).put("sea", sea ?: "")
        val f = file(ctx); val part = File(f.path + ".part")
        part.writeText(o.toString())
        if (!part.renameTo(f)) { part.delete(); throw IOException(tr("Could not save the weather", "Hava durumu kaydedilemedi")) }
        kept = d
        return d
    }

    /** The daily fetch while the app is closed: the system runs it once a day on Wi-Fi; off with fishing mode or its switch. */
    fun schedule(ctx: Context, on: Boolean) {
        try {
            val js = ctx.getSystemService(JobScheduler::class.java) ?: return
            if (!on) js.cancel(JOB)
            else if (js.getPendingJob(JOB) == null) js.schedule(JobInfo.Builder(JOB, ComponentName(ctx, WeatherJob::class.java)).setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED).setPeriodic(24 * 3600_000L).build())
        } catch (_: Exception) {}
    }
    private const val JOB = 4711

    // ------------------------------------------------------------------ in words
    fun glyph(code: Int) = when (code) { 0 -> "☀️"; 1, 2 -> "🌤️"; 3 -> "☁️"; 45, 48 -> "🌫️"; in 51..67, in 80..82 -> "🌧️"; in 71..77, 85, 86 -> "🌨️"; in 95..99 -> "⛈️"; else -> "🌡️" }
    fun word(code: Int) = when (code) {
        0 -> tr("clear", "açık"); 1, 2 -> tr("partly cloudy", "parçalı bulutlu"); 3 -> tr("overcast", "kapalı"); 45, 48 -> tr("fog", "sisli"); in 51..57 -> tr("drizzle", "çisenti")
        in 61..67 -> tr("rain", "yağmurlu"); in 71..77, 85, 86 -> tr("snow", "karlı"); in 80..82 -> tr("showers", "sağanak"); in 95..99 -> tr("thunderstorm", "gök gürültülü"); else -> ""
    }
    /** The wind's name, by where it blows from. */
    fun wind(dir: Float) = if (dir.isNaN()) "" else when ((dir / 45f).roundToInt() % 8) {
        0 -> tr("N", "yıldız (K)"); 1 -> tr("NE", "poyraz (KD)"); 2 -> tr("E", "gündoğusu (D)"); 3 -> tr("SE", "keşişleme (GD)")
        4 -> tr("S", "kıble (G)"); 5 -> tr("SW", "lodos (GB)"); 6 -> tr("W", "günbatısı (B)"); else -> tr("NW", "karayel (KB)")
    }
}

class WeatherJob : JobService() {
    override fun onStartJob(p: JobParameters): Boolean {
        if (!Weather.auto(this) || Weather.data(this)?.day == Weather.today()) return false
        kotlin.concurrent.thread(isDaemon = true, name = "weather") {
            val again = try { Weather.fetch(this); false } catch (_: Exception) { true }
            jobFinished(p, again)
        }
        return true
    }

    override fun onStopJob(p: JobParameters) = true
}
