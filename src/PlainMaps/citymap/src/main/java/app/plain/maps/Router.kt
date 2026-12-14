package app.plain.maps

import kotlin.math.cos
import kotlin.math.sqrt

/**
 * The transit network as the route finder sees it: lines (variants) and the stops they touch.
 * Two lines "contact" where one of their stops lies within [TRANSFER] metres of the other's.
 * No walking or street routing: only the lines and where they meet.
 */
class Network(
    val stopId: IntArray,
    val stopLat: DoubleArray,
    val stopLon: DoubleArray,
    val varId: IntArray,
    val varLine: IntArray,
    /** stop indices (into stopId) of each variant, in riding order */
    val varStops: Array<IntArray>,
    /** metres from the first stop, per stop of each variant */
    val varDists: Array<IntArray>,
) {
    companion object {
        const val TRANSFER = 250.0
    }

    /** For every stop: pairs (variant index, position in it), flattened. */
    val serves: Array<IntArray>
    /** For every stop: the stops within [TRANSFER] metres (itself included) and their distances. */
    val near: Array<IntArray>
    val nearD: Array<IntArray>
    private val index = HashMap<Int, Int>()
    private val cellOf = HashMap<Long, MutableList<Int>>()
    private val kLat = 111_320.0
    private val kLon: Double

    init {
        stopId.forEachIndexed { i, id -> index[id] = i }
        val lists = Array(stopId.size) { IntList(4) }
        for (v in varStops.indices) for ((pos, s) in varStops[v].withIndex()) { lists[s].add(v); lists[s].add(pos) }
        serves = Array(stopId.size) { lists[it].toArray() }
        kLon = 111_320.0 * cos(Math.toRadians(if (stopLat.isEmpty()) 41.0 else stopLat.average()))
        for (i in stopId.indices) cellOf.getOrPut(cell(stopLat[i], stopLon[i])) { ArrayList() }.add(i)
        val nb = Array(stopId.size) { IntList(8) }
        val nd = Array(stopId.size) { IntList(8) }
        for (i in stopId.indices) {
            within(stopLat[i], stopLon[i], TRANSFER) { j, d -> nb[i].add(j); nd[i].add(d.toInt()) }
        }
        near = Array(stopId.size) { nb[it].toArray() }
        nearD = Array(stopId.size) { nd[it].toArray() }
    }

    fun indexOf(stopDbId: Int) = index[stopDbId] ?: -1

    private fun cell(lat: Double, lon: Double): Long {
        val cy = Math.floor(lat * kLat / TRANSFER).toLong()
        val cx = Math.floor(lon * kLon / TRANSFER).toLong()
        return (cy shl 32) xor (cx and 0xFFFFFFFFL)
    }

    fun dist(i: Int, lat: Double, lon: Double): Double {
        val dy = (stopLat[i] - lat) * kLat
        val dx = (stopLon[i] - lon) * kLon
        return sqrt(dx * dx + dy * dy)
    }

    /** Every stop within r metres of a point. */
    fun within(lat: Double, lon: Double, r: Double, cb: (Int, Double) -> Unit) {
        if (!lat.isFinite() || !lon.isFinite() || r.isNaN()) return
        val k = Math.ceil(r / TRANSFER).toLong()
        // a wide circle (the nearest-stop fallback) has more grid cells than the city has stops: look at every stop
        if (k > 120) {
            for (j in stopId.indices) { val d = dist(j, lat, lon); if (d <= r) cb(j, d) }
            return
        }
        val cy = Math.floor(lat * kLat / TRANSFER).toLong()
        val cx = Math.floor(lon * kLon / TRANSFER).toLong()
        for (dy in -k..k) for (dx in -k..k) {
            val l = cellOf[((cy + dy) shl 32) xor ((cx + dx) and 0xFFFFFFFFL)] ?: continue
            for (j in l) { val d = dist(j, lat, lon); if (d <= r) cb(j, d) }
        }
    }
}

/**
 * Finds journeys from A to B by line contacts: fewest changes first, then the shortest ride,
 * ending at a stop close to B. Works in rounds (0 changes, 1, 2 …); in each round every line
 * reachable so far is ridden to every later stop, and changes are allowed between stops that are
 * within [Network.TRANSFER] metres of each other.
 */
