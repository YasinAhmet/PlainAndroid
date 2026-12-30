package app.plain.maps

import android.database.sqlite.SQLiteDatabase
import android.util.LruCache
import app.plain.lang.tr
import java.io.File

/** Transport modes (line.mode / stop.mode). */
object Mode {
    const val BUS = 0
    const val METRO = 1
    const val TRAM = 2
    const val CABLE = 3
    const val FERRY = 4
    const val TRAIN = 5
    const val DOLMUS = 7

    fun name(m: Int) = when (m) {
        BUS -> tr("Bus", "Otobüs"); METRO -> "Metro"; TRAM -> tr("Tram", "Tramvay"); CABLE -> tr("Funicular / cable car", "Füniküler / teleferik")
        FERRY -> tr("Ferry", "Vapur"); TRAIN -> tr("Train", "Tren"); DOLMUS -> "Dolmuş"
        else -> tr("Line", "Hat")
    }

    fun defaultColor(m: Int) = when (m) {
        BUS -> 0xFF26C6DA.toInt(); METRO -> 0xFFE53935.toInt(); TRAM -> 0xFFFB8C00.toInt(); CABLE -> 0xFF8D6E63.toInt()
        FERRY -> 0xFF29B6F6.toInt(); TRAIN -> 0xFF5C6BC0.toInt(); DOLMUS -> 0xFF5B8DEF.toInt(); else -> 0xFF9E9E9E.toInt()
    }
}

/**
 * The offline database (files/data.db), written only by a sync and read by the app.
 * Bus data comes from İETT, rail/ferry lines, places and the map from OpenStreetMap.
 * Id ranges keep the two transit sources apart: rail/ferry stops ≥ 10 000 000,
 * lines ≥ 100 000, variants and their shapes ≥ 1 000 000. Dolmuş lines are in a second, bundled file with the same tables
 * ([dolmus], see shared/maps/tools/build_dolmus.py): stops ≥ 20 000 000, lines ≥ 200 000, variants and shapes ≥ 2 000 000.
 */
class Store(val file: File, private val metrobus: Boolean = false, private val times: () -> String? = { null }, private val dolmus: () -> File? = { null }) {
    companion object {
        /** Most hits of one kind a search returns (a chain like A101 has a few thousand branches; the list fills in as it scrolls). */
        const val MAX_HITS = 10000

        const val RAIL_STOP0 = 10_000_000
        const val RAIL_LINE0 = 100_000
        const val RAIL_VAR0 = 1_000_000
        const val DOLMUS_STOP0 = 20_000_000
        const val DOLMUS_LINE0 = 200_000
        const val DOLMUS_VAR0 = 2_000_000
        val SCHEMA = listOf(
            "CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT)",
            "CREATE TABLE stop(id INTEGER PRIMARY KEY, code TEXT, name TEXT, norm TEXT, lat REAL, lon REAL, mode INTEGER)",
            "CREATE TABLE line(id INTEGER PRIMARY KEY, ref TEXT, name TEXT, norm TEXT, mode INTEGER, color INTEGER)",
            "CREATE TABLE variant(id INTEGER PRIMARY KEY, line INTEGER, dir INTEGER, headsign TEXT, code TEXT, shape INTEGER, stops BLOB, dists BLOB, ntrips INTEGER)",
            "CREATE TABLE trip(variant INTEGER, days INTEGER, start INTEGER, dur INTEGER)",
            "CREATE TABLE stop_variant(stop INTEGER, variant INTEGER, idx INTEGER)",
            "CREATE TABLE shape(id INTEGER PRIMARY KEY, data BLOB)",
            "CREATE TABLE poi(id INTEGER PRIMARY KEY, lat REAL, lon REAL, cat INTEGER, rank INTEGER, name TEXT, norm TEXT, label TEXT, info TEXT)",
            "CREATE TABLE street(name TEXT, norm TEXT, lat REAL, lon REAL)",
            "CREATE TABLE cell(lvl INTEGER, x INTEGER, y INTEGER, data BLOB, PRIMARY KEY(lvl, x, y)) WITHOUT ROWID",
        )
        val INDEXES = listOf(
            "CREATE INDEX IF NOT EXISTS stop_lat ON stop(lat)",
            "CREATE INDEX IF NOT EXISTS variant_line ON variant(line)",
            "CREATE INDEX IF NOT EXISTS trip_variant ON trip(variant)",
            "CREATE INDEX IF NOT EXISTS sv_stop ON stop_variant(stop)",
            "CREATE INDEX IF NOT EXISTS poi_lat ON poi(lat)",
        )
    }

