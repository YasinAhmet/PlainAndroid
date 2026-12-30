package app.plain.maps

import app.plain.lang.tr
import kotlin.math.floor

/**
 * Journeys by public transport and by the clock: what is asked of [TransitPlan] and what its answers mean. The desktop app has the same in
 * journeys.py. Every line is a pattern: stops in order, how far along in time each is, and when its vehicles start. That comes from the
 * city's timetable (buses), from shared/maps/times_*.json (rail, ferries, dolmuş), or, where nobody publishes any, is a guess and shown as one.
 */
object Journeys {
    const val TIMETABLE = 0
    const val HEADWAY = 1
    const val GUESS = 2
    const val ALL_MODES = 0xFF
    /** İETT's metrobüs lines are buses to the phone's database, but not to the planner: they have a road of their own. */
    const val METROBUS = 6
    val METROBUS_REFS = setOf("34", "34A", "34AS", "34BZ", "34C", "34G", "34T", "34U", "34Z")

    private val SPEED = intArrayOf(16, 33, 17, 14, 18, 42, 34, 19) // km/h with the stops
    /** Without any published time: from, to, every (minutes). */
    private val USUAL = arrayOf(intArrayOf(390, 1350, 20), intArrayOf(360, 1440, 6), intArrayOf(360, 1440, 8), intArrayOf(480, 1200, 10), intArrayOf(420, 1260, 40),
        intArrayOf(360, 1410, 15), intArrayOf(0, 1440, 5), intArrayOf(360, 1380, 10))

    private fun rail(m: Int) = m == Mode.METRO || m == Mode.TRAM || m == Mode.CABLE || m == Mode.TRAIN

    class StopRow(val id: Int, val name: String, val lat: Double, val lon: Double, val mode: Int)
    class VariantRow(val id: Int, val line: Int, val ref: String, val name: String, val mode: Int, val color: Int, val stops: IntArray, val dists: IntArray)

    /** What the network is made of; the lists by id. [trips]: 4 numbers each (variant, days, start, duration), sorted. [times]: the times file. */
    class Source(val stops: List<StopRow>, val variants: List<VariantRow>, val trips: IntArray, val times: String?)

    /** One way a line runs. [stops]: the network's stops; [far]: how far along, in time. [variant]: the line on the map it is drawn along, or 0. */
    class Pattern(var variant: Int, val service: Boolean, val line: String, val ref: String, val name: String, val mode: Int, var color: Int, val stops: IntArray, val far: IntArray,
        internal val trips: IntArray, internal val bands: List<IntArray>, val source: String = "") {
        val title get() = ref.ifEmpty { name }
        /** [variant] is this very way of the line, not a longer one it is drawn along. */
        internal var fits = false
    }

    class Net(src: Source) {
        val lat = DoubleList(); val lon = DoubleList()
        val name = ArrayList<String>()
        /** The stop's number in the database, or 0 for a stop of the times file. */
        val of = ArrayList<Int>()
        private val hub = ArrayList<Boolean>()
        val patterns = ArrayList<Pattern>()
        val engine: TransitNet
        private val grid = HashMap<Long, ArrayList<Int>>()

        init {
            val dolmus = HashMap<Int, List<IntArray>>()
            src.times?.let { services(it, dolmus) }
            city(src, dolmus)
            val po = IntArray(patterns.size + 1); val ps = IntList(4096); val pw = IntList(4096); val tr = IntList(4096); val ba = IntList(1024)
            val lines = HashMap<String, Int>()
            val pline = IntArray(patterns.size)
            patterns.forEachIndexed { n, p ->
                p.stops.forEach(ps::add); p.far.forEach(pw::add); po[n + 1] = ps.size
                pline[n] = lines.getOrPut(p.line) { lines.size }
                for (i in p.trips.indices step 3) { tr.add(n); tr.add(p.trips[i]); tr.add(p.trips[i + 1]); tr.add(p.trips[i + 2]) }
                for (b in p.bands) { ba.add(n); b.forEach(ba::add) }
            }
            engine = TransitNet(lat.toArray(), lon.toArray(), ByteArray(hub.size) { if (hub[it]) 1 else 0 }, po, ps.toArray(), pw.toArray(), pline, IntArray(patterns.size) { patterns[it].mode }, tr.toArray(), ba.toArray())
        }

