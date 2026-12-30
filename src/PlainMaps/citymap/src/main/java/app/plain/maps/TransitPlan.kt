package app.plain.maps

import java.util.Arrays
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.sqrt

/*
 * The journey planner: public transport by the clock, with what to do when a ride is missed or one is early. How it works is written at
 * the top of the desktop app's linux/PlainMaps/plainmaps/transit.c; this is the same in Kotlin and must give the same answers
 * (TransitPlanTest compares them). Only whole numbers. Times are seconds from midnight of the day asked for.
 */

private const val INF = 1_000_000_000
private const val DAY = 86400
private const val ROUNDS = 5
private const val NEAR_M = 250
private const val HUB_M = 400
private const val CHANGE = 240
private const val SOON = 600
private const val LOST = 5400

/** How late vehicles are, in seconds, by mode: the 10, 30, 50, 70 and 90 % points. Assumed from general experience, not measured. */
private val LATE = arrayOf(intArrayOf(-60, 0, 60, 150, 330), intArrayOf(0, 0, 15, 45, 120), intArrayOf(0, 0, 20, 60, 150), intArrayOf(0, 0, 10, 30, 90), intArrayOf(0, 30, 60, 120, 300), intArrayOf(0, 0, 20, 60, 180), intArrayOf(-30, 0, 30, 90, 180), intArrayOf(-60, 0, 60, 150, 300))
/** And in thousandths of the time since the first stop. */
private val DRAG = arrayOf(intArrayOf(-30, 0, 30, 70, 140), intArrayOf(0, 0, 0, 5, 20), intArrayOf(0, 0, 10, 20, 50), intArrayOf(0, 0, 0, 0, 0), intArrayOf(0, 0, 10, 20, 40), intArrayOf(0, 0, 0, 10, 30), intArrayOf(0, 0, 20, 50, 100), intArrayOf(-30, 0, 30, 70, 140))

private fun walk(m: Double) = (m * 0.975).toInt()

/**
 * The lines. Patterns' stops are ps[po(p) until po(p+1)] with pw: how far along in time. [trips]: 4 numbers each (pattern, days, start,
 * duration); [bands]: 7 (pattern, days, from, to, headway, duration, kind), both by pattern.
 */