object Router {
    /** Start and destination closer than this are the same place: walk (the finder would offer a one-stop ride). */
    const val SAME_PLACE_M = 250.0

    fun samePlace(aLat: Double, aLon: Double, bLat: Double, bLon: Double) = Geo.dist(aLat, aLon, bLat, bLon) < SAME_PLACE_M

    /**
     * The options to show: the first [k] of [sorted], plus the one whose key is [prefer] (a saved route opened again)
     * when it is a candidate but ranked lower (a night line by day, say). [key] gives an option's line sequence.
     */
    fun <T> withPreferred(sorted: List<T>, k: Int, prefer: String?, key: (T) -> String): List<T> {
        val top = sorted.take(k)
        if (prefer == null || top.any { key(it) == prefer }) return top
        val p = sorted.firstOrNull { key(it) == prefer } ?: return top
        return top + p
    }

    class Leg(val v: Int, val from: Int, val to: Int)

    class Journey(val legs: List<Leg>, val startDist: Int, val endDist: Int, val rideMeters: Int, val walkMeters: Int) {
        val changes get() = legs.size - 1
        val score get() = rideMeters + 4 * walkMeters
    }

    private class Label(val cost: Int, val ride: Int, val walk: Int, val start: Int, val prev: Label?, val leg: Leg?, val line: Int)

    /** The result of [findAlways]: [widened] when no journey ended within 500 m and the ends were moved to the nearest reachable stops. */
    class Found(val journeys: List<Journey>, val widened: Boolean)

    /** Destination circles tried, in metres, when no journey ends within 500 m of it; the last one takes any stop. */
    private val RINGS = doubleArrayOf(500.0, 1000.0, 2000.0, 4000.0, 8000.0, 16000.0, 32000.0, 1e7)

    /**
     * Like [find], but always finds a way when lines reach anywhere at all: first the normal search (both ends within
     * 500 m, two changes); failing that, the start may be the stop nearest to it and the journey ends at the stop
     * nearest to the destination that the lines reach (rings of 1, 2, 4 … km), the rest on foot. Those journeys are
     * ranked by ride plus four times the walking, not by changes first, so a long walk is what is avoided.
     */
    fun findAlways(net: Network, aLat: Double, aLon: Double, bLat: Double, bLon: Double, k: Int = 3): Found {
        val direct = find(net, aLat, aLon, bLat, bLon, k = k)
        if (direct.isNotEmpty()) return Found(direct, false)
        if (!aLat.isFinite() || !aLon.isFinite() || !bLat.isFinite() || !bLon.isFinite()) return Found(emptyList(), false)
        val nearA = nearest(net, aLat, aLon) ?: return Found(emptyList(), false)
        val nearB = nearest(net, bLat, bLon) ?: return Found(emptyList(), false)
        val rA = maxOf(500.0, nearA + 300.0)
        for (rB in RINGS) {
            if (rB < nearB) continue
            if (rA == 500.0 && rB == 500.0) continue // that was the normal search
            val j = find(net, aLat, aLon, bLat, bLon, rA = rA, rB = rB, maxChanges = 3, k = k, byScore = true)
            if (j.isNotEmpty()) return Found(j, true)
        }
        return Found(emptyList(), true)
    }

    /** Metres to the stop nearest to a point, or null without stops. */
    fun nearest(net: Network, lat: Double, lon: Double): Double? {
        var best = Double.MAX_VALUE
        for (i in net.stopId.indices) { val d = net.dist(i, lat, lon); if (d < best) best = d }
        return if (best == Double.MAX_VALUE) null else best
    }