        private fun stop(la: Double, lo: Double, n: String, id: Int, big: Boolean): Int { lat.add(la); lon.add(lo); name.add(n); of.add(id); hub.add(big); return name.size - 1 }

        private fun cell(y: Int, x: Int) = (y.toLong() shl 32) + x

        /** The lines of the times file, and how often its dolmuş lines go. */
        private fun services(text: String, dolmus: HashMap<Int, List<IntArray>>) {
            val d = try { org.json.JSONObject(text) } catch (_: Exception) { return }
            if (d.optInt("v") != 1) return
            val at = HashMap<String, Int>()
            val lines = d.optJSONArray("lines") ?: org.json.JSONArray()
            for (k in 0 until lines.length()) {
                val r = lines.getJSONObject(k); val mode = r.getInt("mode"); val sts = r.getJSONArray("stops")
                val far = IntArray(sts.length())
                val st = IntArray(sts.length()) { i ->
                    val s = sts.getJSONArray(i); val la = s.getDouble(1); val lo = s.getDouble(2)
                    far[i] = s.getInt(3)
                    at.getOrPut("$mode|${s.getString(0)}|${Math.rint(la * 1e4).toInt()}|${Math.rint(lo * 1e4).toInt()}") {
                        stop(la, lo, s.getString(0), 0, true).also { grid.getOrPut(cell(floor(la / 0.005).toInt(), floor(lo / 0.005).toInt())) { ArrayList() }.add(it) }
                    }
                }
                val trips = IntList(256); val bands = ArrayList<IntArray>()
                r.optJSONArray("trips")?.let { l -> for (i in 0 until l.length()) { val x = l.getJSONArray(i); val s = x.getJSONArray(1); for (y in 0 until s.length()) { trips.add(x.getInt(0)); trips.add(s.getInt(y)); trips.add(far.last()) } } }
                r.optJSONArray("every")?.let { l -> for (i in 0 until l.length()) bands.add(band(l.getJSONArray(i), far.last(), if (r.optInt("guess") != 0) GUESS else HEADWAY)) }
                val ref = r.optString("ref"); val name = r.optString("name")
                patterns.add(Pattern(0, true, "t|$mode|${Text.norm(ref.ifEmpty { name })}", ref, name, mode, Mode.defaultColor(mode), st, far, trips.toArray(), bands, r.optString("src")))
            }
            d.optJSONArray("dolmus")?.let { l ->
                for (i in 0 until l.length()) {
                    val x = l.getJSONArray(i); val ids = x.getJSONArray(0); val b = x.getJSONArray(1)
                    val bands = List(b.length()) { band(b.getJSONArray(it), 0, HEADWAY) }
                    for (k in 0 until ids.length()) dolmus[ids.getInt(k)] = bands
                }
            }
        }

        private fun band(b: org.json.JSONArray, dur: Int, kind: Int) = intArrayOf(b.getInt(0), b.getInt(1), b.getInt(2), b.getInt(3), dur, kind)

