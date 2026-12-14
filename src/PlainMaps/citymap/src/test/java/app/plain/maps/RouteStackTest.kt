package app.plain.maps

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Parallel lines folded into one option, and the walk-the-rest fallback. */
class RouteStackTest {
    // stops along latitude 41, 0.01° of longitude ≈ 840 m
    //  0 start stop (29.000)   1 change stop (29.020)   2 change stop's neighbour, 60 m off (29.0207)
    //  3 destination stop (29.040)   4 stop past it (29.060)   5 lonely stop far away (29.500)
    private val lon = doubleArrayOf(29.000, 29.020, 29.0207, 29.040, 29.060, 29.500)

    private fun net(): Network {
        val stops = arrayOf(
            intArrayOf(0, 1),      // line 1: start → change stop
            intArrayOf(1, 3),      // line 2: change stop → destination
            intArrayOf(1, 3),      // line 3: same as 2
            intArrayOf(2, 3, 4),   // line 4: from the neighbour stop, through the destination
            intArrayOf(0, 3),      // line 5: direct (left out by changesOnly)
            intArrayOf(1, 4, 0),   // line 6: overshoots far (wrong way round) — never a parallel of the last leg
        )
        // metres along each line: the straight hops between its stops
        val dists = stops.map { s -> IntArray(s.size).also { d -> for (i in 1 until s.size) d[i] = d[i - 1] + (Math.abs(lon[s[i]] - lon[s[i - 1]]) * 84_000).toInt() } }.toTypedArray()
        return Network(
            IntArray(lon.size) { 100 + it }, DoubleArray(lon.size) { 41.0 }, lon,
            IntArray(stops.size) { 200 + it }, intArrayOf(1, 2, 3, 4, 5, 6), stops, dists,
        )
    }

    /** The network without the direct line 5, so the one-change options are the best. */
    private fun changesOnly(): Network {
        val n = net()
        val keep = intArrayOf(0, 1, 2, 3, 5)
        return Network(n.stopId, n.stopLat, n.stopLon, IntArray(keep.size) { n.varId[keep[it]] }, IntArray(keep.size) { n.varLine[keep[it]] },
            Array(keep.size) { n.varStops[keep[it]] }, Array(keep.size) { n.varDists[keep[it]] })
    }

    @Test
    fun parallelLinesStackIntoOneOption() {
        val n = changesOnly()
        val js = Router.find(n, 41.0, 29.000, 41.0, 29.040, k = 8)
        assertTrue("several one-change options", js.size >= 2)
        val first = js.first()
        val par = Router.parallels(n, first, 41.0, 29.040)
        assertEquals(2, par.size)
        val lastLines = par[1].map { n.varLine[it.v] }.toSet() + n.varLine[first.legs[1].v]
        // lines 2, 3 and 4 all go from (about) the change stop to the destination
        assertEquals(setOf(2, 3, 4), lastLines)
        assertFalse("a line through the far stop is not a parallel", 6 in lastLines)
        // folding: every option is covered by the first, so one is left
        val stacked = Router.stack(js, { j -> j.legs.map { n.varLine[it.v] } }, { j ->
            val p = Router.parallels(n, j, 41.0, 29.040)
            j.legs.mapIndexed { i, l -> (p[i].map { n.varLine[it.v] } + n.varLine[l.v]).toSet() }
        })
        assertEquals(1, stacked.size)
    }

    @Test
    fun stackKeepsDifferentShapes() {
        // options with different leg counts or lines outside the stack stay apart
        val a = listOf(1, 2); val b = listOf(1, 3); val c = listOf(7)
        val stacks = mapOf(a to listOf(setOf(1), setOf(2, 3)), b to listOf(setOf(1), setOf(3)), c to listOf(setOf(7)))
        assertEquals(listOf(a, c), Router.stack(listOf(a, b, c), { it }, { stacks[it]!! }))
        assertEquals(listOf(b, a, c), Router.stack(listOf(b, a, c), { it }, { stacks[it]!! }))
        // changing onto a parallel of the line one is on (8 runs alongside 1) is a pointless change: dropped
        val d = listOf(1, 8, 2)
        val withD = stacks + (d to listOf(setOf(1, 8), setOf(8), setOf(2)))
        assertEquals(listOf(a, c), Router.stack(listOf(a, d, c), { it }, { withD[it]!! }))
    }

    @Test
    fun fallbackRoutesToNearestStopThenWalk() {
        val n = changesOnly()
        // destination 2.5 km past the last stop on the corridor (29.090): nothing within 500 m
        assertTrue(Router.find(n, 41.0, 29.000, 41.0, 29.090).isEmpty())
        val f = Router.findAlways(n, 41.0, 29.000, 41.0, 29.090)
        assertTrue(f.widened)
        assertTrue(f.journeys.isNotEmpty())
        // it ends at stop 4 (29.060), the nearest one the lines reach, about 2.5 km short
        val best = f.journeys.first()
        val endStop = n.varStops[best.legs.last().v][best.legs.last().to]
        assertEquals(4, endStop)
        assertTrue(best.endDist in 2000..3000)
    }

    @Test
    fun fallbackFromFarStartAndNormalFirst() {
        val n = changesOnly()
        // a normal case is not widened
        val ok = Router.findAlways(n, 41.0, 29.000, 41.0, 29.040)
        assertFalse(ok.widened)
        assertTrue(ok.journeys.isNotEmpty())
        // a start 1.7 km from any stop walks to the nearest one first
        val far = Router.findAlways(n, 41.0, 28.980, 41.0, 29.040)
        assertTrue(far.widened)
        assertTrue(far.journeys.first().startDist in 1500..1900)
        // NaN and a network with no stops: nothing, without failing
        assertTrue(Router.findAlways(n, Double.NaN, 29.0, 41.0, 29.04).journeys.isEmpty())
        val empty = Network(IntArray(0), DoubleArray(0), DoubleArray(0), IntArray(0), IntArray(0), emptyArray(), emptyArray())
        assertTrue(Router.findAlways(empty, 41.0, 29.0, 41.0, 29.04).journeys.isEmpty())
    }

    @Test
    fun wideCircleSeesEveryStop() {
        val n = net()
        var count = 0
        n.within(41.0, 29.0, 1e7) { _, _ -> count++ }
        assertEquals(lon.size, count)
        var none = 0
        n.within(Double.NaN, 29.0, 1e7) { _, _ -> none++ }
        assertEquals(0, none)
    }
}
