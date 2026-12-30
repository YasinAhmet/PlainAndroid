package app.plain.maps

import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.time.LocalDate

/** The advice by season, hour and weather, and reading the weather service's answers. */
class AdviceTest {
    private val shared = generateSequence(File("").absoluteFile) { it.parentFile }.map { File(it, "shared/maps") }.first { File(it, "fishing.json").exists() }
    private val f = Fishing(File(shared, "fishing.json").readText())
    private val d0 = LocalDate.of(2026, 11, 15)

    private fun point(w: Fishing.Water, wind: Float = 10f, gust: Float = 20f, rain: Float = 0f, code: Float = 2f, wave: Float? = null, cloud: Float = 30f, fall: Float = 0f): Weather.Data {
        fun all(x: Float) = FloatArray(168) { x }
        val s = Advice.sun(w.lat, w.lon, d0)
        return Weather.Data(0, listOf(Weather.Point(w.lat, w.lon, d0, all(12f), all(rain), all(cloud), all(wind), all(45f), all(gust), FloatArray(168) { 1015f - fall * it }, all(code), FloatArray(7) { s.first }, FloatArray(7) { s.second }, wave?.let { all(it) })))
    }

    @Test fun sunTimes() {
        val (r, s) = Advice.sun(41.0, 29.0, LocalDate.of(2026, 6, 21)); assertEquals(5.55f, r, .15f); assertEquals(20.65f, s, .15f)
        val (r2, s2) = Advice.sun(41.0, 29.0, LocalDate.of(2026, 12, 30)); assertEquals(8.47f, r2, .15f); assertEquals(17.75f, s2, .15f)
    }

    @Test fun hoursAndSeason() {
        val w = f.water("m_rumeli")!!
        val d = Advice.day(f, w, d0, null)!!
        assertTrue("${d.score}", d.score >= 70); assertNull(d.sky)
        val (rise, set) = Advice.sun(w.lat, w.lon, d0)
        assertTrue("${d.from}–${d.to}", d.from in (rise - 1).toInt()..(rise + 1).toInt() || d.to in (set - 1).toInt()..(set + 2).toInt()) // bluefish: dawn or dusk
        assertTrue(Advice.day(f, w, d0, null, 12)!!.from >= 12)     // what is past is not suggested
        assertNull(Advice.day(f, w, d0, null, 23))
        // carp: a summer fish; pike is closed in January, so it is never named then
        val s = f.water("sapanca")!!
        assertTrue(Advice.day(f, s, LocalDate.of(2026, 6, 25), null)!!.score > Advice.day(f, s, LocalDate.of(2027, 1, 10), null)!!.score + 20)
        assertTrue(Advice.day(f, s, LocalDate.of(2027, 1, 10), null)!!.fish.none { it.first.id == "turna" })
    }

    @Test fun weatherCounts() {
        val w = f.water("m_rumeli")!!
        val fine = Advice.day(f, w, d0, point(w))!!; assertNull(fine.danger); assertEquals(10, fine.sky!!.wind)
        assertTrue(Advice.day(f, w, d0, point(w, wind = 33f, gust = 50f))!!.score < fine.score - 20)
        assertTrue(Advice.day(f, w, d0, point(w, rain = 4f))!!.score < fine.score - 20)
        assertTrue(Advice.day(f, w, d0, point(w, fall = .4f))!!.score >= fine.score)
        for (bad in listOf(point(w, gust = 75f), point(w, code = 95f), point(w, wave = 2.6f))) { val d = Advice.day(f, w, d0, bad)!!; assertEquals(0, d.score); assertNotNull(d.danger) }
        // bass like a swell, mullet a calm
        val p = { x: Float -> point(w, wave = x).points[0] }
        assertTrue(Advice.weather(f.fish["levrek"]!!, p(.8f), 40) > Advice.weather(f.fish["levrek"]!!, p(.1f), 40))
        assertTrue(Advice.weather(f.fish["kefal"]!!, p(.8f), 40) < Advice.weather(f.fish["kefal"]!!, p(.1f), 40))
        // one stormy hour does not spoil the day, but is never inside the suggested hours
        val one = point(w); one.points[0].gust[fine.from + 1] = 80f
        val d = Advice.day(f, w, d0, one)!!; assertTrue(d.score > 0 && fine.from + 1 !in d.from until d.to && d.tips.isNotEmpty())
        // nothing is known a day after the forecast's end: by the season again
        assertNull(Advice.day(f, w, d0.plusDays(8), point(w))!!.sky)
    }

    @Test fun places() {
        val l = Advice.places(f, f.waters, d0, null, 41.0, 29.0)
        assertTrue(l.size > 50 && l.none { it.water.sea || it.water.id in setOf("eymir", "abant", "manyas", "gumuldur", "salda") })
        assertTrue(l[0].water.name, Geo.dist(41.0, 29.0, l[0].water.lat, l[0].water.lon) < 60_000)
        for (m in 1..12) for (x in Advice.places(f, f.waters, LocalDate.of(2027, m, 10), null, 41.0, 29.0)) {
            assertTrue(x.score in 0..100 && x.to - x.from in 2..3 && x.to <= 24 && x.fish.isNotEmpty())
            for ((y, _) in x.fish) assertFalse("${y.id} $m", Fishing.closedOn(Fishing.season(y, x.water.lat, x.water.lon), 10, m) || y.id == "balon" || y.id == "trakonya" || y.id == "gumus")
        }
        val p = Weather.places(f.waters); assertTrue("${p.size}", p.size in 30..60 && p.any { it.third } && p.any { !it.third })
    }

    /** The service's real answers from 30.12.2026, cut to two places and what is read. */
    @Test fun answers() {
        val h = (0 until 48).joinToString(",") { "\"2026-12-${30 + it / 24}T%02d:00\"".format(it % 24) }
        fun n(x: String) = (0 until 48).joinToString(",") { x }
        val one = """{"latitude":40.7,"longitude":30.2,"hourly":{"time":[$h],"temperature_2m":[${n("7.4")}],"precipitation":[${n("0.1")}],"cloud_cover":[${n("90")}],"wind_speed_10m":[${n("12.2")}],"wind_direction_10m":[${n("225")}],"wind_gusts_10m":[${n("30")}],"pressure_msl":[${n("1012.5")}],"weather_code":[${n("null")}]},"daily":{"time":["2026-12-30","2026-12-31"],"sunrise":["2026-12-30T08:22","2026-12-31T08:22"],"sunset":["2026-12-30T17:41","2026-12-31T17:42"]}}"""
        val l = Weather.parse(listOf(40.72 to 30.24, 41.02 to 28.98), "[$one,$one]", """{"hourly":{"time":[$h],"wave_height":[${n("0.42")}]}}""", listOf(1))
        assertEquals(2, l.size); assertNull(l[0].wave); assertEquals(.42f, l[1].wave!![5], 0f); assertEquals(8.367f, l[0].rise[1], .01f)
        assertTrue(l[0].code[0].isNaN()); assertEquals(24, l[0].day(LocalDate.of(2026, 12, 31))); assertEquals(-1, l[0].day(LocalDate.of(2027, 1, 1)))
        val w = f.water("sapanca")!!
        assertEquals(12, Advice.day(f, w, LocalDate.of(2026, 12, 31), Weather.Data(0, l))!!.sky!!.wind)
        assertEquals(1, Weather.parse(listOf(40.72 to 30.24), one, null, emptyList()).size)
    }
}
