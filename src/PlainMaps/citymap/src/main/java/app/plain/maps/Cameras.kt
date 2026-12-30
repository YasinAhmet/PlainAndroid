package app.plain.maps

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * İBB's public cameras: the traffic cameras of its traffic map (uym.ibb.gov.tr) and the live views of "İstanbul'u Seyret". The same
 * sources as the desktop app (plugins/cameras.py). Only used while the camera layer is on; unlike a sync this may use mobile data.
 */
object Cameras {
    private const val LIST = "https://tkmservices.ibb.gov.tr/web/api/IntensityMap/v1/Camera"
    private const val SCENIC = "https://kamerayayin.ibb.istanbul/turistikcam/%s.stream/playlist.m3u8"
    private val VIEWS = listOf("Anadolu Hisarı|41.0822|29.0670|anadoluhisari", "Beyazıt Kulesi 1|41.0128|28.96492|beyazitkulesi1", "Beyazıt Kulesi 2|41.0128|28.96492|beyazitkulesi2",
        "Beyazıt Meydanı|41.01029|28.96598|beyazitmeydan", "Büyük Çamlıca|41.02718|29.06807|buyukcamlica", "Dragos|40.9081|29.14418|dragos", "Eminönü|41.01905|28.97017|eminonu",
        "Emirgan|41.10584|29.05515|emirgan", "Eyüp Sultan|41.04704|28.93478|eyupsultan", "Hidiv Kasrı|41.10548|29.07291|hidivkasri", "Kız Kulesi|41.0211|29.0041|kizkulesi",
        "Pierre Loti|41.05377|28.93709|pierreloti", "Salacak|41.01736|29.00785|salacak", "Saraçhane|41.01225|28.95538|sarachane", "Sultanahmet|41.00681|28.97899|sultanahmet2",
        "Taksim Meydanı|41.03797|28.98642|taksim", "Ulus Parkı|41.05514|29.03288|ulusparki")

    class Cam(val name: String, val streams: List<String>, val images: List<String>)

    /** A place with one or more cameras. */
    class Spot(val lat: Double, val lon: Double, val scenic: Boolean, val cams: List<Cam>) { val x = Geo.mx(lon); val y = Geo.my(lat) }

    /** "02010 FİRUZKÖY BULVARI " → "Firuzköy Bulvarı". */
    fun clean(s: String): String {
        val t = s.trim().replace(Regex("\\s+"), " ").replace(Regex("^\\d{5}\\s+"), "")
        if (t.any { it.isLowerCase() }) return t
        val tr = java.util.Locale.forLanguageTag("tr")
        return t.split(" ").joinToString(" ") { w -> w.lowercase(tr).replaceFirstChar { it.titlecase(tr) } }.replace(Regex("\\bTem\\b"), "TEM")
    }

    /** The list names hls.ibb.gov.tr, which often refuses everyone; İBB's own app plays the same streams from these servers, unencrypted. */
    fun streams(url: String): List<String> {
        val u = url.trim().trimEnd(';')
        val m = Regex("https://hls\\.ibb\\.gov\\.tr/tkm(\\d+)/hls/(\\d+)\\.stream/playlist\\.m3u8").matchEntire(u)
        return listOfNotNull(m?.let { "http://ibb-media${it.groupValues[1]}.ibb.gov.tr:1935/live/${it.groupValues[2]}.stream/playlist.m3u8" }, u.takeIf { it.startsWith("https://") })
    }

    fun parse(json: String): List<Spot> {
        val out = ArrayList<Pair<DoubleArray, Cam>>()
        val seen = HashSet<String>()
        fun add(o: JSONObject) {
            val lat = o.optDouble("YCoord"); val lon = o.optDouble("XCoord")
            if (lat.isNaN() || lon.isNaN() || lat !in 40.7..41.7 || lon !in 27.9..30.0) return
            val s = streams(o.optString("VideoURL_SSL").takeIf { it.startsWith("http") } ?: o.optString("VideoURL"))
            val im = o.optJSONArray("Images")?.let { a -> List(a.length()) { a.optString(it) } }.orEmpty().filter { it.startsWith("https://") }
            if ((s.isNotEmpty() || im.isNotEmpty()) && seen.add(o.optString("ID"))) out.add(doubleArrayOf(lat, lon) to Cam(clean(o.optString("Name")), s, im))
        }
        val a = JSONArray(json)
        for (i in 0 until a.length()) a.optJSONObject(i)?.let { o -> add(o); o.optJSONArray("Group")?.let { g -> for (k in 0 until g.length()) g.optJSONObject(k)?.let(::add) } }
        return out.groupBy { Math.round(it.first[0] * 1e4) to Math.round(it.first[1] * 1e4) }.values.map { l -> Spot(l[0].first[0], l[0].first[1], false, l.map { it.second }) }
    }

    val scenic: List<Spot> by lazy {
        VIEWS.map { it.split('|') }.groupBy { it[1] to it[2] }.values.map { l -> Spot(l[0][1].toDouble(), l[0][2].toDouble(), true, l.map { Cam(it[0], listOf(SCENIC.format(it[3])), emptyList()) }) }
    }

    fun request(url: String, timeout: Int = 12_000): ByteArray {
        val c = URL(url).openConnection() as HttpURLConnection
        c.connectTimeout = timeout; c.readTimeout = timeout
        c.setRequestProperty("User-Agent", "Mozilla/5.0")
        try {
            if (c.responseCode !in 200..299) throw java.io.IOException("HTTP ${c.responseCode}")
            return c.inputStream.use { it.readBytes() }
        } finally { c.disconnect() }
    }

    /** The traffic cameras; İBB's list is asked for at most once a day. */
    fun traffic(ctx: Context): List<Spot> {
        val f = File(ctx.cacheDir, "cameras.json")
        fun saved() = try { parse(f.readText()) } catch (_: Exception) { emptyList() }
        if (f.exists() && System.currentTimeMillis() - f.lastModified() < 86_400_000) saved().let { if (it.isNotEmpty()) return it }
        return try {
            val s = request(LIST, 20_000).toString(Charsets.UTF_8)
            parse(s).also { if (it.isNotEmpty()) f.writeText(s) }
        } catch (_: Exception) { saved() }
    }

    /** How often all streams of a camera are tried: İBB's servers often answer only the second time. */
    const val TRIES = 3

    /** What to try after stream [n] of [count] failed in this [round] (from 1): stream and round, or null when all tries are used up. */
    fun following(n: Int, round: Int, count: Int): Pair<Int, Int>? = when {
        n + 1 < count -> n + 1 to round
        count > 0 && round < TRIES -> 0 to round + 1
        else -> null
    }

    /** The camera's last pictures, oldest first; none when the service answers with its "no picture" sign, the same for all of them. */
    fun stills(c: Cam): List<ByteArray> {
        val l = c.images.reversed().mapNotNull { try { request(it, 10_000) } catch (_: Exception) { null } }
        return if (l.map { it.contentHashCode() }.distinct().size > 1) l else emptyList()
    }

    /** Whether İBB's traffic cameras send anything: a few are asked, as single ones are often broken. */
    fun sending(spots: List<Spot>): Boolean = spots.flatMap { it.cams }.shuffled().take(5).any { c ->
        c.streams.any { try { request(it, 7000).toString(Charsets.UTF_8).trimStart().startsWith("#EXTM3U") } catch (_: Exception) { false } } || stills(c).isNotEmpty()
    }
}
