package app.plain.maps

import android.content.Context
import app.plain.lang.tr
import org.json.JSONArray
import org.json.JSONObject

/** The bundled fishing guide (shared/maps/fishing.json): which fish live where, how to catch them and what the rules say. */
class Fishing(json: String) {
    /** A page on a "bait", "lure", "rig" or "skill". [pic]: it has a drawing (fish/b_<id>.webp). [fish]: caught with it; [see]: articles it speaks of. */
    class Article(val id: String, val kind: String, val name: String, val other: String, val about: String, val steps: List<String>, val keep: String, val pic: Boolean, val fish: List<String>, val see: List<String>)

    class Fish(
        val id: String, val name: String, val latin: String, val sea: Boolean, val size: String, val most: String,
        /** "15.4-15.6", "cyp" (the carp family's, by province), "X" (may not be caught) or "". */
        val closed: String,
        /** Best months, "9-12" or "10-4". */
        val best: String, val deep: String, val bait: String, val gear: String, val how: String,
        /** How good each month is, "0" (hardly found) … "9" (its best time), and where that differs: a sea's or lake's id. */
        val months: String, val monthsAt: Map<String, String>,
        /** Lives near the bottom; the others swim above any depth. */
        val bottom: Boolean,
        /** When it feeds: 'd'awn and dusk, 'n'ight, 'g' daytime, 'a'ny time; and '~' if it likes a moving sea, '-' a calm one. */
        val time: Char, val waves: Char,
        /** How many times the worst year's catch the best one's was, where that is much; else 0. */
        val swing: Int,
        /** The name in the app's other language; how it lives, why it takes its baits, and tips. */
        val other: String, val life: String, val why: String, val tips: List<String>,
        /** How its baits are best put on the hook. Like all these texts it has [[id|words]] links, see [LINK]. */
        val hook: String,
    ) {
        /** Whether there is anything to say about catching it. */
        val sought get() = bait != "—"
    }

    class Water(
        val id: String, val kind: String, val name: String, val lat: Double, val lon: Double, val fish: List<Fish>, val about: String, val rules: String,
        val deep: String, val box: DoubleArray?, val ring: DoubleArray?,
    ) {
        val sea get() = kind == "sea"; val lake get() = kind == "lake"; val spot get() = kind == "spot"

        fun holds(la: Double, lo: Double): Boolean {
            val r = ring ?: return box != null && lo >= box[0] && la >= box[1] && lo <= box[2] && la <= box[3]
            var inside = false
            var j = r.size - 2
            for (i in r.indices step 2) {
                if ((r[i + 1] > la) != (r[j + 1] > la) && lo < (r[j] - r[i]) * (la - r[i + 1]) / (r[j + 1] - r[i + 1]) + r[i]) inside = !inside
                j = i
            }
            return inside
        }

        val area get() = box?.let { (it[2] - it[0]) * (it[3] - it[1]) } ?: 0.0
    }

    val fish: Map<String, Fish>
    /** The guide's articles by id; an id is never a fish's too. */
    val wiki: Map<String, Article>
    val waters: List<Water>

