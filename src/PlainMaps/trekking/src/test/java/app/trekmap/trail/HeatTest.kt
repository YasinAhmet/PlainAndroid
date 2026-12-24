package app.trekmap.trail

import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.time.LocalDate

class HeatTest {
    @get:Rule val tmp = TemporaryFolder()
    private val noon = 1_766_570_400_000L // 2025-12-24 10:00 UTC
    private fun fix(t: Long, lat: Double = 41.0, lon: Double = 29.0, off: Int = 180, src: Char = Heat.SLOW) =
        Heat.Fix(t, lat, lon, 20f, src, 55.4, 1.25f, off)

    @Test fun rowRoundTrip() {
        val f = Heat.parse(fix(noon, 41.123456, -28.5, src = Heat.ROUTE).row())!!
        assertEquals(noon, f.t); assertEquals(41.123456, f.lat, 1e-9); assertEquals(-28.5, f.lon, 1e-9)
        assertEquals(20f, f.acc); assertEquals(Heat.ROUTE, f.src); assertEquals(180, f.offsetMin)
        val bare = Heat.Fix(noon, 1.0, 2.0, Float.NaN, Heat.SLOW, offsetMin = 0)
        assertTrue(Heat.parse(bare.row())!!.acc.isNaN())
    }

    @Test fun badRowsAreSkipped() {
        for (s in listOf("", Heat.HEADER, "1766570400,180,41.0", "x,180,41,29,,,,s", "1766570400,180,91,29,,,,s", "1766570400,180,41,NaN,,,,s", "1766570400,9999,41,29,,,,s"))
            assertNull(s, Heat.parse(s))
    }

    @Test fun dayIsTheLocalDate() {
        val lateUtc = noon + 12 * 3600_000 // 22:00 UTC = 01:00 next day in Turkey
        assertEquals(LocalDate.of(2025, 12, 25), fix(lateUtc).day)
        assertEquals(LocalDate.of(2025, 12, 24), fix(lateUtc, off = 0).day)
    }

    @Test fun savedPerDayAndReadByRangeInOrder() {
        val r = tmp.root; val d = 86_400_000L
        Heat.append(r, listOf(fix(noon + d), fix(noon + 60_000), fix(noon)))
        assertEquals(listOf("2025-12-24", "2025-12-25"), Heat.allDays(r).map { it.toString() })
        val one = Heat.read(r, LocalDate.of(2025, 12, 24), LocalDate.of(2025, 12, 24))
        assertEquals(listOf(noon, noon + 60_000), one.map { it.t })
        assertEquals(3, Heat.read(r, Span.ALL.start(LocalDate.now()), Span.ALL.end(LocalDate.now())).size)
    }

    @Test fun tornLastRowCostsOnlyItself() {
        val r = tmp.root
        Heat.append(r, listOf(fix(noon)))
        File(r, "days/2025-12-24.csv").appendText("17665704")
        Heat.append(r, listOf(fix(noon + 5000)))
        assertEquals(2, Heat.read(r, LocalDate.of(2025, 12, 24), LocalDate.of(2025, 12, 24)).size)
    }

    @Test fun twoWritersAtOnceLoseNothing() {
        val r = tmp.root
        val ts = (0 until 2).map { w -> Thread { repeat(300) { Heat.append(r, listOf(fix(noon + (w * 300 + it) * 1000L))) } } }
        ts.forEach { it.start() }; ts.forEach { it.join() }
        assertEquals(600, Heat.read(r, LocalDate.of(2025, 12, 24), LocalDate.of(2025, 12, 24)).size)
    }

    @Test fun exportImportAddsOnlyWhatIsMissing() {
        val a = tmp.newFolder(); val b = tmp.newFolder()
        Heat.append(a, List(10) { fix(noon + it * 86_400_000L) })
        val out = ByteArrayOutputStream(); Heat.export(a, out)
        Heat.append(b, listOf(fix(noon), fix(noon + 1000)))
        assertEquals(9, Heat.import(b, ByteArrayInputStream(out.toByteArray())))
        assertEquals(0, Heat.import(b, ByteArrayInputStream(out.toByteArray())))
        assertEquals(-1, Heat.import(b, ByteArrayInputStream("hello".toByteArray())))
    }

    @Test fun spans() {
        val d = LocalDate.of(2026, 12, 24) // a Thursday
        assertEquals(LocalDate.of(2026, 12, 21), Span.WEEK.start(d)); assertEquals(LocalDate.of(2026, 12, 27), Span.WEEK.end(d))
        assertEquals(LocalDate.of(2026, 12, 31), Span.MONTH.end(d))
        assertEquals(LocalDate.of(2026, 2, 1), Span.MONTH.step(LocalDate.of(2026, 1, 31), 1))
    }

    @Test fun paceRestsWhenStillAndWakesOnMovement() {
        val p = HeatPace()
        assertTrue(p.moved(41.0, 29.0, 20f)); assertFalse(p.shouldRest)
        repeat(3) { assertFalse(p.shouldRest); assertFalse(p.moved(41.0003, 29.0, 20f)) }
        assertTrue(p.shouldRest)
        p.wake(); assertFalse(p.shouldRest)
        assertFalse(p.moved(41.0, 29.0, 20f)); assertTrue(p.shouldRest) // only walked around the house
        p.wake(); assertTrue(p.moved(41.01, 29.0, 20f)); assertFalse(p.shouldRest)
        repeat(3) { p.missed() }; assertTrue(p.shouldRest) // no position at all: rest too
    }

    @Test fun routeMarkerGoesStale() {
        val r = tmp.root
        assertFalse(Heat.routeRunning(r, noon))
        Heat.markRoute(r, noon)
        assertTrue(Heat.routeRunning(r, noon + 3 * 60_000)); assertFalse(Heat.routeRunning(r, noon + 10 * 60_000))
        Heat.clearRoute(r); assertFalse(Heat.routeRunning(r, noon))
    }

    @Test fun routeIsThinned() {
        val t = RouteThinner()
        val kept = (0 until 1000).count { t.keep(41.0 + it * 1e-5, 29.0, noon + it * 1000L) } // 1.1 m steps, 1.1 km
        assertTrue("$kept", kept in 38..46)
    }
}
