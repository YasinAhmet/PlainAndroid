package app.plain.maps

import org.junit.Assert.*
import org.junit.Test
import java.io.File

/** Departure/arrival times, cards, names, sea depth, the fishing guide, saved places and cameras. */
class NewFeaturesTest {
    private val shared = generateSequence(File("").absoluteFile) { it.parentFile }.map { File(it, "shared/maps") }.first { File(it, "depth.bin").exists() }
    private val day = Planner.Days(1) // a Monday

    /** Every day, [every] minutes from [from] to [to] o'clock, [dur] minutes long. */
    private fun trips(from: Int, to: Int, every: Int, dur: Int, days: Int = 127) =
        (from * 60 until to * 60 step every).flatMap { listOf(days, it * 60, dur * 60) }.toIntArray()

    private fun ride(t: IntArray, mode: Int = Mode.BUS) = Planner.Ride(t, intArrayOf(0, 5000, 10000), 0, 2, mode)
    private fun hm(h: Int, m: Int) = h * 3600 + m * 60

    @Test fun leaveAt() {
        val r = Planner.forward(listOf(listOf(ride(trips(6, 23, 30, 40))), listOf(ride(trips(6, 23, 20, 10)))), intArrayOf(300, 120, 300), hm(9, 0), day)!!
        // 5 min walk → the 9:30 (the 9:00 is gone) → 10:10, change 2 min → 10:20 → 10:30 → 5 min walk
        assertEquals(hm(9, 30), r.steps[0].dep); assertEquals(hm(10, 20), r.steps[1].dep); assertEquals(hm(10, 35), r.arrive); assertEquals(hm(9, 25), r.leave)
        assertFalse(r.est)
    }

    @Test fun arriveBy() {
        val legs = listOf(listOf(ride(trips(6, 23, 30, 40))), listOf(ride(trips(6, 23, 20, 10))))
        val r = Planner.backward(legs, intArrayOf(300, 120, 300), hm(10, 40), day)!!
        assertEquals(hm(10, 20), r.steps[1].dep); assertEquals(hm(9, 30), r.steps[0].dep); assertEquals(hm(9, 24), r.leave)
        assertTrue(r.arrive <= hm(10, 40))
        // leaving when told to really gets there in time
        assertTrue(Planner.forward(legs, intArrayOf(300, 120, 300), r.leave, day)!!.arrive <= hm(10, 40))
        assertNull(Planner.backward(legs, intArrayOf(300, 120, 300), hm(-20, 0), Planner.Days(1).let { it }).takeIf { it != null && it.leave > hm(-20, 0) })
    }

    @Test fun midnightAndDays() {
        val night = listOf(listOf(ride(trips(23, 25, 30, 40)))) // 23:00 … 00:30 of the evening's service
        val r = Planner.backward(night, intArrayOf(0, 0), hm(1, 0), day)!!
        assertEquals(hm(0, 0), r.steps[0].dep) // last evening's 24:00
        assertEquals(hm(24, 40), Planner.forward(night, intArrayOf(0, 0), hm(23, 40), day)!!.arrive)
        val sunday = listOf(listOf(ride(trips(8, 20, 60, 30, 1 shl 6))))
        assertNull(Planner.forward(sunday, intArrayOf(0, 0), hm(9, 0), Planner.Days(1 shl 2))) // no trips on a Wednesday
    }

    @Test fun parallelAndEstimate() {
        val r = Planner.forward(listOf(listOf(ride(trips(6, 23, 60, 40)), ride(trips(6, 23, 7, 40)))), intArrayOf(0, 0), hm(9, 5), day)!!
        assertEquals(1, r.steps[0].ride)
        val d = Planner.forward(listOf(listOf(ride(IntArray(0), Mode.DOLMUS))), intArrayOf(0, 0), hm(9, 0), day)!!
        assertTrue(d.est); assertEquals(hm(9, 0), d.leave); assertTrue(d.arrive in hm(9, 25)..hm(9, 50))
        val b = Planner.backward(listOf(listOf(ride(IntArray(0), Mode.DOLMUS))), intArrayOf(0, 0), hm(10, 0), day)!!
        assertEquals(d.arrive - d.leave, b.arrive - b.leave)
    }

