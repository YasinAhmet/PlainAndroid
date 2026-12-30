package app.plain.maps

import android.content.Context
import app.plain.lang.PlainLang
import app.plain.lang.tr
import org.json.JSONArray
import java.io.IOException
import java.net.URLEncoder

/** OpenStreetMap's own place search (Nominatim), for what the downloaded cities don't know. Asked only when its button is pressed, only over Wi-Fi, and for the whole city: never for where the user is or looks. */
object OnlineSearch {
    class Found(val name: String, val more: String, val lat: Double, val lon: Double)

    private var asked = 0L

    fun url(q: String, b: BBox, lang: String) = "https://nominatim.openstreetmap.org/search?format=jsonv2&limit=20&bounded=1&accept-language=$lang&viewbox=" +
        String.format(java.util.Locale.US, "%.2f,%.2f,%.2f,%.2f", b.w, b.s, b.e, b.n) + "&q=" + URLEncoder.encode(q, "UTF-8")

    fun parse(s: String): List<Found> {
        val a = JSONArray(s)
        return List(a.length()) { a.getJSONObject(it) }.mapNotNull { o ->
            val all = o.optString("display_name"); val first = all.substringBefore(", ")
            val lat = o.optString("lat").toDoubleOrNull(); val lon = o.optString("lon").toDoubleOrNull()
            if (lat == null || lon == null || all.isEmpty()) null else Found(if (o.isNull("name")) first else o.optString("name").ifEmpty { first }, all.substringAfter(", ", ""), lat, lon)
        }
    }

    /** Not on the main thread; at most one question a second, as the service asks. The message of a failure is for the user. */
    @Synchronized fun ask(ctx: Context, q: String, b: BBox): List<Found> {
        val net = Net.wifi(ctx) ?: throw IOException(tr("Connect to Wi-Fi first. Searching online never uses mobile data.", "Önce Wi-Fi'a bağlanın. Çevrimiçi arama mobil veri kullanmaz."))
        Thread.sleep((asked + 1100 - System.currentTimeMillis()).coerceIn(0, 1100))
        asked = System.currentTimeMillis()
        try { return parse(Net.text(net, url(q, b, if (PlainLang.turkish) "tr" else "en"))) }
        catch (_: Exception) { throw IOException(tr("OpenStreetMap's search did not answer. Try again later.", "OpenStreetMap araması yanıt vermedi. Daha sonra yeniden deneyin.")) }
    }

    /** (lat, lon) when the text is a pair like "41.0123, 28.976". */
    fun coordinates(s: String): Pair<Double, Double>? {
        val m = Regex("""\s*(-?\d{1,2}(?:\.\d+)?)°?\s*[,; ]\s*(-?\d{1,3}(?:\.\d+)?)°?\s*""").matchEntire(s) ?: return null
        val la = m.groupValues[1].toDouble(); val lo = m.groupValues[2].toDouble()
        return if ('.' in s && la in -85.0..85.0 && lo in -180.0..180.0) la to lo else null
    }
}