    /** Up to [k] journeys with different line sequences, best first (fewest changes first, or by [Journey.score] with [byScore]). */
    fun find(
        net: Network, aLat: Double, aLon: Double, bLat: Double, bLon: Double,
        rA: Double = 500.0, rB: Double = 500.0, maxChanges: Int = 2, k: Int = 3, perStop: Int = 4, byScore: Boolean = false,
    ): List<Journey> {
        val n = net.stopId.size
        // boardable labels for this round
        var board = arrayOfNulls<MutableList<Label>>(n)
        net.within(aLat, aLon, rA) { s, d ->
            val l = Label(4 * d.toInt(), 0, d.toInt(), d.toInt(), null, null, -1)
            board[s] = mutableListOf(l)
        }
        val goal = HashMap<Int, Int>()
        net.within(bLat, bLon, rB) { s, d -> goal[s] = d.toInt() }
        if (goal.isEmpty() || board.all { it == null }) return emptyList()

        val found = ArrayList<Journey>()
        var firstRound = -1
        for (round in 0..maxChanges) {
            if (firstRound >= 0 && round > firstRound + 1) break
            // ride: for each variant, the best way onto it, then every later stop
            val bestOn = HashMap<Int, Pair<Label, Int>>() // variant → (label, boarding position)
            val onCost = HashMap<Int, Int>()
            for (s in 0 until n) {
                val ls = board[s] ?: continue
                val sv = net.serves[s]
                var i = 0
                while (i < sv.size) {
                    val v = sv[i]; val pos = sv[i + 1]
                    i += 2
                    val stops = net.varStops[v]
                    if (pos >= stops.size - 1) continue
                    val line = net.varLine[v]
                    for (l in ls) {
                        if (l.line == line) continue // no change onto the same line
                        val c = l.cost - net.varDists[v][pos]
                        val cur = onCost[v]
                        if (cur == null || c < cur) { onCost[v] = c; bestOn[v] = l to pos }
                    }
                }
            }
            val arrive = arrayOfNulls<MutableList<Label>>(n)
            for ((v, lp) in bestOn) {
                val (l, pos) = lp
                val stops = net.varStops[v]; val dists = net.varDists[v]; val line = net.varLine[v]
                for (j in pos + 1 until stops.size) {
                    val ride = dists[j] - dists[pos]
                    val lab = Label(l.cost + ride, l.ride + ride, l.walk, l.start, l, Leg(v, pos, j), line)
                    keep(arrive, stops[j], lab, perStop)
                }
            }
            // journeys ending near B
            for ((s, d) in goal) {
                val ls = arrive[s] ?: continue
                for (l in ls) {
                    val legs = ArrayList<Leg>()
                    var x: Label? = l
                    while (x?.leg != null) { legs.add(0, x.leg!!); x = x.prev }
                    found.add(Journey(legs, l.start, d, l.ride, l.walk + d))
                    if (firstRound < 0) firstRound = round
                }
            }
            if (round == maxChanges) break
            // change: from each arrival to the stops around it
            val next = arrayOfNulls<MutableList<Label>>(n)
            for (s in 0 until n) {
                val ls = arrive[s] ?: continue
                val nb = net.near[s]; val nd = net.nearD[s]
                for (q in nb.indices) {
                    for (l in ls) {
                        val walk = nd[q]
                        keep(next, nb[q], Label(l.cost + 4 * walk + 300, l.ride, l.walk + walk, l.start, l.prev, l.leg, l.line), perStop)
                    }
                }
            }
            board = next
        }
        // best per line sequence, fewest changes first
        val seen = HashSet<String>()
        val order: Comparator<Journey> = if (byScore) compareBy { it.score + 1500 * it.changes } else compareBy({ it.changes }, { it.score })
        return found.sortedWith(order)
            .filter { j -> seen.add(j.legs.joinToString(">") { net.varLine[it.v].toString() }) }
            .take(k)
    }

    /** Boarding stops this close to a leg's own count as "the same place" for a parallel line. */
    const val PARALLEL_BOARD = 150.0

    /** A last leg's parallel gets off at most this far from where the leg itself does. */
    const val LAST_LEG_SPREAD = 1000.0