class TransitNet(
    val la: DoubleArray, val lo: DoubleArray, private val hub: ByteArray,
    val po: IntArray, val ps: IntArray, val pw: IntArray, val pline: IntArray, val pmode: IntArray, trips: IntArray, bands: IntArray,
) {
    val ns = la.size
    val np = pmode.size
    private val nt = trips.size / 4
    private val nb = bands.size / 7
    private val kl = DoubleArray(ns) { 111320.0 * cos(la[it] * 0.017453292519943295) }

    /** Stop → stops in walking reach, seconds. */
    val xo = IntArray(ns + 1)
    val xs: IntArray
    val xw: IntArray

    /** Stop → patterns through it, position. */
    val so = IntArray(ns + 2)
    val sp = IntArray(ps.size)
    val si = IntArray(ps.size)

    private val to = IntArray(np + 1)
    private val bo = IntArray(np + 1)
    private val trip = IntArray(nt * 3)
    private val band = IntArray(nb * 6)

    fun metres(i: Int, a: Double, o: Double): Double {
        val y = (la[i] - a) * 111320.0; val x = (lo[i] - o) * kl[i]
        return sqrt(x * x + y * y)
    }

    init {
        for (s in ps) if (s + 2 <= ns) so[s + 2]++ // the last stop's end is all
        for (i in 2..ns) so[i] += so[i - 1]
        for (p in 0 until np) for (i in po[p] until po[p + 1]) { val a = so[ps[i] + 1]++; sp[a] = p; si[a] = i - po[p] }
        for (i in 0 until nt) { to[trips[4 * i] + 1]++; System.arraycopy(trips, 4 * i + 1, trip, 3 * i, 3) }
        for (i in 0 until nb) { bo[bands[7 * i] + 1]++; System.arraycopy(bands, 7 * i + 1, band, 6 * i, 6) }
        for (p in 0 until np) { to[p + 1] += to[p]; bo[p + 1] += bo[p] }

        // stops in walking reach, by a grid
        val narrow = kl.minOrNull() ?: 111320.0
        fun cy(i: Int) = floor(la[i] * 111320.0 / HUB_M).toInt()
        fun cx(i: Int) = floor(lo[i] * narrow / HUB_M).toInt()
        fun key(y: Int, x: Int) = (y.toLong() shl 32) + x
        val cells = LongArray(ns) { key(cy(it), cx(it)) }
        // by cell, then by number: the cell's rank and the stop in one number
        val ranks = cells.copyOf().also { it.sort() }
        val order = LongArray(ns) { (Arrays.binarySearch(ranks, cells[it]).let { r -> var k = r; while (k > 0 && ranks[k - 1] == ranks[r]) k--; k }.toLong() shl 32) or it.toLong() }.also { it.sort() }
        val tos = IntList(ns * 8 + 16); val secs = IntList(ns * 8 + 16)
        for (i in 0 until ns) {
            xo[i] = tos.size
            if (so[i + 1] == so[i]) continue
            val y0 = cy(i); val x0 = cx(i)
            for (y in y0 - 1..y0 + 1) {
                var a = 0; var b = ns
                val want = key(y, x0 - 1); val end = key(y, x0 + 1)
                while (a < b) { val h = (a + b) ushr 1; if (ranks[h] < want) a = h + 1 else b = h }
                while (a < ns && ranks[a] <= end) {
                    val j = order[a++].toInt()
                    if (so[j + 1] == so[j]) continue
                    val d = metres(i, la[j], lo[j])
                    if (d > (if (hub[i] != 0.toByte() || hub[j] != 0.toByte()) HUB_M else NEAR_M)) continue
                    tos.add(j); secs.add(walk(d))
                }
            }
        }
        xo[ns] = tos.size
        xs = tos.toArray(); xw = secs.toArray()
    }

    /** The trips around one day, split into chains in which none overtakes: [cs] the first trip (or an even chain's start), [cn] how many. */
    class Chains(val day: Int, val pc: IntArray, val cp: IntArray, val cs: IntArray, val cn: IntArray, val wait: IntArray, val head: IntArray, val kind: IntArray,
        val step: IntArray, val dur: IntArray, val ts: IntArray, val te: IntArray) { val n get() = cp.size }

    private var chains: Chains? = null

    @Synchronized
    fun load(day: Int): Chains {
        chains?.let { if (it.day == day) return it }
        val pc = IntArray(np + 1)
        val cp = IntList(np * 2 + 16); val cs = IntList(np * 2 + 16); val cn = IntList(np * 2 + 16); val wait = IntList(np * 2 + 16); val head = IntList(np * 2 + 16)
        val kind = IntList(np * 2 + 16); val step = IntList(np * 2 + 16); val dur = IntList(np * 2 + 16)
        val ts = IntList(nt + 16); val te = IntList(nt + 16)
        var l = LongArray(64)
        for (p in 0 until np) {
            pc[p] = cp.size
            val a = to[p]; val b = to[p + 1]
            if ((b - a) * 3 > l.size) l = LongArray((b - a) * 6)
            var k = 0
            for (d in -1..1) for (i in a until b)
                if ((trip[3 * i] shr ((day + d + 7) % 7)) and 1 != 0) l[k++] = ((trip[3 * i + 1] + d * DAY + 4 * DAY).toLong() shl 32) or trip[3 * i + 2].toLong()
            Arrays.sort(l, 0, k)
            var u = 0
            for (i in 0 until k) if (i == 0 || l[i] != l[i - 1]) l[u++] = l[i]
            val ends = ArrayList<IntArray>(2) // of each chain: the last end; how many
            val of = IntArray(u)
            for (i in 0 until u) {
                val end = (l[i] ushr 32).toInt() + l[i].toInt()
                var c = 0
                while (c < ends.size && ends[c][0] > end) c++
                if (c == ends.size) ends.add(IntArray(2))
                ends[c][0] = end; ends[c][1]++; of[i] = c
            }
            for (c in ends.indices) {
                cp.add(p); cs.add(ts.size); cn.add(ends[c][1]); wait.add(0); head.add(0); kind.add(0); step.add(0); dur.add(ends[c][0])
                for (i in 0 until u) if (of[i] == c) { val s = (l[i] ushr 32).toInt() - 4 * DAY; ts.add(s); te.add(s + l[i].toInt()) }
            }
            for (d in -1..1) for (i in bo[p] until bo[p + 1]) {
                val q = 6 * i
                if ((band[q] shr ((day + d + 7) % 7)) and 1 == 0 || band[q + 2] <= band[q + 1] || band[q + 3] <= 0) continue
                val st = maxOf(60, (band[q + 3] / 4 + 30) / 60 * 60)
                cp.add(p); cs.add(band[q + 1] + d * DAY); cn.add((band[q + 2] - band[q + 1] + st - 1) / st); wait.add(maxOf(0, (band[q + 3] - st) / 2))
                head.add(band[q + 3]); kind.add(band[q + 5]); step.add(st); dur.add(band[q + 4])
            }
        }
        pc[np] = cp.size
        return Chains(day, pc, cp.toArray(), cs.toArray(), cn.toArray(), wait.toArray(), head.toArray(), kind.toArray(), step.toArray(), dur.toArray(), ts.toArray(), te.toArray()).also { chains = it }
    }

    /** Metres to the nearest stop with a line of these modes, or -1. */
    fun nearest(a: Double, o: Double, modes: Int): Int {
        var best = 1e12
        for (s in 0 until ns) {
            val d = metres(s, a, o)
            if (d >= best) continue
            for (x in so[s] until so[s + 1]) if ((modes shr pmode[sp[x]]) and 1 != 0) { best = d; break }
        }
        return if (best < 1e12) best.toInt() else -1
    }

    /**
     * From A (stops within [ra] metres) to B ([rb]), leaving at [t] or, with [arrive], being there by then; [tail]: seconds after which it
     * may still be there, for a plan that is only asked what happens when something goes wrong. Null when nothing goes.
     */
    fun plan(day: Int, aLa: Double, aLo: Double, bLa: Double, bLo: Double, ra: Double, rb: Double, t: Int, arrive: Boolean, tail: Int, rides: Int, modes: Int, margin: Int): TransitPlan? {
        val q = TransitPlan(this, load(day), rides.coerceIn(1, ROUNDS), modes, margin, arrive, around(aLa, aLo, ra), around(bLa, bLo, rb))
        return if (q.run(t, tail)) q else null
    }

    private fun around(a: Double, o: Double, r: Double) = IntArray(ns) { s -> if (so[s + 1] > so[s]) metres(s, a, o).let { if (it <= r) walk(it) else -1 } else -1 }
}