    @Volatile private var db: SQLiteDatabase? = null
    @Volatile private var db2: SQLiteDatabase? = null
    val hasDolmus get() = db2 != null
    private val variants = LruCache<Int, Variant>(400)
    private val tripsCache = LruCache<Int, IntArray>(200)
    private val shapes = LruCache<Int, List<DoubleArray>>(120)
    var area: BBox? = null
        private set
    var hasLand = false
        private set
    /** Where the sea is known (the coastline was complete there). */
    var landArea: BBox? = null
        private set

    val ready get() = db != null

    @Synchronized
    fun open(): Boolean {
        close()
        if (!file.exists()) return false
        return try {
            val d = SQLiteDatabase.openDatabase(file.path, null, SQLiteDatabase.OPEN_READONLY or SQLiteDatabase.NO_LOCALIZED_COLLATORS)
            db = d
            // every finished sync writes its version last: a file without it (empty, not a map) is no data, so the
            // tab offers a sync instead of an empty map that only Settings can fix
            if (meta("version") == null) { close(); return false }
            area = BBox.decode(meta("area"))
            hasLand = meta("land") == "1"
            landArea = BBox.decode(meta("land_area")) ?: area
            // no dolmuş file (or a broken one): the city works without
            db2 = try { dolmus()?.let { SQLiteDatabase.openDatabase(it.path, null, SQLiteDatabase.OPEN_READONLY or SQLiteDatabase.NO_LOCALIZED_COLLATORS) } } catch (_: Exception) { null }
            true
        } catch (_: Exception) {
            db = null
            false
        }
    }

    @Synchronized
    fun close() {
        db?.close()
        db = null
        db2?.close()
        db2 = null
        net = null
        noticeRefs = null
        variants.evictAll(); tripsCache.evictAll(); shapes.evictAll()
    }

    fun meta(k: String): String? = q("SELECT v FROM meta WHERE k=?", k) { it.getString(0) }.firstOrNull()

    private fun <T> q(sql: String, vararg args: Any?, map: (android.database.Cursor) -> T): List<T> = q(db, sql, args, map)

    /** From both files. */
    private fun <T> both(sql: String, vararg args: Any?, map: (android.database.Cursor) -> T): List<T> =
        q(db, sql, args, map).let { a -> if (db2 == null) a else a + q(db2, sql, args, map) }

    /** From the file that has [id]. */
    private fun <T> by(id: Int, dolmus0: Int, sql: String, vararg args: Any?, map: (android.database.Cursor) -> T): List<T> =
        q(if (id >= dolmus0) db2 else db, sql, args, map)

    private fun <T> q(from: SQLiteDatabase?, sql: String, args: Array<out Any?>, map: (android.database.Cursor) -> T): List<T> {
        val d = from ?: return emptyList()
        val out = ArrayList<T>()
        try {
            d.rawQuery(sql, args.map { it?.toString() }.toTypedArray()).use { c -> while (c.moveToNext()) out.add(map(c)) }
        } catch (_: Exception) {
        }
        return out
    }

    fun cells(lvl: Int, x: Int, y: Int): List<ByteArray> =
        both("SELECT data FROM cell WHERE lvl=? AND x=? AND y=?", lvl, x, y) { it.getBlob(0) }

    /** The names on the map: towns, quarters, villages and the stations. */
    fun labels(): List<Label> =
        q("SELECT lon,lat,name,rank FROM poi WHERE cat=${Poi.PLACE} AND name<>'' ORDER BY rank,id") { Label(Geo.mx(it.getDouble(0)), Geo.my(it.getDouble(1)), it.getString(2), it.getInt(3)) } +
            q("SELECT lon,lat,name,mode FROM stop WHERE id>=$RAIL_STOP0 AND name<>''") { Label(Geo.mx(it.getDouble(0)), Geo.my(it.getDouble(1)), it.getString(2), Label.STATION, it.getInt(3) == Mode.FERRY) }