    /**
     * For each leg of [j], the other lines that do the same job: they stop within [PARALLEL_BOARD] metres of the leg's
     * boarding stop, then (later on their route) within [Network.TRANSFER] of the next leg's boarding stop, or for the
     * last leg no further from the destination than the leg itself ends (plus a change's walk). A line that gets
     * there the long way round (more than half as far again plus 1.5 km) doesn't count. One variant per line, the
     * shortest ride first, at most [max] per leg. These are the buses one can take "whichever comes first".
     */
    fun parallels(net: Network, j: Journey, bLat: Double, bLon: Double, max: Int = 10): List<List<Leg>> {
        return j.legs.mapIndexed { li, leg ->
            val stops = net.varStops[leg.v]
            val boardS = stops[leg.from]
            val ownLine = net.varLine[leg.v]
            val ride = net.varDists[leg.v][leg.to] - net.varDists[leg.v][leg.from]
            val last = li == j.legs.size - 1
            val nextBoard = if (last) -1 else net.varStops[j.legs[li + 1].v][j.legs[li + 1].from]
            val tLat = if (last) bLat else net.stopLat[nextBoard]
            val tLon = if (last) bLon else net.stopLon[nextBoard]
            val reach = if (last) maxOf(500.0, j.endDist + Network.TRANSFER) else Network.TRANSFER
            // the last leg's parallels also end where it does (a walk-the-rest journey's circle is kilometres wide)
            val ownEnd = stops[leg.to]
            val best = HashMap<Int, Pair<Leg, Int>>() // line → (leg, ride)
            net.within(net.stopLat[boardS], net.stopLon[boardS], PARALLEL_BOARD) { q, _ ->
                val sv = net.serves[q]
                var i = 0
                while (i < sv.size) {
                    val v = sv[i]; val pos = sv[i + 1]
                    i += 2
                    val line = net.varLine[v]
                    if (line == ownLine) continue
                    val vs = net.varStops[v]; val vd = net.varDists[v]
                    var bestJ = -1; var bestD = Double.MAX_VALUE
                    for (x in pos + 1 until vs.size) {
                        val d = net.dist(vs[x], tLat, tLon)
                        if (d <= reach && d < bestD - 1 && (!last || net.dist(vs[x], net.stopLat[ownEnd], net.stopLon[ownEnd]) <= LAST_LEG_SPREAD)) { bestD = d; bestJ = x }
                    }
                    if (bestJ < 0) continue
                    val r = vd[bestJ] - vd[pos]
                    if (r > ride * 1.5 + 1500) continue
                    val cur = best[line]
                    if (cur == null || r < cur.second) best[line] = Leg(v, pos, bestJ) to r
                }
            }
            best.values.sortedBy { it.second }.take(max).map { it.first }
        }
    }

    /**
     * Drops the options another one already covers: same number of legs, and each of its lines is that option's line
     * or one of its parallels ([lines] gives, per leg, every line that can be taken). [sorted] is best first; the
     * first of each such group stays. Options with a pointless change (onto a line an earlier leg could already
     * be taken on) go too.
     */
    fun <T> stack(sorted: List<T>, own: (T) -> List<Int>, lines: (T) -> List<Set<Int>>): List<T> {
        val kept = ArrayList<T>()
        for (o in sorted) {
            val mine = own(o)
            // a change onto a line that was a parallel of the previous leg (ride 500T, change to 429A on the same road):
            // one could have boarded it in the first place and stayed on, so the option is the shorter one, already listed
            val ls0 = lines(o)
            // likewise a line ridden again after a change (429A › 14B › 429A)
            if ((1 until mine.size).any { i -> (0 until i).any { k -> mine[i] in ls0[k] } }) continue
            val covered = kept.any { a ->
                val ls = lines(a)
                ls.size == mine.size && mine.indices.all { mine[it] in ls[it] }
            }
            if (!covered) kept.add(o)
        }
        return kept
    }

    /** Keeps up to [max] labels per stop, at most one per line (the cheapest). */
    private fun keep(at: Array<MutableList<Label>?>, s: Int, lab: Label, max: Int) {
        val l = at[s] ?: ArrayList<Label>(2).also { at[s] = it }
        val same = l.indexOfFirst { it.line == lab.line }
        if (same >= 0) {
            if (l[same].cost <= lab.cost) return
            l.removeAt(same)
        }
        if (l.size >= max) {
            val worst = l.indices.maxBy { l[it].cost }
            if (l[worst].cost <= lab.cost) return
            l.removeAt(worst)
        }
        l.add(lab)
    }
}
