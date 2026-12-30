package app.plain.maps

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.BufferedReader
import java.io.File

/** The journey planner gives the same answers as the desktop app's (linux/PlainMaps/tests/transit_cases.py writes them). */
class TransitPlanTest {
    private fun ints(s: String) = if (s.isBlank()) IntArray(0) else s.trim().split(' ').let { l -> IntArray(l.size) { l[it].toInt() } }
    private fun doubles(s: String) = s.trim().split(' ').let { l -> DoubleArray(l.size) { l[it].toDouble() } }

    private fun journeys(l: List<TransitPlan.Trip>): List<Int> {
        val o = arrayListOf(l.size)
        for (j in l) {
            o += listOf(j.leave, j.arrive, j.walk, j.end, j.chance, j.score, j.legs.size)
            var t = j.leave
            for (x in j.legs) {
                o += listOf(x.pattern, x.i, x.j, t + x.walk, x.dep, x.arr, x.walk, x.every, x.wait, x.kind, x.sure, x.also.size) + x.also.flatMap { it.toList() }
                t = x.arr
            }
        }
        return o
    }

    private fun compare(r: BufferedReader): Int {
        var asked = 0
        while (true) {
            val la = doubles(r.readLine() ?: return asked); val lo = doubles(r.readLine())
            val hub = ints(r.readLine()).let { h -> ByteArray(h.size) { h[it].toByte() } }
            val l = List(7) { ints(r.readLine()) }
            val n = TransitNet(la, lo, hub, l[0], l[1], l[2], l[3], l[4], l[5], l[6])
            repeat(r.readLine().toInt()) {
                val s = r.readLine().split(' ')
                fun i(k: Int) = s[k].toInt()
                fun d(k: Int) = s[k].toDouble()
                val t = System.nanoTime()
                val q = n.plan(i(0), d(1), d(2), d(3), d(4), d(5), d(5), i(6), i(7) == 1, i(8), i(9), i(10), i(11))
                val want = r.readLine()
                asked++
                if (want == "none") assertNull(q)
                else {
                    assertNotNull(s.toString(), q)
                    val j = q!!.journeys(8)
                    if (la.size > 5000) println("  planned in ${(System.nanoTime() - t) / 1_000_000} ms: ${j.size} journeys")
                    assertEquals("question $asked", want, (listOf(q.t0, q.tmax, q.first, if (q.last < -100_000_000) -1 else q.last) + journeys(j)).joinToString(" "))
                    val b = ints(r.readLine()); var at = 0
                    val o = ArrayList<Int>()
                    for (x in j.take(3)) x.legs.forEachIndexed { k, y ->
                        val a = listOf(y.stop(y.i), k, x.legs.take(k).lastOrNull().let { p -> (p?.arr ?: x.leave) + y.walk } - 900, y.dep + 5400, y.pattern)
                        o += a; o += journeys(q.board(a[0], a[1], a[2], a[3], a[4]))
                    }
                    assertEquals("boards of $asked", b.joinToString(" "), o.joinToString(" "))
                }
            }
        }
    }

    @Test
    fun sameAsDesktop() {
        val asked = javaClass.getResourceAsStream("/transit_cases.txt")!!.bufferedReader().use { compare(it) }
        assertTrue(asked > 50)
    }

    /** TRANSIT_REAL = a file of transit_cases.py real FILE CITY. */
    @Test
    fun realCity() {
        val f = System.getenv("TRANSIT_REAL")?.let(::File)
        assumeTrue(f != null && f.isFile)
        println("asked: " + f!!.bufferedReader().use { compare(it) })
        val rows = File(f.path + ".rows")
        assumeTrue(rows.isFile)
        val stops = ArrayList<Journeys.StopRow>(); val variants = ArrayList<Journeys.VariantRow>(); val trips = IntList()
        rows.forEachLine { l ->
            val s = l.split('\t')
            when (s[0]) {
                "S" -> stops += Journeys.StopRow(s[1].toInt(), s[2], s[3].toDouble(), s[4].toDouble(), s[5].toInt())
                "V" -> variants += Journeys.VariantRow(s[1].toInt(), s[2].toInt(), s[3], s[4], s[5].toInt(), s[6].toInt(), ints(s[7]), ints(s[8]))
                else -> for (k in 1..4) trips.add(s[k].toInt())
            }
        }
        val t = System.nanoTime()
        val n = Journeys.Net(Journeys.Source(stops, variants, trips.toArray(), File(System.getenv("TRANSIT_TIMES")).readText()))
        println("network of ${n.patterns.size} patterns in ${(System.nanoTime() - t) / 1_000_000} ms")
        f.bufferedReader().use { r ->
            val la = doubles(r.readLine()); repeat(2) { r.readLine() }
            assertEquals(la.size, n.engine.ns)
            assertTrue(la.contentEquals(n.engine.la))
            for (a in listOf(n.engine.po, n.engine.ps, n.engine.pw, n.engine.pline, n.engine.pmode)) assertTrue(ints(r.readLine()).contentEquals(a))
        }
        // an answer with its forks, as the screens get it
        val a = Journeys.plan(n, 41.0370, 28.9850, 40.9905, 29.0230, 8 * 3600 + 1800, 2)!!
        for (j in a.journeys) {
            println("${Times.clock(j.leave)} ${Times.clock(j.arrive)} ${j.chance}% ${j.tags} ${j.key}")
            for (l in j.legs) println("    ${n.name[l.board]} ${Times.clock(l.dep)} missed: " + l.missed.joinToString { w -> "${Times.clock(w.dep)}→${Times.clock(w.arrive)} ${w.legs.joinToString("+") { it.p.title }}" })
        }
        // another way at the first stop, and every fork is there when it says
        val w = a.journeys.first().legs[0].missed.first()
        val o = Journeys.switch(n, a.journeys.first(), 0, w, 40.9905, 29.0230, 2)
        assertEquals(w.arrive, o.arrive)
        assertTrue(o.legs.any { it.missed.isNotEmpty() })
    }
}
