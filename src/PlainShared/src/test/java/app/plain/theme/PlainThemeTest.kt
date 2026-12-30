package app.plain.theme

import org.junit.Assert.*
import org.junit.Test
import java.io.File
import kotlin.math.pow

class PlainThemeTest {
    private fun light(c: Int): Double {
        fun f(v: Int) = (v / 255.0).let { if (it <= 0.04045) it / 12.92 else ((it + 0.055) / 1.055).pow(2.4) }
        return 0.2126 * f(c shr 16 and 255) + 0.7152 * f(c shr 8 and 255) + 0.0722 * f(c and 255)
    }
    private fun contrast(a: Int, b: Int): Double { val x = light(a); val y = light(b); return (maxOf(x, y) + 0.05) / (minOf(x, y) + 0.05) }
    private fun hex(c: Int) = "#%06X".format(c and 0xFFFFFF)

    @Test fun blackChangesNothing() {
        for (c in listOf(0xFF000000, 0xFF1A1A1A, 0xFF222222, 0xFF747474, 0xFF9AA0A6, 0xFFE4E4E4, 0xFFEDEDED, 0xF2000000).map { it.toInt() })
            assertEquals(hex(c), hex(PlainTheme.tone(c, PlainTheme.all[0])))
        assertEquals(0xF2000000.toInt(), PlainTheme.tone(0xF2000000.toInt(), PlainTheme.all[0]))
    }

    @Test fun everyThemeIsReadable() {
        for (p in PlainTheme.all) {
            fun on(c: Long) = contrast(PlainTheme.tone(c.toInt(), p), p.bg)
            assertEquals(p.bg, PlainTheme.tone(0xFF000000.toInt(), p))
            assertEquals(p.text, PlainTheme.tone(0xFFE4E4E4.toInt(), p))
            assertTrue("${p.id} text", on(0xFFE4E4E4) >= 11)
            assertTrue("${p.id} dim", on(0xFFA6A6A6) >= 6)
            assertTrue("${p.id} label ${on(0xFF747474)}", on(0xFF747474) >= 3.5)
            assertTrue("${p.id} button edge", on(0xFF333333) >= 1.35)
            for (accent in listOf(0xFFE8A447, 0xFFE6B422, 0xFFA594F9, 0xFF26C6DA, 0xFF7DB4F0, 0xFFD46A6A)) assertTrue("${p.id} accent", contrast(accent.toInt(), p.bg) >= 4.3)
        }
    }

    @Test fun xmlHasTheSameColours() {
        val x = File("src/main/res/values/plain_theme.xml").readText()
        for (p in PlainTheme.all) {
            assertTrue(p.id, "<color name=\"plain_${p.id}_bg\">${hex(p.bg)}</color>" in x)
            assertTrue(p.id, "<color name=\"plain_${p.id}_line\">${hex(PlainTheme.tone(0xFF333333.toInt(), p))}</color>" in x)
        }
        val home = File("../PlainHome/app/src/main")
        assertEquals(x, File(home, "res/values/plain_theme.xml").readText())
        fun code(f: File) = f.readText().substringAfter("object PlainTheme")
        assertEquals(code(File("src/main/java/app/plain/theme/PlainTheme.kt")), code(File(home, "java/app/plain/theme/PlainTheme.kt")))
    }

    @Test fun cost() {
        val by = PlainTheme.all.associate { it.id to ThemeCost.watts(it.bg, 1.0) }
        assertEquals(0.0, by.getValue("black"), 0.0)
        for ((id, w) in by) if (id != "black") assertTrue("$id $w", w > 0.005 && w < 0.06) // dark themes stay cheap
        assertTrue(by.getValue("charcoal") < by.getValue("grey"))
        assertEquals(1.8, ThemeCost.watts(-1, 1.0), 0.001)
        assertEquals(ThemeCost.watts(-1, 1.0) / 2, ThemeCost.watts(-1, 0.5), 1e-9)
        assertEquals(10.39, ThemeCost.percentPerHour(1.8, 4500.0), 0.01)
        assertEquals(listOf("0", "<0.001", "0.004", "0.05", "0.12", "4.1"), listOf(0.0, 0.0002, 0.0041, 0.052, 0.12, 4.13).map { ThemeCost.format(it) })
    }
}