        private fun city(src: Source, dolmus: Map<Int, List<IntArray>>) {
            val at = HashMap<Int, Int>(); val own = HashMap<Int, StopRow>(src.stops.size * 2)
            for (s in src.stops) own[s.id] = s
            val services = patterns.size
            val trips = HashMap<Int, IntArray>() // variant → where its trips begin and end
            var i = 0
            while (i < src.trips.size) { val v = src.trips[i]; val a = i; while (i < src.trips.size && src.trips[i] == v) i += 4; trips[v] = intArrayOf(a, i) }
            val close = HashMap<Int, Set<Int>>() // stop → the stops of the times file within 350 m
            fun around(id: Int) = close.getOrPut(id) {
                val s = own.getValue(id); val cy = floor(s.lat / 0.005).toInt(); val cx = floor(s.lon / 0.005).toInt()
                val o = HashSet<Int>()
                for (y in -1..1) for (x in -1..1) grid[cell(cy + y, cx + x)]?.forEach { if (Geo.dist(s.lat, s.lon, lat[it], lon[it]) <= 350) o.add(it) }
                o
            }
            for (v in src.variants) {
                val st = v.stops
                if (st.size < 2 || v.dists.size != st.size || st.any { it !in own }) continue
                if ((rail(v.mode) || v.mode == Mode.FERRY) && covered(st.map { around(it) }, v, services)) continue
                val far = v.dists.copyOf()
                for (k in 1 until far.size) far[k] = maxOf(far[k], far[k - 1])
                val usual = maxOf(60, (far.last() / 1000.0 / SPEED[v.mode] * 3600).toInt())
                val own3 = IntList(64)
                trips[v.id]?.let { (a, b) ->
                    for (k in a until b step 4) if (src.trips[k + 2] < 129_600) {
                        val dur = src.trips[k + 3]
                        own3.add(src.trips[k + 1]); own3.add(src.trips[k + 2]); own3.add(if (dur * 5L > usual && dur < usual * 4 + 1800) dur else usual)
                    }
                }
                val bands = if (own3.size > 0) emptyList() else dolmus[v.id]?.map { b -> b.copyOf().also { it[4] = usual } }
                    ?: USUAL[v.mode].let { (a, b, e) -> listOf(intArrayOf(127, a * 60, b * 60, e * 60, usual, GUESS)) }
                val ids = IntArray(st.size) { k -> at.getOrPut(st[k]) { val s = own.getValue(st[k]); stop(s.lat, s.lon, s.name, s.id, s.mode != Mode.BUS && s.mode != Mode.DOLMUS) } }
                patterns.add(Pattern(v.id, false, "c|${v.line}", v.ref, v.name, v.mode, v.color, ids, far, own3.toArray(), bands))
            }
        }

        /** A line of the map that the times file has: that one is used, drawn along this one. */
        private fun covered(near: List<Set<Int>>, v: VariantRow, services: Int): Boolean {
            var hit = false
            val all = near.flatMapTo(HashSet()) { it }
            for (k in 0 until services) {
                val p = patterns[k]
                if (p.mode != v.mode && !(rail(p.mode) && rail(v.mode)) || near.first().isEmpty() && near.last().isEmpty()) continue
                val place = HashMap<Int, Int>()
                p.stops.forEachIndexed { i, s -> place[s] = i }
                val fits = if (v.mode == Mode.FERRY) {
                    val a = near.first().mapNotNull { place[it] }.minOrNull() ?: -1; val b = near.last().mapNotNull { place[it] }.minOrNull() ?: -1
                    a in 0 until b
                } else {
                    var last = -1; var got = 0
                    for (l in near) l.mapNotNull { place[it] }.filter { it >= last }.minOrNull()?.let { last = it; got++ }
                    got >= 2 && got * 5 >= near.size * 4
                }
                if (fits) hit = true
                if (!p.fits && (fits || p.variant == 0 && v.mode != Mode.FERRY && p.stops.count { it in all } * 5 >= p.stops.size * 4)) {
                    p.variant = v.id; p.fits = fits
                    if (v.mode != Mode.FERRY) p.color = v.color
                }
            }
            return hit
        }
    }

    // ------------------------------------------------------------ answers
    /** One departure at a stop and what it leads to: a fork of a journey. [same]: the planned line again. [back]: the planned vehicle one is on again later, so nothing is lost. */
    class Way(val j: Journey, val same: Boolean, val back: String? = null) {
        val dep get() = j.legs[0].dep
        val arrive get() = j.arrive
        val legs get() = j.legs
        /** When one has to be at the stop. */
        val by get() = dep - legs[0].wait
    }

    /** A line that does the same as another. */
    class Also(val p: Pattern, val i: Int, val j: Int)