    /** Frees what only the route finder needs. */
    fun trim() { net = null }

    // ------------------------------------------------------------ stops & lines
    class StopR(val id: Int, val code: String, val name: String, val lat: Double, val lon: Double, val mode: Int)

    private fun stopOf(c: android.database.Cursor) =
        StopR(c.getInt(0), c.getString(1) ?: "", c.getString(2) ?: "", c.getDouble(3), c.getDouble(4), c.getInt(5))

    fun stop(id: Int) = by(id, DOLMUS_STOP0, "SELECT id,code,name,lat,lon,mode FROM stop WHERE id=?", id) { stopOf(it) }.firstOrNull()

    fun stops(ids: IntArray): Map<Int, StopR> {
        val out = HashMap<Int, StopR>()
        for (chunk in ids.distinct().chunked(400)) {
            both("SELECT id,code,name,lat,lon,mode FROM stop WHERE id IN (${chunk.joinToString(",")})") { stopOf(it) }.forEach { out[it.id] = it }
        }
        return out
    }

    /** Stops within [r] metres, nearest first. */
    fun piers(): Set<Long> = try { q("SELECT id FROM stop WHERE mode=${Mode.FERRY}") { it.getLong(0) }.toSet() } catch (_: Exception) { emptySet() }

    fun stopsNear(lat: Double, lon: Double, r: Double, limit: Int = 80): List<Pair<StopR, Double>> {
        val dLat = r / 111_320.0
        val dLon = r / (111_320.0 * kotlin.math.cos(Math.toRadians(lat)))
        return both(
            "SELECT id,code,name,lat,lon,mode FROM stop WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
            lat - dLat, lat + dLat, lon - dLon, lon + dLon,
        ) { stopOf(it) }
            .map { it to Geo.dist(lat, lon, it.lat, it.lon) }
            .filter { it.second <= r }.sortedBy { it.second }.take(limit)
    }

    class Variant(
        val id: Int, val line: Int, val ref: String, val lineName: String, val mode: Int, val color: Int,
        val dir: Int, val headsign: String, val shape: Int, val stops: IntArray, val dists: IntArray, val ntrips: Int,
    )

    private val VSQL = "SELECT v.id,v.line,l.ref,l.name,l.mode,l.color,v.dir,v.headsign,v.shape,v.stops,v.dists,v.ntrips FROM variant v JOIN line l ON l.id=v.line"

    private fun variantOf(c: android.database.Cursor) = Variant(
        c.getInt(0), c.getInt(1), c.getString(2) ?: "", c.getString(3) ?: "", c.getInt(4), c.getInt(5),
        c.getInt(6), c.getString(7) ?: "", c.getInt(8), Codec.ints(c.getBlob(9)), Codec.ints(c.getBlob(10)), c.getInt(11),
    )

    fun variant(id: Int): Variant? {
        variants.get(id)?.let { return it }
        return by(id, DOLMUS_VAR0, "$VSQL WHERE v.id=?", id) { variantOf(it) }.firstOrNull()?.also { variants.put(id, it) }
    }

    fun variantsOfLine(line: Int): List<Variant> =
        by(line, DOLMUS_LINE0, "$VSQL WHERE v.line=? ORDER BY v.ntrips DESC", line) { variantOf(it) }.onEach { variants.put(it.id, it) }

    /** (stop, variant, index of the stop in the variant) for these stops. */
    fun serving(stopIds: Collection<Int>): List<IntArray> {
        if (stopIds.isEmpty()) return emptyList()
        val out = ArrayList<IntArray>()
        for (chunk in stopIds.chunked(400)) {
            out += both("SELECT stop,variant,idx FROM stop_variant WHERE stop IN (${chunk.joinToString(",")})") {
                intArrayOf(it.getInt(0), it.getInt(1), it.getInt(2))
            }
        }
        return out
    }

