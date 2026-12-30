package app.plain.maps

import org.junit.Assert.*
import org.junit.Test
import java.io.File

/** How good the fishing is by month and depth, the lakes' depths, and the fish's pictures. */
class FishScoreTest {
    private val shared = generateSequence(File("").absoluteFile) { it.parentFile }.map { File(it, "shared/maps") }.first { File(it, "fishing.json").exists() }
    private val f = Fishing(File(shared, "fishing.json").readText())
    private fun c(id: String, day: Int, month: Int, vararg at: String) = Fishing.chance(f.fish.getValue(id), day, month, at.toList())

    @Test fun months() {
        for (x in f.fish.values) {
            assertTrue(x.id, x.months.length == 12 && x.monthsAt.values.all { it.length == 12 })
            assertTrue(x.id, x.monthsAt.keys.all { f.water(it) != null })
            // the best months in words and the numbers must tell the same story
            if (x.best.isNotEmpty() && x.best != "1-12") {
                val (a, b) = (1..12).partition { Fishing.inMonths(x.best, it) }
                assertTrue("${x.id} ${x.best} ${x.months}", a.map { x.months[it - 1] - '0' }.average() > b.map { x.months[it - 1] - '0' }.average() + 1)
            }
        }
        assertTrue(c("lufer", 15, 11) >= 95); assertTrue(c("lufer", 15, 3) < 30)
        assertTrue(c("hamsi", 1, 1, "karadeniz") > 90); assertTrue(c("hamsi", 1, 7, "karadeniz") < 30)
        assertTrue(c("palamut", 15, 12, "ege") > c("palamut", 15, 12, "marmara")) // it has moved south by then
        // from day to day without a jump, over the new year too
        for (x in f.fish.values) for (m in 1..12) assertTrue(x.id, kotlin.math.abs(Fishing.chance(x, 30, m, emptyList()) - Fishing.chance(x, 1, m % 12 + 1, emptyList())) <= 10)
    }

    @Test fun depths() {
        val lufer = f.fish.getValue("lufer"); val karagoz = f.fish.getValue("karagoz"); val hake = f.fish.getValue("bakalyaro")
        assertEquals(1f, Fishing.depthFit(lufer, 900f), 0f)     // swims above any depth
        assertTrue(Fishing.depthFit(karagoz, 900f) < .05f)      // lives on the rocks near the shore
        assertEquals(1f, Fishing.depthFit(karagoz, 12f), 0f); assertEquals(1f, Fishing.depthFit(karagoz, 0f), 0f)
        assertTrue(Fishing.depthFit(hake, 10f) < .5f)
        assertEquals(listOf("izmit", "marmara"), f.around(40.73, 29.6)); assertEquals(listOf("sapanca"), f.around(40.7172, 30.242))
    }

    @Test fun lakes() {
        val g = LakeGrid(File(shared, "lakes.bin").inputStream())
        for (w in f.waters) if (w.lake && w.id != "marmarag") assertTrue(w.id, g.at(w.lat, w.lon) > 0f)
        val s = f.water("sapanca")!!
        println("Sapanca ${g.at(s.lat, s.lon)}, Van ${g.at(38.6, 42.9)}, Tuz ${g.at(38.75, 33.35)}")
        assertTrue(g.at(s.lat, s.lon) in 25f..56f)
        assertTrue(g.at(38.6, 42.9) in 250f..460f)               // Van
        assertTrue(g.at(38.75, 33.35) < 2f)                      // Tuz
        assertEquals(0f, g.at(40.6, 30.24), 0f); assertEquals(0f, g.at(41.0, 29.0), 0f)
        assertTrue(g.measured(36.5546, 32.1696) && !g.measured(s.lat, s.lon))
        val o = f.water("omerli")!!                              // deepest at the dam, shallow at the far ends
        assertTrue(g.at(41.0597, 29.3600) > g.at(o.lat, o.lon) * .5f)
    }

