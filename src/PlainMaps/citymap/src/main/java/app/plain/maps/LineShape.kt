package app.plain.maps

/** The piece of a drawn line between two of its stops (pure). Everything is flat lon, lat. The desktop app has the same in journeys.py. */
object LineShape {
    /** [stops]: from boarding to getting off. The stops joined when the drawing does not fit them. */
    fun cut(parts: List<DoubleArray>, stops: DoubleArray, whole: Boolean = true): List<DoubleArray> {
        val n = stops.size / 2
        if (n < 2) return emptyList()
        val aLo = stops[0]; val aLa = stops[1]; val bLo = stops[2 * n - 2]; val bLa = stops[2 * n - 1]
        var best: DoubleArray? = null; var off = Double.MAX_VALUE
        for (q in if (whole && parts.size > 1) join(parts) else parts) { // rail is drawn in pieces: what touches is joined
            var p = q
            val x = nearest(p, aLo, aLa, 0); var y = nearest(p, bLo, bLa, 0)
            if (y <= x && p.size >= 8 && p[0] == p[p.size - 2] && p[1] == p[p.size - 1]) { p = p + p.copyOfRange(2, p.size); y = nearest(p, bLo, bLa, x) } // a loop: on past its start
            if (x == y || p.size < 4) continue
            val d = Geo.dist(aLa, aLo, p[2 * x + 1], p[2 * x]) + Geo.dist(bLa, bLo, p[2 * y + 1], p[2 * y])
            if (d < off) { off = d; best = if (x < y) p.copyOfRange(2 * x, 2 * y + 2) else flipped(p.copyOfRange(2 * y, 2 * x + 2)) }
        }
        val b = best
        if (b == null || off > 800) return if (n > 2) (0 until n - 1).flatMap { cut(parts, stops.copyOfRange(2 * it, 2 * it + 4), false) } else listOf(stops) // drawn with gaps: stop by stop
        // a line that visits a street twice can give a far too long piece: the stops say how long it should be
        return listOf(if (length(b) < 2.2 * length(stops) + 1500) b else stops)
    }

    private fun length(p: DoubleArray): Double { var s = 0.0; for (i in 0 until p.size / 2 - 1) s += Geo.dist(p[2 * i + 1], p[2 * i], p[2 * i + 3], p[2 * i + 2]); return s }

    private fun flipped(p: DoubleArray) = DoubleArray(p.size) { p[p.size - 2 - (it / 2) * 2 + it % 2] }

    private fun nearest(p: DoubleArray, lo: Double, la: Double, from: Int): Int {
        var best = 0; var bd = Double.MAX_VALUE
        for (i in from until p.size / 2) {
            val dx = (p[2 * i] - lo) * 0.76; val dy = p[2 * i + 1] - la; val d = dx * dx + dy * dy
            if (d < bd) { bd = d; best = i }
        }
        return best
    }

    /** Pieces that share end points as one. */
    fun join(ways: List<DoubleArray>): List<DoubleArray> {
        val ws = ways.filter { it.size >= 4 }
        val ends = HashMap<Pair<Double, Double>, ArrayList<Int>>()
        fun first(w: DoubleArray) = w[0] to w[1]
        fun last(w: DoubleArray) = w[w.size - 2] to w[w.size - 1]
        ws.forEachIndexed { i, w -> ends.getOrPut(first(w)) { ArrayList(2) }.add(i); ends.getOrPut(last(w)) { ArrayList(2) }.add(i) }
        val used = BooleanArray(ws.size)
        val out = ArrayList<DoubleArray>()
        for (i in ws.indices) {
            if (used[i]) continue
            used[i] = true
            var line = ws[i]
            for (side in 0..1) { // on from its end, then, turned round, from its start
                val more = ArrayList<DoubleArray>().apply { add(line) }
                val start = first(line); var at = last(line)
                while (at != start) {
                    val k = ends[at]?.firstOrNull { !used[it] } ?: break
                    used[k] = true
                    val w = if (first(ws[k]) == at) ws[k] else flipped(ws[k])
                    more.add(w.copyOfRange(2, w.size)); at = last(w)
                }
                val all = DoubleArray(more.sumOf { it.size }); var o = 0
                for (w in more) { w.copyInto(all, o); o += w.size }
                line = flipped(all)
            }
            out.add(line)
        }
        return out
    }
}