    /** Trips of a variant as triples: days mask, start second, duration seconds (sorted by start). */
    fun trips(variant: Int): IntArray {
        if (variant >= DOLMUS_VAR0) return IntArray(0) // nobody publishes their times
        tripsCache.get(variant)?.let { return it }
        val l = q("SELECT days,start,dur FROM trip WHERE variant=? ORDER BY start", variant) {
            intArrayOf(it.getInt(0), it.getInt(1), it.getInt(2))
        }
        val a = IntArray(l.size * 3)
        l.forEachIndexed { i, t -> a[3 * i] = t[0]; a[3 * i + 1] = t[1]; a[3 * i + 2] = t[2] }
        tripsCache.put(variant, a)
        return a
    }

    fun shape(id: Int): List<DoubleArray>? {
        if (id == 0) return null
        shapes.get(id)?.let { return it }
        return by(id, DOLMUS_VAR0, "SELECT data FROM shape WHERE id=?", id) { Codec.shape(it.getBlob(0)) }.firstOrNull()?.also { shapes.put(id, it) }
    }

    /** The line drawn for a variant: its shape, or its stops joined when there is none. */
    fun geometry(v: Variant): List<DoubleArray> {
        shape(v.shape)?.let { if (it.isNotEmpty()) return it }
        val st = stops(v.stops)
        val a = DoubleArray(v.stops.size * 2)
        var n = 0
        for (s in v.stops) st[s]?.let { a[n++] = it.lon; a[n++] = it.lat }
        return listOf(a.copyOf(n))
    }

    // ------------------------------------------------------------ places
    class PoiR(val id: Long, val lat: Double, val lon: Double, val cat: Int, val rank: Int, val name: String, val label: String, val info: String)

    private val PSQL = "SELECT id,lat,lon,cat,rank,name,label,info FROM poi"
    private val PSQL_LIGHT = "SELECT id,lat,lon,cat,rank,name,label,'' FROM poi"
    private fun poiOf(c: android.database.Cursor) = PoiR(
        c.getLong(0), c.getDouble(1), c.getDouble(2), c.getInt(3), c.getInt(4), c.getString(5) ?: "", c.getString(6) ?: "", c.getString(7) ?: "",
    )

    fun poi(id: Long) = q("$PSQL WHERE id=?", id) { poiOf(it) }.firstOrNull()

    fun poisNear(lat: Double, lon: Double, r: Double, limit: Int = 40): List<Pair<PoiR, Double>> {
        val dLat = r / 111_320.0
        val dLon = r / (111_320.0 * kotlin.math.cos(Math.toRadians(lat)))
        return q("$PSQL WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? AND cat<>${Poi.PLACE}", lat - dLat, lat + dLat, lon - dLon, lon + dLon) { poiOf(it) }
            .map { it to Geo.dist(lat, lon, it.lat, it.lon) }.filter { it.second <= r }.sortedBy { it.second }.take(limit)
    }

    // ------------------------------------------------------------ search
    class Hit(val kind: Int, val id: Long, val title: String, val sub: String, val lat: Double, val lon: Double, val color: Int, val badge: String?)

    object HitKind { const val LINE = 0; const val STOP = 1; const val PLACE = 2; const val STREET = 3 }

    /** Search kinds for [search]'s mask. */
    object Kinds { const val LINES = 1; const val STOPS = 2; const val PLACES = 4; const val STREETS = 8; const val ALL = 15 }