    @Test fun cards() {
        fun card(id: String, w: Double, s: Double, e: Double, n: Double) = Card(id, id, doubleArrayOf(Geo.mx(w), Geo.my(n), Geo.mx(e), Geo.my(s)))
        val l = listOf(card("i", 27.95, 40.76, 29.95, 41.6), card("a", 31.85, 38.64, 34.15, 40.55), card("z", 26.27, 37.81, 28.25, 39.19), card("k", 29.09, 40.52, 30.39, 41.23), card("n", 30.0, 36.5, 31.4, 37.2))
        val b = Board.layout(l, 0.7)
        for (c in l) {
            assertTrue(c.bx >= -1e-12 && c.by >= Board.GAP_Y - 1e-12 && c.bx + c.w <= b[0] + 1e-12 && c.by + c.h <= b[1] + 1e-12)
            for (o in l) if (o !== c) assertFalse("${c.id} ${o.id}", c.bx < o.bx + o.w && c.bx + c.w > o.bx && c.by < o.by + o.h && c.by + c.h > o.by)
        }
        assertTrue(b[0] / b[1] in 0.3..1.6) // several rows on a phone, not one long line
    }

    @Test fun names() {
        val l = listOf(Label(0.5, 0.5, "Kadıköy", 2), Label(0.500001, 0.5, "Moda", 3), Label(0.5001, 0.5, "Üsküdar", 2), Label(0.50010001, 0.5, "Üsküdar", Label.STATION))
        fun pick(z: Double) = Label.choose(l, z, 256 * Math.pow(2.0, z), 1f) { it.name.length * 6f }.toSet()
        assertEquals(emptySet<Int>(), pick(8.0)) // from far away only the cards' names
        assertEquals(setOf(0, 2), pick(13.0))    // Moda has no room next to Kadıköy
        assertTrue(3 in pick(15.0))              // the station, once its district is no longer written there
        assertFalse(0 in pick(16.0))
    }

    @Test fun depth() {
        val g = DepthGrid(File(shared, "depth.bin").inputStream())
        assertTrue(g.at(40.85, 28.0) > 900)                // Marmara's trough
        assertTrue(g.at(41.055, 29.04) in 8f..110f)        // Bosphorus
        assertEquals(0f, g.at(39.92, 32.85), 0f)            // Ankara
        assertEquals(0f, g.at(41.0, 28.6), 60f)
        assertEquals(0, DepthGrid.band(3f)); assertEquals(8, DepthGrid.band(2000f)); assertEquals(3, DepthGrid.band(20f))
    }

    @Test fun fishing() {
        val f = Fishing(File(shared, "fishing.json").readText())
        assertTrue(f.fish.size > 50 && f.waters.count { it.lake } > 20)
        val m = f.seaAt(40.75, 28.3)!!
        assertTrue(m.name, m.name.contains("Marmara")); assertTrue(m.fish.any { it.id == "lufer" || it.latin.contains("Pomatomus") })
        for (w in f.waters) { assertTrue(w.id, (w.fish.isNotEmpty() || w.lake) && w.about.isNotBlank()); if (w.lake) assertTrue(w.id, w.holds(w.lat, w.lon)) }
        for (x in f.fish.values) {
            val s = Fishing.season(x, 41.0, 29.0)
            if (s.isNotEmpty() && s != "X") assertTrue(x.id + s, Fishing.dates(s).contains("–"))
            assertTrue(x.id, (Fishing.months(x.best).isNotBlank() || x.closed == "X") && x.gear.isNotBlank() && x.bait.isNotBlank() && x.how.isNotBlank())
            assertTrue(x.id, f.watersOf(x).isNotEmpty())
        }
        assertTrue(Fishing.closedOn("15.4-15.6", 1, 5)); assertFalse(Fishing.closedOn("15.4-15.6", 14, 4)); assertTrue(Fishing.closedOn("15.12-31.3", 2, 1)); assertTrue(Fishing.closedOn("X", 1, 1)); assertFalse(Fishing.closedOn("", 1, 1))
        assertTrue(Fishing.inMonths("10-4", 12) && !Fishing.inMonths("10-4", 6) && Fishing.inMonths("9-12", 9))
    }

    @Test fun places() {
        val f = File.createTempFile("places", ".json").apply { delete() }
        val p = Places(f)
        p.put(Places.Place("a", "Ev \"1\"", "not\nsatır", "home", 0xFFFF5252.toInt(), 41.0, 29.0, "poi:5", 7))
        val q = Places(f)
        assertEquals("not\nsatır", q.byRef("poi:5")!!.note); assertEquals("home", q.get("a")!!.icon); assertEquals(0xFFFF5252.toInt(), q.get("a")!!.color)
        assertEquals(0, q.import(Places.write(p.all)))
        assertEquals(1, q.import("""{"plainmaps_places":1,"places":[{"id":"b","name":"X","lat":40,"lon":30,"icon":"?","color":"#00FF00"},{"id":"c","lat":999,"lon":0}]}"""))
        assertEquals("star", q.get("b")!!.icon)
        q.remove("a"); assertNull(Places(f).get("a"))
        // a broken file is kept aside
        f.writeText("{oops"); assertTrue(Places(f).all.isEmpty())
        val bad = f.parentFile!!.listFiles()!!.filter { it.name.startsWith(f.name + ".bad") }
        assertEquals(1, bad.size); bad.forEach { it.delete() }
    }

