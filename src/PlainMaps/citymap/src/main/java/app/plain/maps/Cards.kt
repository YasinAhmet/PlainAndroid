package app.plain.maps

import kotlin.math.min

/** A name on the map, drawn by [MapView] at one size at every zoom (names inside the tiles grew and shrank with them). */
class Label(val x: Double, val y: Double, val name: String, /** 1 city, 2 town/district, 3 neighbourhood, 4 quarter/village, 5+ smaller; [STATION]. */ val rank: Int, val pier: Boolean = false) {
    val shown get() = Style.shows(if (rank != STATION) "towns" else if (pier) "ferry" else "rail")

    companion object {
        const val STATION = 20

        /** From which zoom a name may show. */
        fun from(rank: Int) = when (rank) { 1 -> 9.5; 2 -> 9.5; 3 -> 12.5; 4 -> 13.0; STATION -> 13.5; else -> 14.0 }
        /** Until which: names of large areas say nothing when only a few streets are on the screen. */
        fun until(rank: Int) = when (rank) { 1 -> 11.0; 2 -> 13.5; 3 -> 16.0; STATION -> 21.0; else -> 17.0 }

        /** The order names get their room in: stations come before neighbourhoods. */
        private fun order(rank: Int) = when (rank) { 1 -> 0; 2 -> 1; STATION -> 2; else -> rank }

        /**
         * The names to show around zoom [z] (indices into [all]) on a map [world] pixels wide: the more important ones first, each with
         * free room around it. The whole city is laid out at once, so names don't come and go while panning.
         */
        fun choose(all: List<Label>, z: Double, world: Double, density: Float, width: (Label) -> Float): IntArray {
            val boxes = ArrayList<FloatArray>()
            val out = ArrayList<Int>()
            val x0 = all.minOfOrNull { it.x } ?: 0.0; val y0 = all.minOfOrNull { it.y } ?: 0.0
            val said = HashMap<String, MutableList<FloatArray>>()
            for (i in all.indices.filter { all[it].shown && z >= from(all[it].rank) && z <= until(all[it].rank) }.sortedBy { order(all[it].rank) }) {
                val l = all[i]
                val x = ((l.x - x0) * world).toFloat(); val y = ((l.y - y0) * world).toFloat()
                // the same name again next to it (two platforms, a station and its quarter)
                val same = said.getOrPut(l.name) { ArrayList(1) }
                if (same.any { kotlin.math.abs(it[0] - x) < 150 * density && kotlin.math.abs(it[1] - y) < 150 * density }) continue
                val w = width(l)
                val padX = (if (l.rank == STATION) 5 else 12) * density; val padY = (if (l.rank == STATION) 4 else 11) * density
                val left = if (l.rank == STATION) x + 7 * density else x - w / 2
                val b = floatArrayOf(left - padX, y - 6 * density - padY, left + w + padX, y + 6 * density + padY)
                if (boxes.any { b[0] < it[2] && b[2] > it[0] && b[1] < it[3] && b[3] > it[1] }) continue
                boxes.add(b); same.add(floatArrayOf(x, y)); out.add(i)
            }
            return out.toIntArray()
        }
    }
}

/** An icon on the map that can be tapped: one of the user's places, a fishing spot or a camera. */
class Mark(val x: Double, val y: Double, val glyph: String, val color: Int, val label: String?, val tag: Any, val kind: Int) {
    companion object { const val PLACE = 0; const val FISH = 1; const val CAMERA = 2 }
}

/** A city's rectangle of the map. The cards lie in rows on one board, not where the cities really are. */
class Card(val id: String, val title: String, rect: DoubleArray) {
    /** x0, y0, x1, y1 in normalised mercator: the city's real place in the world. */
    var rect = rect
    /** The board's left top corner of the card. */
    var bx = 0.0
    var by = 0.0
    /** Has offline data. */
    var ready = false
    /** Small print next to the name ("syncing 40 %"). */
    var status = ""
    var marks: List<Mark> = emptyList()
    var labels: List<Label> = emptyList()
        set(v) { field = v; chosen.clear() }
    /** Zoom in half steps → the names shown. */
    val chosen = HashMap<Int, IntArray>()

    val w get() = rect[2] - rect[0]
    val h get() = rect[3] - rect[1]
    /** Board = real + this. */
    val ox get() = bx - rect[0]
    val oy get() = by - rect[1]

    fun holds(x: Double, y: Double) = x >= rect[0] && x <= rect[2] && y >= rect[1] && y <= rect[3]
}

object Board {
    /** Between two cards of a row, and between rows (room for the name). In normalised units; 0.001 is 0.36° of longitude. */
    const val GAP_X = 0.0004
    const val GAP_Y = 0.0010

    /**
     * Lays the cards out in rows, in their order, so that all of them show as large as possible in an area with this [aspect]
     * (width / height). Returns the board's size.
     */
    fun layout(cards: List<Card>, aspect: Double): DoubleArray {
        if (cards.isEmpty()) return doubleArrayOf(1e-3, 1e-3)
        fun rows(mask: Int): List<List<Card>> {
            val out = ArrayList<ArrayList<Card>>()
            cards.forEachIndexed { i, c -> if (i == 0 || mask shr (i - 1) and 1 == 1) out.add(arrayListOf(c)) else out.last().add(c) }
            return out
        }
        fun size(r: List<List<Card>>) = doubleArrayOf(r.maxOf { l -> l.sumOf { it.w } + GAP_X * (l.size - 1) }, r.sumOf { l -> l.maxOf { it.h } + GAP_Y })
        val best = (0 until (1 shl (cards.size - 1))).map { rows(it) }.maxBy { r -> val s = size(r); min(aspect / s[0], 1 / s[1]) }
        val total = size(best)
        var y = 0.0
        for (r in best) {
            y += GAP_Y
            var x = (total[0] - r.sumOf { it.w } - GAP_X * (r.size - 1)) / 2
            for (c in r) { c.bx = x; c.by = y; x += c.w + GAP_X }
            y += r.maxOf { it.h }
        }
        return total
    }
}
