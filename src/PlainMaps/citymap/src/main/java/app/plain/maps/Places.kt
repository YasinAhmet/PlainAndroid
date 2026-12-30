package app.plain.maps

import android.content.Context
import app.plain.lang.tr
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/** The user's own places: a point on the map or an existing place, with a name, a note, an icon and a colour. One list for all cities. */
class Places(private val file: File) {
    class Place(
        val id: String, val name: String, val note: String, val icon: String, val color: Int, val lat: Double, val lon: Double,
        /** What it was saved from: "poi:<id>", "stop:<city>:<id>" or "". */
        val ref: String, val at: Long,
    ) {
        val x = Geo.mx(lon); val y = Geo.my(lat)
        val glyph get() = ICONS[icon] ?: ICONS.getValue("star")
    }

    companion object {
        /** Icon keys, the same in the desktop app's file. */
        val ICONS = linkedMapOf("star" to "⭐", "heart" to "❤️", "home" to "🏠", "work" to "💼", "food" to "🍽️", "coffee" to "☕", "fish" to "🎣",
            "tent" to "⛺", "camera" to "📷", "shop" to "🛒", "flag" to "🚩", "warn" to "⚠️")
        val COLORS = intArrayOf(0xFFFFC107.toInt(), 0xFFFF5252.toInt(), 0xFFFF80AB.toInt(), 0xFFB388FF.toInt(), 0xFF40C4FF.toInt(), 0xFF26C6DA.toInt(), 0xFF69F0AE.toInt(), 0xFFFFAB40.toInt())

        fun iconName(k: String) = when (k) {
            "heart" -> tr("Favourite", "Favori"); "home" -> tr("Home", "Ev"); "work" -> tr("Work", "İş"); "food" -> tr("Food", "Yemek"); "coffee" -> tr("Coffee", "Kahve")
            "fish" -> tr("Fishing", "Balık"); "tent" -> tr("Camp", "Kamp"); "camera" -> tr("View", "Manzara"); "shop" -> tr("Shop", "Alışveriş")
            "flag" -> tr("Visited", "Gidildi"); "warn" -> tr("Careful", "Dikkat"); else -> tr("Star", "Yıldız")
        }

        @Volatile private var it: Places? = null
        fun get(ctx: Context) = it ?: synchronized(this) { it ?: Places(File(ctx.filesDir, "places.json")).also { p -> it = p } }

        fun parse(json: String): List<Place> {
            val a = JSONObject(json).getJSONArray("places")
            return (0 until a.length()).mapNotNull { i ->
                try {
                    val o = a.getJSONObject(i)
                    val lat = o.getDouble("lat"); val lon = o.getDouble("lon")
                    if (lat !in -85.0..85.0 || lon !in -180.0..180.0) return@mapNotNull null
                    val c = o.optString("color").removePrefix("#").toLongOrNull(16)?.toInt()
                    Place(o.optString("id").ifEmpty { newId() }, o.optString("name").ifBlank { tr("Place", "Yer") }, o.optString("note"), o.optString("icon").takeIf { it in ICONS } ?: "star",
                        (c ?: COLORS[0]) or 0xFF000000.toInt(), lat, lon, o.optString("ref"), o.optLong("at"))
                } catch (_: org.json.JSONException) { null }
            }
        }

        fun write(l: List<Place>): String {
            val a = JSONArray()
            for (p in l) a.put(JSONObject().put("id", p.id).put("name", p.name).put("note", p.note).put("icon", p.icon)
                .put("color", String.format(java.util.Locale.US, "#%06X", p.color and 0xFFFFFF)).put("lat", p.lat).put("lon", p.lon).put("ref", p.ref).put("at", p.at))
            return JSONObject().put("plainmaps_places", 1).put("places", a).toString()
        }

        fun newId(): String = java.util.UUID.randomUUID().toString().substring(0, 12)
    }

    @Volatile var all: List<Place> = load()
        private set

    /** A file that can't be read is kept aside: the next save must not wipe it. */
    private fun load(): List<Place> = try {
        if (file.exists()) parse(file.readText()) else emptyList()
    } catch (_: Exception) {
        file.renameTo(File(file.path + ".bad-" + System.currentTimeMillis())); emptyList()
    }

    private fun save(l: List<Place>) {
        all = l
        val tmp = File(file.path + ".tmp")
        tmp.writeText(write(l))
        if (!tmp.renameTo(file)) throw java.io.IOException("places.json")
    }

    fun get(id: String) = all.firstOrNull { it.id == id }
    fun byRef(ref: String) = if (ref.isEmpty()) null else all.firstOrNull { it.ref == ref }

    @Synchronized fun put(p: Place) = save(listOf(p) + all.filterNot { it.id == p.id })
    @Synchronized fun remove(id: String) = save(all.filterNot { it.id == id })

    /** Adds what is new in an exported file; returns how many. */
    @Synchronized fun import(json: String): Int {
        val have = all.mapTo(HashSet()) { it.id }
        val new = parse(json).filter { it.id !in have }
        if (new.isNotEmpty()) save(all + new)
        return new.size
    }
}