class TransitPlan(private val n: TransitNet, private val c: TransitNet.Chains, private val K: Int, private val modes: Int, private val margin: Int, private val arrive: Boolean,
    private val home: IntArray, private val goal: IntArray) {
    private val ns = n.ns
    private val ready = Array(K + 1) { IntArray(0) }
    private val until = Array(K + 1) { IntArray(ns) }
    private val drop = Array(K + 1) { IntArray(ns) }
    var t0 = 0; private set
    var tmax = 0; private set
    /** The earliest one can be there; the latest one can leave before the night ends, -[INF] when nothing goes. */
    var first = 0; private set
    var last = 0; private set
    private val from = IntArray(c.n)
    private val count = IntArray(c.n)
    private val eo = IntArray(c.n + 1)
    private var ne = 0
    private var worth = IntArray(0)
    private var off = ShortArray(0)
    /** For every stop what is worth waiting for: 4 numbers each (be there by, worth, event, rides left), sorted. */
    private val stairs = Array(K + 1) { arrayOfNulls<IntArray>(ns) }
    private val change = Array(K + 1) { arrayOfNulls<IntArray>(ns) }

    // ---- a trip's times
    private fun begins(h: Int, r: Int) = if (c.step[h] != 0) c.cs[h] + r * c.step[h] else c.ts[c.cs[h] + r]

    private fun at(h: Int, r: Int, j: Int): Int {
        val p = c.cp[h]; val o = n.po[p]; val all = n.pw[n.po[p + 1] - 1]
        val b: Int; val span: Int
        if (c.step[h] != 0) { b = c.cs[h] + r * c.step[h]; span = c.dur[h] } else { b = c.ts[c.cs[h] + r]; span = c.te[c.cs[h] + r] - b }
        return b + if (all > 0) (span.toLong() * n.pw[o + j] / all).toInt() else 0
    }

    /** The first trip that is at stop [j] at [t] or later. */
    private fun from(h: Int, j: Int, t: Int): Int {
        var a = 0; var b = c.cn[h]
        while (a < b) { val m = (a + b) ushr 1; if (at(h, m, j) < t) a = m + 1 else b = m }
        return a
    }

    private fun runs(p: Int) = (modes shr n.pmode[p]) and 1 != 0

    // ---- the two waves
    private fun rideOn(was: IntArray, fresh: BooleanArray): IntArray {
        val use = BooleanArray(n.np)
        val got = IntArray(ns) { INF }
        for (s in 0 until ns) if (fresh[s]) for (x in n.so[s] until n.so[s + 1]) use[n.sp[x]] = true
        for (p in 0 until n.np) {
            if (!use[p] || !runs(p)) continue
            val o = n.po[p]; val len = n.po[p + 1] - o
            for (h in c.pc[p] until c.pc[p + 1]) {
                var r = c.cn[h]
                for (j in 0 until len) {
                    val t = if (r < c.cn[h]) at(h, r, j) else INF
                    val s = n.ps[o + j]
                    if (t < got[s]) got[s] = t
                    if (was[s] < INF && j < len - 1 && was[s] + c.wait[h] <= t) {
                        val x = from(h, j, was[s] + c.wait[h])
                        if (x < r) r = x
                    }
                }
            }
        }
        val now = was.copyOf()
        fresh.fill(false)
        for (s in 0 until ns) {
            if (got[s] >= INF) continue
            if (goal[s] >= 0 && got[s] + goal[s] < first) first = got[s] + goal[s]
            if (got[s] > first + 3 * 3600) continue
            for (x in n.xo[s] until n.xo[s + 1]) {
                val t = got[s] + n.xw[x] + margin
                if (t < now[n.xs[x]]) { now[n.xs[x]] = t; fresh[n.xs[x]] = true }
            }
        }
        return now
    }

    private fun rideBack(drop: IntArray, until: IntArray, next: IntArray) {
        val use = BooleanArray(n.np)
        for (s in 0 until ns) if (drop[s] > -INF) for (x in n.so[s] until n.so[s + 1]) use[n.sp[x]] = true
        for (p in 0 until n.np) {
            if (!use[p] || !runs(p)) continue
            val o = n.po[p]; val len = n.po[p + 1] - o
            for (h in c.pc[p] until c.pc[p + 1]) {
                var r = -1
                for (j in len - 1 downTo 0) {
                    val s = n.ps[o + j]
                    if (r >= 0) { val t = at(h, r, j) - c.wait[h]; if (t > until[s]) until[s] = t }
                    if (drop[s] > -INF && j > 0) { val x = from(h, j, drop[s] + 1) - 1; if (x > r) r = x }
                }
            }
        }
        System.arraycopy(drop, 0, next, 0, ns)
        for (s in 0 until ns) for (x in n.xo[s] until n.xo[s + 1]) {
            val u = until[n.xs[x]]
            if (u > -INF && u - n.xw[x] - margin > next[s]) next[s] = u - n.xw[x] - margin
        }
    }

    private fun forward(t: Int) {
        val fresh = BooleanArray(ns) { home[it] >= 0 }
        ready[0] = IntArray(ns) { if (home[it] >= 0) t + home[it] else INF }
        first = INF
        for (i in 1..K) ready[i] = rideOn(ready[i - 1], fresh)
    }

    private fun backward(t: Int): Int {
        for (s in 0 until ns) { drop[0][s] = if (goal[s] >= 0) t - goal[s] else -INF; until[0][s] = -INF }
        for (k in 1..K) { System.arraycopy(until[k - 1], 0, until[k], 0, ns); rideBack(drop[k - 1], until[k], drop[k]) }
        var leave = -INF
        for (s in 0 until ns) if (home[s] >= 0 && until[K][s] - home[s] > leave) leave = until[K][s] - home[s]
        return leave
    }

    fun run(t: Int, tail: Int): Boolean {
        last = backward(if (t < 4 * 3600) 4 * 3600 else DAY + 4 * 3600)
        if (arrive) {
            val leave = backward(t)
            if (leave <= -INF) return false
            tmax = t + tail; t0 = leave - ((t - leave) / 2).coerceIn(2700, 6000)
            if (tail > 0) backward(tmax)
            forward(t0)
        } else {
            t0 = t
            forward(t)
            if (first >= INF) return false
            val leave = backward(first)
            tmax = first + ((first - leave) / 2).coerceIn(2700, 6000)
            backward(tmax)
        }
        sweep()
        return true
    }

    // ---- the value sweep
    /** The first of the steps that can still be had at [t]: where it begins in the array, or -1. */
    private fun look(s: IntArray?, t: Int): Int {
        s ?: return -1
        var a = 0; var b = s.size / 4
        while (a < b) { val h = (a + b) ushr 1; if (s[4 * h] < t) a = h + 1 else b = h }
        return if (4 * a < s.size) 4 * a else -1
    }

    private var key = LongArray(1024)

    /** What is worth waiting for, out of the steps in [l]. */
    private fun stairsOf(l: IntList): IntArray? {
        val m = l.size / 4
        if (m == 0) return null
        if (key.size < m) key = LongArray(m * 2)
        for (i in 0 until m) key[i] = ((l[4 * i] + 4 * DAY).toLong() shl 32) or i.toLong()
        Arrays.sort(key, 0, m)
        var best = INF; var k = 0
        for (i in m - 1 downTo 0) { val x = key[i].toInt(); if (l[4 * x + 1] < best) { best = l[4 * x + 1]; key[m - 1 - k++] = key[i] } }
        val o = IntArray(4 * k)
        for (i in 0 until k) { val x = key[m - k + i].toInt(); for (y in 0..3) o[4 * i + y] = l[4 * x + y] }
        return o
    }

    private fun lateness(h: Int, ridden: Int, d: IntArray) {
        val m = n.pmode[c.cp[h]]
        for (i in 0..4) d[i] = LATE[m][i] + ridden * DRAG[m][i] / 1000 + (i - 2) * c.head[h] / 5
    }

    /** Getting off at [s] at [t] as planned, with [k] rides left: when one is expected at B. */
    private fun worthOff(k: Int, s: Int, t: Int, late: IntArray): Int {
        if (t > drop[k][s]) return INF
        val st = if (k > 0) change[k][s] else null
        val g = goal[s]
        var sum = 0
        for (i in 0..4) {
            val x = t + late[i]
            var v = if (g >= 0) x + 2 * g else INF
            val y = look(st, x)
            if (y >= 0 && st!![y + 1] < v) v = st[y + 1]
            if (v >= INF) v = maxOf(x, tmax) + LOST
            sum += v / 5
        }
        return sum
    }

    private fun sweep() {
        for (h in 0 until c.n) {
            val p = c.cp[h]; val o = n.po[p]; val len = n.po[p + 1] - o
            eo[h] = ne
            if (!runs(p)) continue
            var lo = INF; var hi = -1
            for (j in 0 until len - 1) {
                val a = ready[K - 1][n.ps[o + j]]; val b = until[K][n.ps[o + j]]
                if (a > b) continue
                val x = from(h, j, a + c.wait[h]); val y = from(h, j, b + c.wait[h] + 1) - 1
                if (x > y) continue
                if (x < lo) lo = x
                if (y > hi) hi = y
            }
            if (hi < lo) continue
            from[h] = lo; count[h] = hi - lo + 1; ne += count[h] * len
        }
        eo[c.n] = ne
        worth = IntArray(ne * K); off = ShortArray(ne * K)
        val l = IntList(4096)
        val late = IntArray(5)
        for (k in 1..K) {
            val w0 = (k - 1) * ne
            val rdy = ready[K - k]
            if (k > 1) for (s in 0 until ns) { // what a change at a stop is worth: the stairs of all stops around it, less the way there
                if (drop[k - 1][s] <= -INF || ready[K][s] >= INF) continue
                l.clear()
                for (x in n.xo[s] until n.xo[s + 1]) {
                    val f = stairs[k - 1][n.xs[x]] ?: continue
                    var i = 0
                    while (i < f.size) { l.add(f[i] - n.xw[x] - margin); l.add(f[i + 1] + CHANGE + n.xw[x]); l.add(f[i + 2]); l.add(f[i + 3]); i += 4 }
                }
                change[k - 1][s] = stairsOf(l)
            }
            for (h in 0 until c.n) {
                val p = c.cp[h]; val o = n.po[p]; val len = n.po[p + 1] - o
                for (i in 0 until count[h]) {
                    val r = from[h] + i; val b = begins(h, r); val w = w0 + eo[h] + i * len
                    var best = INF; var to = -1
                    for (j in len - 1 downTo 0) {
                        val t = at(h, r, j); val s = n.ps[o + j]
                        worth[w + j] = if (best < INF && j < len - 1 && rdy[s] <= t - c.wait[h]) best else INF
                        off[w + j] = to.toShort()
                        if (j > 0) {
                            lateness(h, t - b, late)
                            val v = worthOff(k - 1, s, t, late)
                            if (v < best) { best = v; to = j }
                        }
                    }
                }
            }
            for (s in 0 until ns) {
                if (rdy[s] > until[k][s]) continue
                l.clear()
                if (k > 1) stairs[k - 1][s]?.let { f -> for (v in f) l.add(v) }
                for (x in n.so[s] until n.so[s + 1]) {
                    val p = n.sp[x]; val j = n.si[x]; val len = n.po[p + 1] - n.po[p]
                    for (h in c.pc[p] until c.pc[p + 1]) for (i in 0 until count[h]) {
                        val e = eo[h] + i * len + j
                        if (worth[w0 + e] < INF) { l.add(at(h, from[h] + i, j) - c.wait[h]); l.add(worth[w0 + e]); l.add(e); l.add(k) }
                    }
                }
                stairs[k][s] = stairsOf(l)
            }
        }
    }

    // ---- journeys
    /** [walk]: seconds on foot to its stop; [e], [k]: the event it is boarded by, rides left then. */
    inner class Ride(val h: Int, val r: Int, val i: Int, val j: Int, val walk: Int, val e: Int, val k: Int) {
        val pattern get() = c.cp[h]
        val line get() = n.pline[pattern]
        val dep get() = at(h, r, i)
        val arr get() = at(h, r, j)
        /** "Every ten minutes": then half of that is waited. */
        val every get() = c.head[h]
        val wait get() = c.wait[h]
        val kind get() = c.kind[h]
        fun stop(x: Int) = n.ps[n.po[pattern] + x]
        /** How often of 100 times it is caught. */
        var sure = 100
        /** Lines that do the same: (pattern, from, to). */
        var also: List<IntArray> = emptyList()
    }

    inner class Trip {
        val legs = ArrayList<Ride>(ROUNDS)
        var worth = 0; var leave = 0; var arrive = 0; var walk = 0; var end = 0; var chance = 0; var score = 0
    }

    private fun ride(e: Int, k: Int, foot: Int): Ride {
        var a = 0; var b = c.n
        while (b - a > 1) { val h = (a + b) ushr 1; if (eo[h] <= e) a = h else b = h }
        val p = c.cp[a]; val len = n.po[p + 1] - n.po[p]
        return Ride(a, from[a] + (e - eo[a]) / len, (e - eo[a]) % len, off[(k - 1) * ne + e].toInt(), foot, e, k)
    }

    private fun follow(o: Trip, e0: Int, k0: Int, foot0: Int): Boolean {
        var e = e0; var k = k0; var foot = foot0
        while (o.legs.size < ROUNDS && k > 0) {
            val l = ride(e, k, foot)
            if (l.j <= l.i) return false
            o.legs.add(l)
            val s = l.stop(l.j); val t = l.arr; val g = goal[s]
            val st = if (k > 1) change[k - 1][s] else null
            val x = look(st, t)
            if (g >= 0 && (x < 0 || t + 2 * g <= st!![x + 1])) { o.end = g; return true }
            if (x < 0) return false
            val next = ride(st!![x + 2], st[x + 3], 0)
            val to = next.stop(next.i)
            foot = -1
            for (y in n.xo[s] until n.xo[s + 1]) if (n.xs[y] == to) foot = n.xw[y]
            e = st[x + 2]; k = st[x + 3]
        }
        return false
    }

    private fun often(late: IntArray, slack: Int): Int {
        if (slack < late[0]) return if (slack < late[0] - 60) 0 else 5
        for (i in 1..4) if (slack < late[i]) return 20 * i - 10 + 20 * (slack - late[i - 1]) / (late[i] - late[i - 1])
        val tail = late[4] + (late[4] - late[2]) + 60
        return if (slack >= tail) 100 else 90 + 10 * (slack - late[4]) / (tail - late[4])
    }

    private fun settle(o: Trip) {
        val a = o.legs.first(); val z = o.legs.last()
        o.leave = a.dep - a.wait - a.walk
        o.arrive = z.arr + o.end
        o.walk = o.end; o.chance = 100
        val late = IntArray(5)
        for ((i, y) in o.legs.withIndex()) {
            o.walk += y.walk
            if (i == 0) continue
            val x = o.legs[i - 1]; val t = x.arr
            lateness(x.h, t - begins(x.h, x.r), late)
            // until when something leaves there that is hardly worse: where the next one comes in a few minutes nothing is missed
            var still = y.dep - y.walk
            val w = worth[(y.k - 1) * ne + y.e] + CHANGE + y.walk + SOON
            val f = change[x.k - 1][x.stop(x.j)]
            if (f != null) {
                var b = f.size - 4
                while (b >= 0 && f[b] + margin > still) { if (f[b + 1] <= w) still = f[b] + margin; b -= 4 }
            }
            y.sure = often(late, still - t)
            o.chance = o.chance * y.sure / 100
        }
        o.score = if (arrive) o.worth - o.leave + (tmax - o.arrive) * 7 / 10 else o.worth - (o.leave - t0) * 3 / 10
    }

    private fun apart(a: Int, b: Int) = n.metres(a, n.la[b], n.lo[b])

    private fun sameLines(a: Trip, b: Trip) = a.legs.size == b.legs.size && a.legs.indices.all { a.legs[it].line == b.legs[it].line }

    private fun sameWay(a: Trip, b: Trip) = a.legs.size == b.legs.size && a.legs.indices.all {
        val x = a.legs[it]; val y = b.legs[it]
        apart(x.stop(x.i), y.stop(y.i)) <= 260 && apart(x.stop(x.j), y.stop(y.j)) <= 320
    }

    private fun silly(o: Trip): Boolean {
        for ((i, l) in o.legs.withIndex()) {
            for (k in 0 until i) if (l.line == o.legs[k].line) return true
            if (apart(l.stop(l.i), l.stop(l.j)) < 350) return true
        }
        return false
    }

    private fun covers(a: Trip, b: Trip): Boolean {
        var all = 0; var same = 0
        for (l in b.legs) { val t = l.arr - l.dep; all += t; if (a.legs.any { it.line == l.line }) same += t }
        if (same * 4 < all * 3) return false
        val later = if (arrive) a.leave - b.leave else b.arrive - a.arrive
        return later > -300 && b.legs.size >= a.legs.size && b.walk > a.walk - 300 && (b.chance < a.chance + 20 || later > 900)
    }

    private fun keep(bag: ArrayList<Trip>, o: Trip) {
        for (i in bag.indices) if (sameLines(bag[i], o)) { if (o.score < bag[i].score) bag[i] = o; return }
        bag.add(o)
    }

    private class Start(val score: Int, val e: Int, val k: Int, val walk: Int)

    private fun collect(): ArrayList<Trip> {
        val bag = ArrayList<Trip>()
        val l = ArrayList<Start>()
        for (s in 0 until ns) {
            if (home[s] < 0) continue
            for (x in n.so[s] until n.so[s + 1]) {
                val p = n.sp[x]; val j = n.si[x]; val len = n.po[p + 1] - n.po[p]
                for (k in 1..K) {
                    var bs = INF; var be = -1
                    for (h in c.pc[p] until c.pc[p + 1]) for (i in 0 until count[h]) {
                        val e = eo[h] + i * len + j
                        var v = worth[(k - 1) * ne + e]; val leave = at(h, from[h] + i, j) - c.wait[h] - home[s]
                        if (v >= INF || leave < t0 || (k > 1 && v == worth[(k - 2) * ne + e])) continue
                        v += home[s]
                        v = if (arrive) v - leave else v - (leave - t0) * 3 / 10
                        if (v < bs) { bs = v; be = e }
                    }
                    if (be >= 0) l.add(Start(bs, be, k, home[s]))
                }
            }
        }
        l.sortWith { a, b -> if (a.score != b.score) a.score.compareTo(b.score) else if (a.e != b.e) a.e.compareTo(b.e) else a.k - b.k }
        for (i in 0 until minOf(400, l.size)) {
            val b = l[i]
            val o = Trip()
            o.worth = worth[(b.k - 1) * ne + b.e] + b.walk
            if (!follow(o, b.e, b.k, b.walk) || silly(o)) continue
            settle(o)
            keep(bag, o)
        }
        // the best first rides of different lines: get off anywhere, go on with anything
        val seen = HashSet<Int>()
        for (b in l) {
            if (seen.size >= 24) break
            val f = ride(b.e, b.k, b.walk)
            val line = f.line
            if (line in seen || K < 2) continue
            seen.add(line)
            val p = f.pattern; val len = n.po[p + 1] - n.po[p]; val k = K - 1
            val bl = IntArray(12); val bv = IntArray(12); val be = IntArray(12); val bj = IntArray(12); val bw = IntArray(12)
            var nb = 0
            for (to in f.i + 1 until len) {
                val s = n.ps[n.po[p] + to]; val t = at(f.h, f.r, to)
                if (t > drop[k][s]) continue
                for (y in n.xo[s] until n.xo[s + 1]) {
                    val z = n.xs[y]; val tz = t + n.xw[y] + margin
                    for (x in n.so[z] until n.so[z + 1]) {
                        val p2 = n.sp[x]; val j2 = n.si[x]; val len2 = n.po[p2 + 1] - n.po[p2]; val line2 = n.pline[p2]
                        if (line2 == line) continue
                        for (h2 in c.pc[p2] until c.pc[p2 + 1]) {
                            if (count[h2] == 0) continue
                            val r2 = maxOf(0, from(h2, j2, tz + c.wait[h2]) - from[h2])
                            var u = r2
                            while (u < count[h2] && u < r2 + 2) {
                                val e = eo[h2] + u++ * len2 + j2
                                var v = worth[(k - 1) * ne + e]
                                if (v >= INF) continue
                                v += CHANGE + n.xw[y]
                                var w = 0
                                while (w < nb && bl[w] != line2) w++
                                if (w == nb && nb == 12) {
                                    for (g in 0 until nb) if (w == nb || bv[g] > bv[w]) w = g
                                    if (v >= bv[w]) continue
                                } else if (w == nb) { nb++; bv[w] = INF }
                                if (v < bv[w]) { bl[w] = line2; bv[w] = v; be[w] = e; bj[w] = to; bw[w] = n.xw[y] }
                            }
                        }
                    }
                }
            }
            for (w in 0 until nb) {
                val o = Trip()
                o.worth = bv[w] + b.walk
                o.legs.add(Ride(f.h, f.r, f.i, bj[w], b.walk, b.e, K))
                if (!follow(o, be[w], k, bw[w]) || silly(o)) continue
                settle(o)
                keep(bag, o)
            }
        }
        return bag
    }

    /** Up to [most] ways to go, best first. */
    fun journeys(most: Int): List<Trip> {
        val bag = collect()
        bag.sortWith { x, y ->
            if (x.score != y.score) x.score.compareTo(y.score) else if (x.legs.size != y.legs.size) x.legs.size - y.legs.size
            else x.legs.indices.firstOrNull { x.legs[it].h != y.legs[it].h }?.let { x.legs[it].h - y.legs[it].h } ?: 0
        }
        if (bag.isEmpty()) return bag
        val limit = bag[0].score + ((bag[0].arrive - bag[0].leave) * 45 / 100).coerceIn(1200, 3600)
        val head = ArrayList<Trip>()
        val part = HashMap<Trip, ArrayList<Trip>>() // the same way with other lines is one journey
        for (o in bag) {
            val h = head.firstOrNull { sameWay(it, o) }
            if (h != null) part.getValue(h).add(o)
            else if (o.score <= limit && head.none { covers(it, o) }) { head.add(o); part[o] = ArrayList() }
        }
        // the best ones, but the quickest, the one with the fewest changes, the least walking and the surest always
        fun best(f: (Trip) -> Int) = head.indices.minByOrNull { f(head[it]) } ?: -1
        val want = intArrayOf(best { if (arrive) -it.leave else it.arrive }, best { it.legs.size }, best { it.walk }, best { -it.chance })
        val out = ArrayList<Trip>()
        for (h in head.indices) {
            if (out.size >= most) break
            val left = want.filter { it >= h }.distinct().size
            if (h in want || out.size + left < most) out.add(head[h])
        }
        for (o in out) for ((i, l) in o.legs.withIndex()) {
            val lines = hashSetOf(l.line)
            l.also = part.getValue(o).map { it.legs[i] }.filter { lines.size < 16 && lines.add(it.line) }.map { intArrayOf(it.pattern, it.i, it.j) }
        }
        return out
    }

    private class Board(val dep: Int, val e: Int, val foot: Int, val o: TransitPlan.Trip)

    /**
     * Standing at stop [s] after [taken] rides: the departures around it between [t] and [until] that lead to B, by time. Left out is what
     * is no use: something that leaves no sooner is there no later with no more rides; but never a ride of pattern [line]'s line.
     */
    fun board(s: Int, taken: Int, t: Int, until: Int, line: Int): List<Trip> {
        val k = K - taken
        if (k <= 0 || s !in 0 until ns) return emptyList()
        val l = LinkedHashMap<Long, Board>() // by vehicle: from where the walk is shortest
        for (y in n.xo[s] until n.xo[s + 1]) {
            val z = n.xs[y]; val foot = n.xw[y]
            for (x in n.so[z] until n.so[z + 1]) {
                val p = n.sp[x]; val j = n.si[x]; val len = n.po[p + 1] - n.po[p]
                for (h in c.pc[p] until c.pc[p + 1]) {
                    var even = 0
                    for (i in 0 until count[h]) {
                        val e = eo[h] + i * len + j; val v = worth[(k - 1) * ne + e]; val dep = at(h, from[h] + i, j)
                        if (v >= INF || dep - c.wait[h] - foot < t || dep > until) continue
                        if (c.step[h] != 0 && even++ % 4 != 0) continue // one that comes every few minutes: about each of them once
                        val key = (h.toLong() shl 32) or (from[h] + i).toLong()
                        val old = l[key]
                        if (old != null && old.foot <= foot) continue
                        val o = Trip()
                        o.worth = v + foot
                        if (!follow(o, e, k, foot) || silly(o)) continue
                        settle(o)
                        l[key] = Board(dep, e, foot, o)
                    }
                }
            }
        }
        val b = l.values.sortedWith { x, y -> if (x.dep != y.dep) x.dep.compareTo(y.dep) else if (x.e != y.e) x.e.compareTo(y.e) else x.foot - y.foot }
        return b.filterIndexed { i, x ->
            x.o.legs[0].line == n.pline[line] || b.indices.none { m ->
                val y = b[m]
                m != i && y.dep >= x.dep && y.o.arrive <= x.o.arrive && y.o.legs.size <= x.o.legs.size &&
                    (m < i || y.dep > x.dep || y.o.arrive < x.o.arrive || y.o.legs.size < x.o.legs.size)
            }
        }.map { it.o }
    }
}