    /** One ride. All times are seconds from midnight of the day asked for. [at]: when one is at its stop as planned; [walk]: seconds to it. */
    data class Leg(val n: Int, val p: Pattern, val i: Int, val j: Int, val at: Int, val dep: Int, val arr: Int, val walk: Int, val every: Int, val wait: Int, val kind: Int, val sure: Int, val also: List<Also>) {
        /** What is worth taking at its stop, by time; when it is missed; when one is early. */
        var ways: List<Way> = emptyList(); internal set
        var missed: List<Way> = emptyList(); internal set
        var early: List<Way> = emptyList(); internal set
        var last = false; internal set
        val board get() = p.stops[i]
        val alight get() = p.stops[j]
        val spare get() = dep - at
        /** Its times are not to the minute: it goes every so often, or nobody publishes when. */
        val about get() = every > 0

        /** (stop, time) from boarding to getting off. */
        fun calls(): List<Pair<Int, Int>> {
            val a = p.far[i]; val all = (p.far[j] - a).coerceAtLeast(1)
            return (i..j).map { p.stops[it] to dep + ((arr - dep).toLong() * (p.far[it] - a) / all).toInt() }
        }

        /** What to take when one is at the stop at [t]: the way that is there first; of equal ones the planned one, else the next to come. */
        fun best(t: Int): Way? = ways.filter { it.by >= t }.minWithOrNull(compareBy({ it.arrive }, { it.dep != dep }, { it.dep }))
    }

    class Journey(val leave: Int, val arrive: Int, val walk: Int, val end: Int, val chance: Int, val legs: List<Leg>) {
        val tags = ArrayList<String>()
        val key get() = legs.joinToString(">") { it.p.title }
        fun matches(saved: String): Boolean {
            val r = saved.split(">")
            return r.size == legs.size && r.indices.all { i -> legs[i].p.title == r[i] || legs[i].also.any { it.p.title == r[i] } }
        }
        /** Every ride is from a timetable. */
        val sure get() = legs.all { it.every == 0 }
        val guessed get() = legs.any { it.kind == GUESS }
        /** When one is there if a change fails: the plan B that costs most. */
        val late get() = legs.drop(1).mapNotNull { it.missed.firstOrNull()?.arrive }.maxOrNull() ?: arrive
        /** 0: whatever fails costs little or hardly fails; 1: that hardly fails, but costs an hour or the night; 2: a change is tight; 3: one is likely missed. */
        val risk get() = when {
            legs.size < 2 || late <= arrive + 600 && legs.drop(1).all { it.missed.isNotEmpty() } -> 0
            chance < 60 -> 3
            chance < 85 -> 2
            else -> if (legs.drop(1).any { it.last }) 1 else 0
        }

        /** The same from its ride [n] on. */
        internal fun rest(n: Int): Journey { val l = legs.drop(n); return Journey(l[0].dep, arrive, l.drop(1).sumOf { it.walk } + end, end, chance, l) }
    }

    /** [last]: the latest one can leave to be there before the night's end, or null. [far]: metres to the first and from the last stop when they are no longer near, else 0. */
    class Answer(val t0: Int, val until: Int, val last: Int?, val far: Pair<Int, Int>, val journeys: List<Journey>)

    fun tagName(t: String) = when (t) {
        "fastest" -> tr("Fastest", "En hızlı"); "changes" -> tr("Fewest changes", "En az aktarma"); "walking" -> tr("Least walking", "En az yürüme")
        "surest" -> tr("Safest", "En güvenli"); else -> tr("Leaves latest", "En geç çıkış")
    }

    private fun tag(js: List<Journey>, arrive: Boolean) {
        if (js.size < 2) return
        fun one(name: String, gap: Int, f: (Journey) -> Int) { val l = js.sortedBy(f); if (f(l[1]) - f(l[0]) >= gap) l[0].tags.add(name) }
        one("fastest", 60) { if (arrive) it.arrive - it.leave else it.arrive }
        one("changes", 1) { it.legs.size }
        one("walking", 120) { it.walk }
        one("surest", 5) { -it.chance }
        one("latest", 60) { -it.leave }
    }

