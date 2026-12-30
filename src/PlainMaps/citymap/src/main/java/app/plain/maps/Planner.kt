package app.plain.maps

/**
 * Puts clock times on a journey the route finder found: leaving at a time, or arriving by one. Pure arithmetic. Seconds count from
 * midnight of the chosen day and may be negative (the evening before) or pass 86 400 (after midnight).
 */
object Planner {
    /** One line for a leg. [trips]: triples of days mask, start and duration ([Store.trips]); empty = nobody publishes its times. */
    class Ride(val trips: IntArray, val dists: IntArray, val from: Int, val to: Int, val mode: Int)

    /** [ride]: which of the leg's lines. [est]: no timetable, so the wait and the ride are typical values. */
    class Step(val ride: Int, val dep: Int, val arr: Int, val est: Boolean)

    class Result(val leave: Int, val arrive: Int, val steps: List<Step>) {
        val est get() = steps.any { it.est }
        val seconds get() = arrive - leave
    }

    /** The service days around the chosen one, as day bits. */
    class Days(val today: Int) {
        val yesterday = if (today == 1) 1 shl 6 else today shr 1
        val tomorrow = if (today == 1 shl 6) 1 else today shl 1
    }

    /** Typical speed (km/h, with stops) and wait (minutes) of a line without a timetable. */
    private fun kmh(mode: Int) = when (mode) { Mode.METRO -> 34; Mode.TRAM -> 18; Mode.CABLE -> 14; Mode.FERRY -> 20; Mode.TRAIN -> 42; Mode.DOLMUS -> 19; else -> 17 }
    private fun wait(mode: Int) = 60 * when (mode) { Mode.METRO -> 4; Mode.TRAM -> 5; Mode.CABLE -> 5; Mode.FERRY -> 15; Mode.TRAIN -> 8; Mode.DOLMUS -> 6; else -> 10 }

    /** Seconds on foot for a straight-line distance (4.8 km/h, streets about a third longer than the straight line). */
    fun walk(m: Double) = (m * 1.3 / 80.0 * 60).toInt()

    private fun rideSeconds(r: Ride) = ((r.dists[r.to] - r.dists[r.from]) / (kmh(r.mode) / 3.6)).toInt().coerceAtLeast(60)

    /** Every departure of [r] around the chosen day as (boarding, getting off), unsorted. */
    private inline fun each(r: Ride, d: Days, cb: (Int, Int) -> Unit) {
        val total = (r.dists.lastOrNull() ?: 0).coerceAtLeast(1).toDouble()
        val a = r.dists[r.from] / total; val b = r.dists[r.to] / total
        var i = 0
        while (i < r.trips.size) {
            val days = r.trips[i]; val start = r.trips[i + 1]; val dur = r.trips[i + 2]
            // a feed without durations gives 0: the ride still takes time
            val ride = maxOf(((b - a) * dur).toInt(), if (dur <= 0) rideSeconds(r) else 0)
            val dep = start + (dur * a).toInt()
            if (days and d.yesterday != 0) cb(dep - 86400, dep - 86400 + ride)
            if (days and d.today != 0) cb(dep, dep + ride)
            if (days and d.tomorrow != 0) cb(dep + 86400, dep + 86400 + ride)
            i += 3
        }
    }

    /** Leaving at [start]. [walks]: seconds on foot before each leg and after the last one. Null when a line has no trip left. */
    fun forward(legs: List<List<Ride>>, walks: IntArray, start: Int, d: Days): Result? {
        var t = start
        val out = ArrayList<Step>()
        legs.forEachIndexed { i, rides ->
            t += walks[i]
            var best: Step? = null
            rides.forEachIndexed { k, r ->
                if (r.trips.isEmpty()) {
                    val dep = t + wait(r.mode)
                    val s = Step(k, dep, dep + rideSeconds(r), true)
                    if (best == null || s.arr < best!!.arr) best = s
                } else each(r, d) { dep, arr -> if (dep >= t && (best == null || arr < best!!.arr)) best = Step(k, dep, arr, false) }
            }
            val s = best ?: return null
            out.add(s)
            t = s.arr
        }
        if (out.isEmpty()) return null
        // no waiting at the first stop for a line whose time is known
        val leave = maxOf(start, out[0].dep - walks[0] - if (out[0].est) wait(legs[0][out[0].ride].mode) else 0)
        return Result(leave, t + walks.last(), out)
    }

    /** Arriving by [target], leaving as late as possible. */
    fun backward(legs: List<List<Ride>>, walks: IntArray, target: Int, d: Days): Result? {
        var t = target - walks.last()
        val arrive = ArrayList<Step>()
        for (i in legs.indices.reversed()) {
            var best: Step? = null
            legs[i].forEachIndexed { k, r ->
                if (r.trips.isEmpty()) {
                    val s = Step(k, t - rideSeconds(r), t, true)
                    if (best == null || s.dep > best!!.dep) best = s
                } else each(r, d) { dep, arr -> if (arr <= t && (best == null || dep > best!!.dep)) best = Step(k, dep, arr, false) }
            }
            val s = best ?: return null
            arrive.add(0, s)
            t = s.dep - (if (s.est) wait(legs[i][s.ride].mode) else 0) - walks[i]
        }
        if (arrive.isEmpty()) return null
        // the first line has to be caught, not chased: a minute to spare
        return Result(t - if (arrive[0].est) 0 else 60, arrive.last().arr + walks.last(), arrive)
    }
}