    init {
        val o = JSONObject(json)
        fun two(a: JSONArray) = tr(a.getString(0), a.getString(1))
        fun name(j: JSONObject) = tr(j.getString("en"), j.getString("tr"))
        val m = LinkedHashMap<String, Fish>()
        val f = o.getJSONObject("fish")
        for (k in f.keys()) f.getJSONObject(k).let {
            m[k] = Fish(k, name(it), it.getString("la"), it.getBoolean("sea"), it.getString("size"), it.getString("most"), it.getString("closed"),
                it.getString("best"), it.getString("deep"), two(it.getJSONArray("bait")), two(it.getJSONArray("gear")), two(it.getJSONArray("how")),
                it.getString("months"), it.getJSONObject("months_at").let { a -> a.keys().asSequence().associateWith { n -> a.getString(n) } }, it.getBoolean("bottom"),
                it.getString("when")[0], it.getString("when").getOrElse(1) { ' ' }, it.optInt("swing"),
                tr(it.getString("tr"), it.getString("en")), two(it.getJSONArray("life")), two(it.getJSONArray("why")), two(it.getJSONArray("tips")).split(" • "),
                it.optJSONArray("hook")?.let(::two) ?: "")
        }
        fish = m
        val p = o.getJSONObject("wiki")
        fun ids(a: JSONArray) = List(a.length()) { a.getString(it) }
        wiki = p.keys().asSequence().associateWith { k ->
            p.getJSONObject(k).let {
                Article(k, it.getString("kind"), name(it), tr(it.getString("tr"), it.getString("en")), two(it.getJSONArray("about")), two(it.getJSONArray("steps")).split(" • "), two(it.getJSONArray("keep")),
                    it.optBoolean("pic"), ids(it.getJSONArray("fish")), ids(it.getJSONArray("see")))
            }
        }
        val w = o.getJSONArray("waters")
        fun nums(a: JSONArray?) = a?.let { DoubleArray(it.length()) { i -> it.getDouble(i) } }
        waters = List(w.length()) { i ->
            w.getJSONObject(i).let {
                Water(it.getString("id"), it.getString("kind"), name(it), it.getDouble("lat"), it.getDouble("lon"),
                    it.getJSONArray("fish").let { a -> List(a.length()) { n -> m.getValue(a.getString(n)) } }, two(it.getJSONArray("about")), two(it.getJSONArray("rules")),
                    it.optString("deep"), nums(it.optJSONArray("box")), nums(it.optJSONArray("ring")))
            }
        }
    }

    fun water(id: String) = waters.firstOrNull { it.id == id }

    /** The lake with this point in it. */
    fun lakeAt(lat: Double, lon: Double) = waters.firstOrNull { it.lake && it.holds(lat, lon) }

    /** The smallest sea region around a point that is known to be sea. */
    fun seaAt(lat: Double, lon: Double) = waters.filter { it.sea && it.holds(lat, lon) }.minByOrNull { it.area }

    /** The ids of the waters around a point: the lake, or the seas from the smallest. */
    fun around(lat: Double, lon: Double): List<String> =
        lakeAt(lat, lon)?.let { listOf(it.id) } ?: waters.filter { it.sea && it.holds(lat, lon) }.sortedBy { it.area }.map { it.id }

    fun near(lat: Double, lon: Double) = waters.filter { !it.sea }.sortedBy { Geo.dist(lat, lon, it.lat, it.lon) }

    fun watersOf(f: Fish) = waters.filter { f in it.fish }