    /**
     * Lines, stops, places and streets matching [text]. [kinds] picks which; [cats] limits places to
     * these categories (null = all).
     */
    fun search(text: String, near: Pair<Double, Double>?, kinds: Int = Kinds.ALL, cats: Set<Int>? = null): List<Hit> {
        val n = Text.norm(text)
        if (n.isEmpty()) return emptyList()
        val like = "%" + n.replace("%", "").replace("_", "") + "%"
        val pre = n.replace("%", "").replace("_", "") + "%"
        val out = ArrayList<Hit>()
        fun dist(lat: Double, lon: Double) = near?.let { Geo.dist(it.first, it.second, lat, lon) } ?: 0.0
        // lines: exact ref first, then prefix, then name matches
        if (kinds and Kinds.LINES != 0) out += both(
            "SELECT id,ref,name,mode,color FROM line WHERE norm LIKE ? ORDER BY (lower(ref)=?) DESC, (norm LIKE ?) DESC, length(ref), ref LIMIT $MAX_HITS",
            like, n, pre,
        ) { Hit(HitKind.LINE, it.getLong(0), it.getString(2) ?: "", Mode.name(it.getInt(3)), 0.0, 0.0, it.getInt(4), it.getString(1)) }
        // nearest first in SQL, as for places: "camii" matches thousands of stops, and an arbitrary 300 of them used to
        // miss the ones around the user
        val (ord, ordArgs) = nearest(near)
        if (kinds and Kinds.STOPS != 0) out += both("SELECT id,code,name,lat,lon,mode FROM stop WHERE norm LIKE ?$ord LIMIT ${2 * MAX_HITS}", like, *ordArgs) { stopOf(it) }
            .sortedBy { dist(it.lat, it.lon) }.distinctBy { it.name + "|" + (it.lat * 200).toInt() + "|" + (it.lon * 200).toInt() }.take(MAX_HITS)
            .map { Hit(HitKind.STOP, it.id.toLong(), it.name, tr(Mode.name(it.mode) + " stop", if (it.mode == Mode.FERRY) "İskele" else Mode.name(it.mode) + " durağı") + (if (it.code.isNotEmpty() && it.mode == Mode.BUS) " · ${it.code}" else ""), it.lat, it.lon, Mode.defaultColor(it.mode), null) }
        if (kinds and Kinds.PLACES != 0) out += placeHits(placesMatching(listOf(n), false, near, cats, MAX_HITS, light = true), near)
        if (kinds and Kinds.STREETS != 0) out += q("SELECT name,lat,lon FROM street WHERE norm LIKE ?$ord LIMIT ${2 * MAX_HITS}", like, *ordArgs) { Triple(it.getString(0) ?: "", it.getDouble(1), it.getDouble(2)) }
            .sortedBy { dist(it.second, it.third) }.distinctBy { it.first }.take(MAX_HITS)
            .map { Hit(HitKind.STREET, 0, it.first, tr("Street", "Sokak"), it.second, it.third, 0xFF9E9E9E.toInt(), null) }
        return out
    }

    /** " ORDER BY" squared distance to [near] (longitude scaled by its latitude) and its arguments; nothing without [near]. */
    private fun nearest(near: Pair<Double, Double>?): Pair<String, Array<Any>> {
        if (near == null || !near.first.isFinite() || !near.second.isFinite()) return "" to emptyArray()
        val k = kotlin.math.cos(Math.toRadians(near.first)).let { it * it }
        return " ORDER BY (lat-?)*(lat-?)+(lon-?)*(lon-?)*?" to arrayOf(near.first, near.first, near.second, near.second, k)
    }

    /**
     * Places whose name matches any of [terms] (already [Text.norm]ed), nearest to [near] first.
     * The ordering happens in SQL: a chain like A101 has thousands of branches, and taking an
     * arbitrary few hundred before sorting used to miss the ones on screen. [words] matches whole
     * words only ("şok" must not match "sokak", "bim" not "ibrahim"). [box] (lat0, lon0, lat1, lon1)
     * limits the search to an area. [light] leaves out the tags (info), which a list of thousands doesn't need.
     */
    fun placesMatching(terms: List<String>, words: Boolean, near: Pair<Double, Double>?, cats: Set<Int>?, limit: Int, box: DoubleArray? = null, light: Boolean = false): List<PoiR> {
        val conds = ArrayList<String>(); val args = ArrayList<Any>()
        for (t0 in terms) {
            val t = t0.replace("%", "").replace("_", "")
            if (t.isEmpty()) continue
            if (words) {
                conds += "(norm=? OR norm LIKE ? OR norm LIKE ? OR norm LIKE ?)"
                args += t; args += "$t %"; args += "% $t"; args += "% $t %"
            } else { conds += "norm LIKE ?"; args += "%$t%" }
        }
        if (conds.isEmpty()) return emptyList()
        var sql = "${if (light) PSQL_LIGHT else PSQL} WHERE (${conds.joinToString(" OR ")})"
        cats?.let { sql += if (it.isEmpty()) " AND 0" else " AND cat IN (${it.joinToString(",")})" }
        box?.let { sql += " AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?"; args += it[0]; args += it[2]; args += it[1]; args += it[3] }
        if (near != null) {
            val k = kotlin.math.cos(Math.toRadians(near.first)).let { it * it }
            sql += " ORDER BY (lat-?)*(lat-?)+(lon-?)*(lon-?)*?"
            args += near.first; args += near.first; args += near.second; args += near.second; args += k
        }
        sql += " LIMIT $limit"
        return q(sql, *args.toTypedArray()) { poiOf(it) }
    }