    /**
     * Going from a to b, leaving at [t] (seconds from midnight of [day], 0 = Monday) or, with [arrive], being there by then. [margin]: seconds
     * to spare at a change besides the walk. Null when nothing goes there.
     */
    fun plan(net: Net, aLa: Double, aLo: Double, bLa: Double, bLo: Double, t: Int, day: Int, arrive: Boolean = false, modes: Int = ALL_MODES, margin: Int = 60, rides: Int = 4, most: Int = 8, forks: Boolean = true): Answer? {
        val e = net.engine
        val na = e.nearest(aLa, aLo, modes); val nb = e.nearest(bLa, bLo, modes)
        if (na < 0) return null
        var q: TransitPlan? = null
        var ra = 0.0; var rb = 0.0
        for (more in intArrayOf(0, 700, 2000, 4500)) { // only as far on foot as it takes for something to go
            ra = maxOf(600.0, na + 200.0) + more; rb = maxOf(600.0, nb + 200.0) + more
            q = e.plan(day, aLa, aLo, bLa, bLo, ra, rb, t, arrive, 0, rides, modes, margin)
            if (q != null) break
        }
        q ?: return null
        val js = q.journeys(most).mapTo(ArrayList()) { journey(net, it) }
        if (!arrive || !forks) tag(js, arrive)
        val out = Answer(q.t0, q.tmax, q.last.takeIf { it > -100_000 }, (if (na > 600) na else 0) to (if (nb > 600) nb else 0), js)
        if (!forks || js.isEmpty()) return out
        val boards = if (arrive) e.plan(day, aLa, aLo, bLa, bLo, ra, rb, t, true, 4500, rides, modes, margin) ?: q else q
        for (j in js) j.legs.forEachIndexed { n, l -> forks(net, boards, j, n, l) }
        // where nothing is left in the time looked at: what goes later, if anything does
        val again = HashMap<List<Int>, Answer?>()
        for (j in js) j.legs.forEachIndexed { n, l -> later(net, again, j, n, l, bLa, bLo, day, modes, margin, rides) }
        if (arrive) { // those have time to spare in case something fails: also the last one that is there in time when nothing does
            var from: Journey? = null; var best: Way? = null; var leave = 0
            for (j in js) for (w in j.legs[0].ways) {
                val x = w.by - w.legs[0].walk - j.legs[0].walk; val b = best
                if (w.arrive <= t && w.j.chance >= 40 && (b == null || x > leave || x == leave && w.arrive < b.arrive)) { from = j; best = w; leave = x }
            }
            if (from != null && best != null && leave >= js.maxOf { it.leave } + 240) js.add(1, switch(net, from, 0, best, bLa, bLo, day, modes, margin, rides))
            tag(js, true)
        }
        return out
    }

    /** What goes much later, when nothing else does; and whether missing this ride costs much. */
    private fun later(net: Net, again: HashMap<List<Int>, Answer?>, j: Journey, n: Int, l: Leg, bLa: Double, bLo: Double, day: Int, modes: Int, margin: Int, rides: Int) {
        if (l.missed.isEmpty()) {
            val a = again.getOrPut(listOf(l.board, l.dep / 300, n)) { plan(net, net.lat[l.board], net.lon[l.board], bLa, bLo, l.dep + 60, day, false, modes, margin, maxOf(1, rides - n), 3, false) }
            l.missed = a?.journeys.orEmpty().map { x -> Way(x, x.legs[0].p.line == l.p.line) }
        }
        l.last = l.missed.isEmpty() || l.missed[0].arrive - j.arrive > 5400
    }

    private fun journey(net: Net, o: TransitPlan.Trip): Journey {
        var t = o.leave
        return Journey(o.leave, o.arrive, o.walk, o.end, o.chance, o.legs.map { l ->
            Leg(l.pattern, net.patterns[l.pattern], l.i, l.j, t + l.walk, l.dep, l.arr, l.walk, l.every, l.wait, l.kind, l.sure, l.also.map { Also(net.patterns[it[0]], it[1], it[2]) }).also { t = l.arr }
        })
    }