    @Test fun pictures() {
        val l = FishArt.parse(File(shared, "fish/looks.json").readText())
        assertEquals(f.fish.keys, l.keys)
        for ((id, x) in l) {
            assertTrue(id, File(shared, "fish/$id.webp").length() > 3000)
            assertTrue(id, x.marks.size == 3 && x.marks.all { it.x in 0f..1f && it.y in 0f..1f && it.text.isNotBlank() } && x.note.isNotBlank() && x.most.toInt() > 5)
            // the numbers stand along the edges without covering each other
            val p = FishArt.numbers(x.marks, 330f, 154f, 22f)
            for (a in 0..2) { assertTrue(id, p[a].first in 11f..319f); for (b in 0 until a) assertTrue("$id $a $b", p[a].second != p[b].second || kotlin.math.abs(p[a].first - p[b].first) >= 21.9f) }
        }
        // no number hides what it or another one points at
        for ((id, m) in l.mapValues { it.value.marks } + FishArt.marks(File(shared, "fish/baits.json").readText())) for (w in listOf(320f, 340f, 380f)) {
            val h = w * 560 / 1200; val p = FishArt.numbers(m, w, h, 23f)
            for (a in m.indices) {
                assertTrue(id, p[a].first in 11f..w - 11 && p[a].second in 11f..h - 11)
                for (b in m.indices) {
                    assertTrue("$id $a hides $b", kotlin.math.hypot(p[a].first - m[b].x * w, p[a].second - m[b].y * h) > 13)
                    if (a != b) assertTrue("$id $a on $b", kotlin.math.hypot(p[a].first - p[b].first, p[a].second - p[b].second) > 19)
                }
            }
        }
    }

    @Test fun `closed season of the carps by province`() {
        val g = Fishing(File(shared, "fishing.json").readText()); val carp = g.fish.getValue("sazan")
        val of = mapOf("1.3-31.5" to "gumuldur golcukode beydag guzelhisar demirkopru marmarag bafa koycegiz oymapinar manavgatb alakir dim isikli seyhan",
            "15.4-15.7" to "keban hazar ataturk", "15.5-15.8" to "van cildir").flatMap { (s, l) -> l.split(' ').map { it to s } }.toMap()
        for (w in g.waters.filter { it.lake }) assertEquals(w.id, of[w.id] ?: "15.3-15.6", Fishing.season(carp, w.lat, w.lon))
        assertEquals("1.2-14.3", g.fish.getValue("dil").closed); assertEquals("12 cm", g.fish.getValue("istavrit").size)
        assertTrue(g.fish.getValue("palamut").swing > 20); assertEquals(0, g.fish.getValue("sazan").swing)
    }

    @Test fun notes() {
        for (x in f.fish.values) {
            assertTrue(x.id, x.name.isNotBlank() && x.other.isNotBlank() && x.name != x.other)
            assertTrue(x.id, x.life.length > 60 && x.why.length > 60); assertEquals(x.id, 3, x.tips.size)
        }
        assertEquals(setOf("orfoz", "trakonya", "balon", "yilan"), f.fish.values.filter { !it.sought }.map { it.id }.toSet())
    }

    @Test fun wiki() {
        assertTrue(f.wiki.size >= 45); assertTrue((f.wiki.keys intersect f.fish.keys).isEmpty())
        fun check(id: String, s: String) {
            for (n in Fishing.links(s)) { assertTrue("$id → $n", n in f.fish || n in f.wiki); assertTrue("$id → itself", n != id) }
            assertTrue(id, "[[" !in Fishing.plain(s) && "]]" !in Fishing.plain(s))
        }
        for (x in f.fish.values) {
            for (t in listOf(x.bait, x.gear, x.how, x.hook, x.life, x.why) + x.tips) check(x.id, t)
            assertEquals(x.id, x.sought, x.hook.isNotBlank())
            if (x.sought) assertTrue(x.id, Fishing.links(x.bait).isNotEmpty())
        }
        for (x in f.wiki.values) {
            for (t in listOf(x.about, x.keep) + x.steps) { assertTrue(x.id, t.isNotBlank()); check(x.id, t) }
            assertTrue(x.id, x.kind in setOf("bait", "lure", "rig", "skill") && x.steps.size >= 3 && x.fish.isNotEmpty() && x.fish.all { it in f.fish } && x.see.all { it in f.wiki && it != x.id })
            if (x.kind != "skill" && x.id != "kostek") assertTrue(x.id, x.pic)
        }
    }
}