    @Test fun cameras() {
        assertEquals("Firuzköy Bulvarı", Cameras.clean("02010 FİRUZKÖY BULVARI "))
        assertEquals("http://ibb-media5.ibb.gov.tr:1935/live/123.stream/playlist.m3u8", Cameras.streams("https://hls.ibb.gov.tr/tkm5/hls/123.stream/playlist.m3u8;")[0])
        val l = Cameras.parse("""[{"ID":"1","XCoord":"28.9","YCoord":"41.0","Name":"A","VideoURL_SSL":"https://x/y.m3u8","Group":[{"ID":"2","XCoord":28.9,"YCoord":41.0,"Name":"B","Images":["https://i/1"]}]},{"ID":"3","XCoord":0,"YCoord":0}]""")
        assertEquals(1, l.size); assertEquals(2, l[0].cams.size)
        assertEquals(16, Cameras.scenic.size)
        assertEquals(listOf(0 to 1, 1 to 1, 0 to 2, 1 to 2, 0 to 3, 1 to 3), generateSequence(0 to 1) { Cameras.following(it.first, it.second, 2) }.toList())
        assertNull(Cameras.following(0, Cameras.TRIES, 1)); assertNull(Cameras.following(0, 1, 0))
    }

    @Test fun resultsDontTouch() {
        val r = java.util.Random(1)
        val l = List(3000) { MapView.Dot(0.58 + r.nextDouble() * 0.0002, 0.37 + r.nextDouble() * 0.0002, 0, 0f, glow = true) }
        for (z in listOf(11.0, 14.0, 17.0)) {
            val world = 256 * Math.pow(2.0, z)
            val got = MapView.apart(l, world, 8.0)
            assertEquals(0, got[0]) // the best result always shows
            for (a in got) for (b in got) if (a < b) assertTrue(Math.hypot((l[a].x - l[b].x) * world, (l[a].y - l[b].y) * world) >= 8.0)
        }
        assertTrue(MapView.apart(l, 256 * Math.pow(2.0, 21.0), 8.0).size > 2800) // zooming in shows them all
    }

    // ---- features shared with the app for the computer
    @Test fun coordinatesAndPlusCodes() {
        assertEquals(41.0123 to 28.976, OnlineSearch.coordinates("41.0123, 28.976")); assertEquals(41.5 to 29.0, OnlineSearch.coordinates(" 41.5 29 "))
        for (s in listOf("34 40", "a101", "500T", "95.1, 20", "41.0", "41.0, 200.5")) assertNull(s, OnlineSearch.coordinates(s))
        assertEquals("8GHC2XPP+R2", Geo.plusCode(41.03700, 28.98510)); assertEquals(11, Geo.plusCode(-90.0, -180.0).length)
    }

    @Test fun onlineAnswers() {
        val l = OnlineSearch.parse("""[{"lat":"41.02","lon":"28.97","name":"Galata Kulesi","display_name":"Galata Kulesi, Beyoğlu, İstanbul"},{"lat":"41.1","lon":"29","name":null,"display_name":"12, Bir Sokak"},{"display_name":"broken"}]""")
        assertEquals(listOf("Galata Kulesi" to "Beyoğlu, İstanbul", "12" to "Bir Sokak"), l.map { it.name to it.more })
        // the city's box is asked for, not the place that is looked at
        val u = OnlineSearch.url("çay & simit", City.all.first().area, "tr")
        assertTrue(u, "bounded=1" in u && "%C3%A7ay+%26+simit" in u)
    }

    @Test fun hiddenNames() {
        val l = listOf(Label(.5, .5, "Kadıköy", 2), Label(.6, .5, "Moda", Label.STATION), Label(.7, .5, "Eminönü", Label.STATION, true))
        fun names() = Label.choose(l, 13.5, 1e5, 1f) { 50f }.map { l[it].name }
        try {
            assertEquals(3, names().size)
            Style.hidden = setOf("towns"); assertEquals(listOf("Moda", "Eminönü"), names())
            Style.hidden = setOf("ferry"); assertEquals(setOf("Kadıköy", "Moda"), names().toSet())
        } finally { Style.hidden = emptySet() }
    }
}