    /** What else leaves at a leg's stop, before it and after it. [taken]: the rides before it in the plan [q]. */
    private fun forks(net: Net, q: TransitPlan, j: Journey, n: Int, l: Leg, taken: Int = n) {
        val ways = q.board(l.board, taken, l.at - (if (n > 0) 1200 else 0), l.dep + 5400, l.n).map { o ->
            val w = journey(net, o)
            if (w.legs[0].p.line == l.p.line && w.legs[0].dep == l.dep) return@map Way(j.rest(n), true) // the plan itself
            // the planned vehicle, boarded later on: the same way from there
            val back = if (o.arrive > j.arrive + 60) null else w.legs.drop(1).firstNotNullOfOrNull { x -> j.legs.drop(n + 1).firstOrNull { it.p === x.p && it.arr == x.arr } }?.p?.title
            Way(w, w.legs[0].p.line == l.p.line, back)
        }
        var best = Int.MAX_VALUE
        val keep = ArrayList<Way>()
        for (w in ways.asReversed()) if (w.arrive < best || w.same && w.dep == l.dep) { best = minOf(best, w.arrive); keep.add(0, w) } // worth taking only when nothing later is there as early
        l.ways = keep
        var after = ways.filter { it.dep > l.dep }
        if (l.every > 0) after = after.filter { !it.same || it.dep >= l.dep + l.every / 2 } // it comes again in a while, whenever that is
        // first the best plan B, then the next one of the same line, then the other good ones
        val good = after.sortedWith(compareBy({ it.arrive }, { it.dep })).let { g -> g.filter { it.arrive <= g[0].arrive + 2700 } }
        l.missed = firsts(good.take(1) + after.filter { it.same }.take(1) + good, 4)
        l.early = firsts(ways.filter { it.by < l.dep - l.wait && it.arrive < j.arrive - 90 && !(it.same && l.every > 0) }.sortedWith(compareBy({ -it.dep }, { it.arrive })), 2)
    }

    /** The journey [j] when [way] is taken at its leg [n] instead: with its own forks from there on. */
    fun switch(net: Net, j: Journey, n: Int, way: Way, bLa: Double, bLo: Double, day: Int, modes: Int = ALL_MODES, margin: Int = 60, rides: Int = 4): Journey {
        val rest = way.j; val old = j.legs[n]; val e = net.engine
        val l = rest.legs[0].let { it.copy(walk = it.walk + old.walk, at = minOf(it.dep, old.at + it.walk)) } // as it is seen from the ride before, or from the start
        val before = ArrayList<Leg>()
        var by = l.dep - l.wait - l.walk
        for (x in j.legs.take(n).asReversed()) { // one is early only when the rides before were
            val c = if (x.arr <= by) x.copy() else x.copy(arr = by, dep = minOf(x.dep, by), at = minOf(x.at, x.dep, by))
            c.ways = x.ways; c.missed = x.missed; c.early = x.early
            before.add(0, c); by = c.dep - c.wait - c.walk
        }
        val legs = before + l + rest.legs.drop(1)
        val out = Journey(if (n > 0) j.leave else l.dep - l.wait - l.walk, rest.arrive, legs.sumOf { it.walk } + rest.end, rest.end, legs.take(n).drop(1).fold(rest.chance) { c, x -> c * x.sure / 100 }, legs)
        val rb = maxOf(600.0, e.nearest(bLa, bLo, modes) + 200.0, (rest.end / 0.975).toInt() + 50.0)
        e.plan(day, net.lat[l.board], net.lon[l.board], bLa, bLo, 400.0, rb, l.dep - 900, false, 0, maxOf(1, rides - n), modes, margin)?.let { q ->
            for (k in n until legs.size) forks(net, q, out, k, legs[k], k - n)
        }
        before.forEachIndexed { k, x -> x.ways = x.ways.map { if (it.same && it.dep == j.legs[k].dep) Way(out.rest(k), true) else it } }
        val again = HashMap<List<Int>, Answer?>()
        for (k in legs.indices) later(net, again, out, k, legs[k], bLa, bLo, day, modes, margin, rides)
        return out
    }

    /** The first of each line. */
    private fun firsts(ways: List<Way>, most: Int) = ways.distinctBy { it.legs[0].p.line }.take(most)
}