    companion object {
        /** A link in a text: [[id of a fish or an article|words]]. */
        val LINK = Regex("""\[\[(\w+)\|(.*?)]]""")
        /** A typed word with its last letter as Turkish softens it before an ending: "kurt" finds "kurdu". */
        fun soft(w: String) = if (w.length < 3) w else w.dropLast(1) + when (w.last()) { 'k' -> 'g'; 't' -> 'd'; 'p' -> 'b'; else -> w.last() }
        fun plain(s: String) = LINK.replace(s) { it.groupValues[2] }
        fun links(s: String) = LINK.findAll(s).map { it.groupValues[1] }.toList()

        @Volatile private var it: Fishing? = null
        private var lang = ""

        fun get(ctx: Context): Fishing? = synchronized(this) {
            val l = tr("en", "tr")
            if (it == null || lang != l) try {
                it = Fishing(ctx.assets.open("fishing.json").use { s -> s.readBytes().toString(Charsets.UTF_8) }); lang = l
            } catch (_: Exception) { it = null }
            it
        }

        /** Is [month] (1–12) within "9-12" or, over the new year, "10-4"? */
        fun inMonths(range: String, month: Int): Boolean {
            val p = range.split('-').mapNotNull { it.toIntOrNull() }
            if (p.size != 2) return false
            return if (p[0] <= p[1]) month in p[0]..p[1] else month >= p[0] || month <= p[1]
        }

        /** How likely the fish is to be found on a day, 0 … 100 of its own best time, in the first of these waters with numbers of its own. */
        fun chance(f: Fish, day: Int, month: Int, around: List<String>): Int {
            val m = around.firstNotNullOfOrNull { f.monthsAt[it] } ?: f.months
            // the numbers are for the middle of each month
            val x = month - 1 + (day - 15.5) / 30.5 + 12
            val i = kotlin.math.floor(x).toInt(); val t = x - i
            val v = (m[i % 12] - '0') * (1 - t) + (m[(i + 1) % 12] - '0') * t
            return (v * 100 / 9).toInt().coerceIn(0, 100)
        }

        /** 1 where the water is as deep as the fish likes it, towards 0 where it is much too shallow or (near the bottom) too deep. */
        fun depthFit(f: Fish, depth: Float): Float {
            val (lo, hi) = f.deep.split('-').mapNotNull { it.toFloatOrNull() }.takeIf { it.size == 2 } ?: return 1f
            return if (depth <= 0f) 1f else if (depth < lo) maxOf(.15f, depth / lo) else if (f.bottom && depth > hi) (hi / depth).let { it * it } else 1f
        }

        /** Green, yellow, orange, grey. */
        fun color(chance: Int) = when { chance >= 70 -> 0xFF69F0AE.toInt(); chance >= 45 -> 0xFFDCE775.toInt(); chance >= 20 -> 0xFFFFB74D.toInt(); else -> 0xFF78828A.toInt() }

        fun word(chance: Int) = when { chance >= 70 -> tr("very good", "çok iyi"); chance >= 45 -> tr("good", "iyi"); chance >= 20 -> tr("poor", "zayıf"); else -> tr("hardly any", "yok gibi") }

        /** The closed season's dates at a place: the carp family's differ by province (table 6 of the communiqué as changed in 2026), roughly. */
        fun season(f: Fish, lat: Double, lon: Double): String = if (f.closed != "cyp") f.closed else when {
            lon > 40.9 && lat > 37.9 -> "15.5-15.8"  // Van, Kars, Ardahan …
            lon > 37.2 && lat > 37.25 || lon > 34.9 && lat > 38.6 -> "15.4-15.7"  // Elazığ, Sivas, Samsun …
            lat < 37.25 || lat < 39.3 && lon < 29.3 || lat < 38.0 && lon in 34.7..36.5 || lat in 37.75..38.4 && lon < 29.97 -> "1.3-31.5"  // the south and west
            else -> "15.3-15.6"
        }

        /** Is [day].[month] within "15.4-15.6" or "15.12-31.3" (both ends count)? */
        fun closedOn(season: String, day: Int, month: Int): Boolean {
            if (season == "X") return true
            val p = season.split('-').map { it.split('.').mapNotNull { n -> n.toIntOrNull() } }
            if (p.size != 2 || p.any { it.size != 2 }) return false
            val a = p[0][1] * 100 + p[0][0]; val b = p[1][1] * 100 + p[1][0]; val x = month * 100 + day
            return if (a <= b) x in a..b else x >= a || x <= b
        }

        private val MONTHS_EN = listOf("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
        private val MONTHS_TR = listOf("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")

        fun month(m: Int) = tr(MONTHS_EN[m - 1], MONTHS_TR[m - 1])

        /** "15 Nisan – 15 Haziran" from "15.4-15.6". */
        fun dates(season: String) = season.split('-').joinToString(" – ") { it.split('.').let { p -> "${p[0]} ${month(p[1].toInt())}" } }

        /** "Eylül – Aralık" from "9-12"; empty for the fish nobody may catch. */
        fun months(range: String) = if (range.isEmpty()) "" else if (range == "1-12") tr("All year", "Yıl boyu") else range.split('-').joinToString(" – ") { month(it.toInt()) }
    }
}
