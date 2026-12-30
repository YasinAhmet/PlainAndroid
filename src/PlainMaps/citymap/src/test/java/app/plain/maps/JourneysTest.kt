package app.plain.maps

import org.junit.Assert.*
import org.junit.Test

/** Journeys on small made-up networks (the engine itself: [TransitPlanTest]), and the drawing of a ride. */
class JourneysTest {
    private val h = 3600
    private val stops = listOf(Journeys.StopRow(1, "A", 41.0, 29.0, 0), Journeys.StopRow(2, "Change", 41.0, 29.05, 0), Journeys.StopRow(3, "B", 41.0, 29.1, 0))
    private fun line(id: Int, vararg st: Int, mode: Int = Mode.BUS) = Journeys.VariantRow(id, id, "$id", "$id", mode, 0, st, IntArray(st.size) { 4200 * it })
    private fun trips(v: Int, from: Int, to: Int, every: Int, days: Int = 31, dur: Int = 600) = (from until to step every).flatMap { listOf(v, days, it, dur) }
    private fun net(v: List<Journeys.VariantRow>, t: List<Int>, s: List<Journeys.StopRow> = stops) = Journeys.Net(Journeys.Source(s, v, t.toIntArray(), null))
    /** Line 1 on the hour and half hour, line 2 a quarter past and to: weekdays from 7 to 22. */
    private val two = net(listOf(line(1, 1, 2), line(2, 2, 3)), trips(1, 7 * h, 22 * h, 1800) + trips(2, 7 * h + 900, 22 * h, 1800))
    private fun ask(n: Journeys.Net, t: Int, day: Int = 1, arrive: Boolean = false, modes: Int = Journeys.ALL_MODES) = Journeys.plan(n, 41.0, 29.0, 41.0, 29.1, t, day, arrive, modes)?.journeys.orEmpty()

    @Test fun leaveAt() {
        val j = ask(two, 8 * h + 300)[0]
        assertEquals(listOf("1", 8 * h + 1800, 8 * h + 2400, "2", 8 * h + 2700, 8 * h + 3300), j.legs.flatMap { listOf(it.p.title, it.dep, it.arr) })
        assertTrue(j.sure); assertEquals("1>2", j.key); assertTrue(j.matches("1>2")); assertFalse(j.matches("2>1"))
        assertTrue(ask(two, 9 * h, day = 5).isEmpty()) // nothing on a Saturday, and nothing before Monday
    }

    @Test fun arriveBy() {
        fun ways(t: Int) = ask(two, t, arrive = true).map { it.leave to it.arrive }
        // the one with time for a missed change first, then the last one that is there in time
        assertEquals(listOf(8 * h to 8 * h + 1500, 8 * h + 1800 to 8 * h + 3300), ways(9 * h))
        assertEquals(listOf(7 * h + 1800 to 7 * h + 3300, 8 * h to 8 * h + 1500), ways(8 * h + 54 * 60)) // a minute too early for that one
        assertTrue(ask(two, 7 * h + 300, day = 0, arrive = true).isEmpty())
    }

    @Test fun forks() {
        val j = ask(two, 8 * h + 300)[0]
        assertEquals(listOf(9 * h, 9 * h + 900), j.legs.map { it.missed[0].dep })
        assertEquals(9 * h + 1500, j.late); assertEquals(2, j.risk)
        val first = j.legs[0]
        assertSame(first.ways.first { it.dep == first.dep }, first.best(first.dep))      // in time for the plan
        assertEquals(9 * h, first.best(first.dep + 1)!!.dep)                              // a second late
        val x = Journeys.switch(two, j, 1, j.legs[1].missed[0], 41.0, 29.1, 1)
        assertEquals(listOf(8 * h + 1800, 9 * h + 900), x.legs.map { it.dep }); assertEquals(8 * h + 2400, x.legs[1].at); assertEquals(j.leave, x.leave); assertEquals(9 * h + 1500, x.arrive)
        assertEquals(9 * h + 2700, x.legs[1].missed[0].dep)
    }

    @Test fun lastOnes() {
        val j = ask(two, 21 * h + 1200)[0]
        assertEquals(listOf(21 * h + 1800, 21 * h + 2700), j.legs.map { it.dep })
        assertTrue(j.legs.all { it.last }); assertTrue(j.legs.all { l -> l.missed.all { it.dep >= 31 * h } })
    }

    @Test fun midnight() { // 23:00 … 00:30 of the evening's service
        val n = net(listOf(line(1, 1, 3)), trips(1, 23 * h, 25 * h, 1800, 127, 2400))
        assertEquals(0, ask(n, h, arrive = true).maxOf { it.legs[0].dep }) // last evening's 24:00
        assertEquals(24 * h + 2400, ask(n, 23 * h + 2400)[0].arrive)
    }

    @Test fun withoutTimes() {
        val n = net(listOf(line(1, 1, 3, mode = Mode.DOLMUS)), emptyList())
        val j = ask(n, 9 * h)[0]
        assertTrue(j.guessed); assertFalse(j.sure); assertTrue(j.arrive in 9 * h + 600..9 * h + 3600)
        assertTrue(ask(n, 9 * h, modes = Journeys.ALL_MODES and (1 shl Mode.DOLMUS).inv()).isEmpty())
    }

    @Test fun nowhere() {
        assertNull(Journeys.plan(two, Double.NaN, 29.0, 41.0, 29.1, 9 * h, 1))
        assertNull(Journeys.plan(two, 38.0, 27.0, 41.0, 29.1, 9 * h, 1)?.takeIf { it.journeys.isNotEmpty() })
        assertNull(Journeys.plan(net(emptyList(), emptyList(), emptyList()), 41.0, 29.0, 41.0, 29.1, 9 * h, 1))
    }

    @Test fun drawing() {
        val at = doubleArrayOf(29.01, 41.0, 29.03, 41.0)
        // in two pieces, the second one backwards: joined, and cut at the stops
        val parts = listOf(doubleArrayOf(29.0, 41.0, 29.01, 41.0, 29.02, 41.0), doubleArrayOf(29.04, 41.0, 29.03, 41.0, 29.025, 41.001, 29.02, 41.0))
        assertArrayEquals(doubleArrayOf(29.01, 41.0, 29.02, 41.0, 29.025, 41.001, 29.03, 41.0), LineShape.cut(parts, at)[0], 0.0)
        assertArrayEquals(doubleArrayOf(29.03, 41.0, 29.025, 41.001, 29.02, 41.0, 29.01, 41.0), LineShape.cut(parts, doubleArrayOf(29.03, 41.0, 29.01, 41.0))[0], 0.0)
        // a ring is gone round past its start
        val ring = doubleArrayOf(29.0, 41.0, 29.01, 41.0, 29.01, 41.01, 29.0, 41.01, 29.0, 41.0)
        assertArrayEquals(doubleArrayOf(29.0, 41.01, 29.0, 41.0, 29.01, 41.0), LineShape.cut(listOf(ring), doubleArrayOf(29.0, 41.01, 29.01, 41.0))[0], 0.0)
        assertSame(at, LineShape.cut(emptyList(), at)[0]) // not drawn: straight
    }
}