    /** Search hits for [places]: neighbourhoods and towns first, then by distance. */
    fun placeHits(places: List<PoiR>, near: Pair<Double, Double>?): List<Hit> {
        fun dist(lat: Double, lon: Double) = near?.let { Geo.dist(it.first, it.second, lat, lon) } ?: 0.0
        return places.sortedWith(compareBy({ if (it.cat == Poi.PLACE) it.rank - 10 else 0 }, { dist(it.lat, it.lon) }))
            .map { Hit(HitKind.PLACE, it.id, it.name.ifEmpty { it.label }, it.label, it.lat, it.lon, Poi.color(it.cat), null) }
    }

    // ------------------------------------------------------------ journeys
    @Volatile private var net: Journeys.Net? = null

    /** The network for [Journeys], built once per opened database (a second or two). */
    fun network(): Journeys.Net? {
        net?.let { return it }
        synchronized(this) {
            net?.let { return it }
            if (db == null) return null
            val stops = ArrayList<Journeys.StopRow>(16000); val variants = ArrayList<Journeys.VariantRow>(4000); val trips = IntList(400_000)
            val road = Regex("900\\d{3}") // the codes of metrobüs stations
            for (f in listOf(db, db2)) {
                q(f, "SELECT id,code,name,lat,lon,mode FROM stop ORDER BY id", emptyArray()) { c ->
                    val m = c.getInt(5)
                    stops.add(Journeys.StopRow(c.getInt(0), c.getString(2) ?: "", c.getDouble(3), c.getDouble(4), if (metrobus && m == Mode.BUS && road.matches(c.getString(1) ?: "")) Journeys.METROBUS else m))
                }
                q(f, "$VSQL ORDER BY v.id", emptyArray()) { c ->
                    val v = variantOf(c)
                    variants.add(Journeys.VariantRow(v.id, v.line, v.ref, v.lineName, if (metrobus && v.mode == Mode.BUS && v.ref in Journeys.METROBUS_REFS) Journeys.METROBUS else v.mode, v.color, v.stops, v.dists))
                }
            }
            q("SELECT variant,days,start,dur FROM trip ORDER BY variant,start,days,dur") { c -> for (k in 0..3) trips.add(c.getInt(k)) }
            return Journeys.Net(Journeys.Source(stops, variants, trips.toArray(), times())).also { net = it }
        }
    }

    /** A line between its stops [i] and [j], in normalised mercator. */
    fun shape(n: Journeys.Net, p: Journeys.Pattern, i: Int, j: Int): List<DoubleArray> {
        val at = DoubleArray(2 * (j - i + 1)) { k -> val s = p.stops[i + k / 2]; if (k % 2 == 0) n.lon[s] else n.lat[s] }
        return LineShape.cut(variant(p.variant)?.let { shape(it.shape) } ?: emptyList(), at).map { Pieces.merc(it) }
    }

    // ------------------------------------------------------------ situational notices (İETT announcements)
    class Notice(val ref: String, val kind: String, val at: String, val msg: String)

    fun notices(ref: String): List<Notice> =
        q("SELECT ref,kind,at,msg FROM notice WHERE ref=?", ref) { Notice(it.getString(0) ?: "", it.getString(1) ?: "", it.getString(2) ?: "", it.getString(3) ?: "") }

    @Volatile private var noticeRefs: Set<String>? = null

    /** Line numbers that have a current announcement. */
    fun noticed(): Set<String> = noticeRefs ?: q("SELECT DISTINCT ref FROM notice") { it.getString(0) ?: "" }.toHashSet().also { noticeRefs = it }

    fun lineRow(id: Int) = by(id, DOLMUS_LINE0, "SELECT ref,name,mode,color FROM line WHERE id=?", id) { arrayOf<Any>(it.getString(0) ?: "", it.getString(1) ?: "", it.getInt(2), it.getInt(3)) }.firstOrNull()

    fun counts(): String {
        fun n(sql: String) = q(sql) { it.getLong(0) }.firstOrNull() ?: 0L
        val bus = n("SELECT count(*) FROM line WHERE mode=0"); val rail = n("SELECT count(*) FROM line WHERE mode>0")
        val stops = n("SELECT count(*) FROM stop"); val places = n("SELECT count(*) FROM poi WHERE cat<>${Poi.PLACE}")
        val dol = q(db2, "SELECT count(*) FROM line", emptyArray()) { it.getLong(0) }.firstOrNull() ?: 0L
        return tr("$bus bus lines · $rail rail/ferry lines · ", "$bus otobüs hattı · $rail raylı/vapur hattı · ") + (if (dol > 0) tr("$dol dolmuş lines · ", "$dol dolmuş hattı · ") else "") +
            tr("$stops stops · $places places", "$stops durak · $places yer")
    }
}

/** Timetable arithmetic (pure). Seconds count from midnight of the service day. */
object Times {
    /** Bit for a java.util.Calendar day of week (Monday = bit 0). */
    fun dayBit(calDay: Int) = 1 shl ((calDay + 5) % 7)

    /**
     * The next departures at stop [idx] of a variant, from [now] (seconds today). Trips of the
     * previous service day that run past midnight count too. Times may exceed 86 400 (after midnight).
     */
    fun next(trips: IntArray, dists: IntArray, idx: Int, now: Int, today: Int, yesterday: Int, count: Int): List<Int> {
        val total = dists.lastOrNull()?.takeIf { it > 0 } ?: 1
        val frac = (dists.getOrElse(idx) { 0 }).toDouble() / total
        val out = ArrayList<Int>()
        var i = 0
        while (i < trips.size) {
            val days = trips[i]; val start = trips[i + 1]; val dur = trips[i + 2]
            val at = start + (dur * frac).toInt()
            if (days and today != 0 && at >= now - 30) out.add(at)
            if (days and yesterday != 0 && at - 86400 >= now - 30) out.add(at - 86400)
            i += 3
        }
        out.sort()
        // the same departure twice (two calendars of one feed both covering today) is one bus
        return dedupe(out).take(count)
    }

    private fun dedupe(sorted: ArrayList<Int>): List<Int> {
        var w = 0
        for (k in sorted.indices) if (k == 0 || sorted[k] != sorted[w - 1]) sorted[w++] = sorted[k]
        sorted.subList(w, sorted.size).clear()
        return sorted
    }

    /**
     * Which of the first [shown] departures in [next] is the day's last one, or -1. [next] must come from [next]
     * asked for at least shown + 1: fewer means nothing runs after them (until tomorrow's service).
     */
    fun lastShown(next: List<Int>, shown: Int): Int = if (next.isNotEmpty() && next.size <= shown) next.size - 1 else -1

    /** All departures at stop [idx] on days matching [dayMask]. */
    fun all(trips: IntArray, dists: IntArray, idx: Int, dayMask: Int): List<Int> {
        val total = dists.lastOrNull()?.takeIf { it > 0 } ?: 1
        val frac = (dists.getOrElse(idx) { 0 }).toDouble() / total
        val out = ArrayList<Int>()
        var i = 0
        while (i < trips.size) {
            if (trips[i] and dayMask != 0) out.add(trips[i + 1] + (trips[i + 2] * frac).toInt())
            i += 3
        }
        out.sort()
        return dedupe(out)
    }

    fun clock(sec: Int): String {
        val s = ((sec % 86400) + 86400) % 86400
        return String.format(java.util.Locale.US, "%02d:%02d", s / 3600, (s / 60) % 60)
    }

    fun mins(sec: Int, now: Int): String {
        val m = (sec - now) / 60
        return if (m <= 0) tr("now", "şimdi") else if (m < 60) tr("$m min", "$m dk") else clock(sec)
    }
}
