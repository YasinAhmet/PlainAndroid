package app.plain.chinese

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.BeforeClass
import org.junit.Test
import java.io.File
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.sin

class CoreTest {
    companion object {
        @JvmStatic @BeforeClass
        fun load() {
            val d = File("src/main/assets/data")
            Data.load(File(d, "dict.tsv").inputStream(), File(d, "chars.tsv").inputStream(), File(d, "library.tsv").inputStream())
        }
    }

    // ---- pinyin ----

    @Test fun marks() {
        assertEquals("hǎo", Pinyin.mark("hao3"))
        assertEquals("lǜ", Pinyin.mark("lv4"))
        assertEquals("nǚ", Pinyin.mark("nv3"))
        assertEquals("xué", Pinyin.mark("xue2"))
        assertEquals("guì", Pinyin.mark("gui4"))
        assertEquals("liú", Pinyin.mark("liu2"))
        assertEquals("gǒu", Pinyin.mark("gou3"))
        assertEquals("ma", Pinyin.mark("ma5"))
        assertEquals("r", Pinyin.mark("r5"))
        assertEquals("nǐ hǎo", Pinyin.markAll("ni3 hao3"))
    }

    @Test fun numbers() {
        assertEquals("hao3", Pinyin.number("hǎo"))
        assertEquals("lv4", Pinyin.number("lǜ"))
        assertEquals("nve4", Pinyin.number("nüè"))
        assertEquals("ma5", Pinyin.number("ma"))
        for (s in listOf("zhuang1", "er2", "yue4", "lve4", "a5", "qiong2")) assertEquals(s, Pinyin.number(Pinyin.mark(s)))
    }

    @Test fun splits() {
        assertEquals("zh" to "uang", Pinyin.split("zhuang"))
        assertEquals("" to "ai", Pinyin.split("ai"))
        assertEquals("y" to "i", Pinyin.split("yi"))
        assertEquals("s" to "i", Pinyin.split("si"))
        assertEquals("sh" to "i", Pinyin.split("shi"))
    }

    @Test fun tokensBecomeSyllables() {
        val toks = arrayOf("w", "ǒ", "x", "iǎng", "h", "ē", "sh", "uǐ", "ài", "m", "a", "A")
        val t = FloatArray(toks.size) { it * 0.1f }
        val s = Pinyin.fromTokens(toks, t)
        assertEquals(listOf("wo3", "xiang3", "he1", "shui3", "ai4", "ma5"), s.map { it.first })
        assertEquals(0.0f, s[0].second, 1e-6f)
        assertEquals(0.2f, s[1].second, 1e-6f)      // a syllable starts at its consonant
        assertEquals(0.8f, s[4].second, 1e-6f)
    }

    @Test fun toneChanges() {
        fun ok(text: String) = Pinyin.spoken(Data.segment(text)).map { it.ok }
        assertEquals(listOf(setOf(2), setOf(3)), ok("你好"))
        assertEquals(listOf(setOf(2), setOf(4)), ok("不是"))
        assertEquals(listOf(setOf(4), setOf(1)), ok("不吃"))
        assertEquals(setOf(2), ok("一个")[0])                    // 个 is neutral in the dictionary: 一 may be 2 or 4... but 一个 is fixed below
        assertEquals(setOf(4), ok("一天")[0])
        assertEquals(setOf(2), ok("一样")[0])
        assertEquals(setOf(1), ok("第一")[1])
        assertEquals(setOf(1), ok("十一")[1])
        // a neutral syllable accepts any pitch
        assertEquals(5, ok("好吗")[1].size)
        // three third tones in a row: the first two may each be 2 or 3
        val three = ok("我很好")
        assertTrue(2 in three[0] && 2 in three[1]); assertEquals(setOf(3), three[2])
        // punctuation ends the phrase: no change across it
        assertEquals(setOf(3), ok("好，你")[0])
    }

    @Test fun alignment() {
        assertArrayEquals(intArrayOf(0, 1, 2), Pinyin.align(listOf("wo", "xiang", "he"), listOf("wo", "xiang", "he")))
        assertArrayEquals(intArrayOf(1, 2), Pinyin.align(listOf("xie", "xie"), listOf("tao", "xie", "xie")))          // a stray sound in front
        assertArrayEquals(intArrayOf(0, -1, 1), Pinyin.align(listOf("wo", "xiang", "he"), listOf("wo", "he")))        // one left out
        assertArrayEquals(intArrayOf(0, 1, 2), Pinyin.align(listOf("wo", "shi", "lao"), listOf("wo", "si", "lao")))   // one said differently
    }

    // ---- data ----

    @Test fun dictionaryAndCharacters() {
        assertEquals("ni3 hao3", Data.word("你好")!!.py)
        assertEquals("le5", Data.word("了")!!.py)
        assertEquals("dai4 fu5", Data.word("大夫")!!.py)
        val hao = Data.hanzi('好')!!
        assertEquals(listOf("hǎo"), hao.pinyin)
        assertEquals(6, hao.strokes.size)
        assertEquals(listOf('女', '子'), hao.parts)
        val ma = Data.hanzi('妈')!!
        assertEquals("pictophonetic", ma.originType); assertEquals("女", ma.semantic); assertEquals("马", ma.phonetic)
        assertNull(Data.word("qwerty"))
    }

    @Test fun segmenting() {
        fun seg(s: String) = Data.segment(s).joinToString("|") { it.text }
        assertEquals("我|想|喝水", seg("我想喝水").replace("喝|水", "喝水"))
        assertEquals("今天|星期|几", seg("今天星期几").replace("星期几", "星期|几"))
        assertEquals("我们|明天|去|北京|，|好|吗|？", seg("我们明天去北京，好吗？"))
        val t = Data.segment("我吃不了")
        assertEquals("liao3", t.last().py)
        assertEquals("", Data.segment("你好 abc")[1].py)
        // every syllable count matches its word
        for (tk in Data.segment("洗手间在哪儿？我不会说中文。")) if (tk.py.isNotEmpty()) assertEquals(tk.text.length, tk.py.split(' ').size)
    }

    @Test fun library() {
        val lib = Data.library
        assertTrue(lib.size > 6000)
        for (l in 1..6) {
            for (c in Data.CATS) assertTrue("level $l $c", lib.any { it.level == l && it.cat == c })
            assertTrue(lib.count { it.level == l && it.sentence } >= 90)
        }
        for (i in lib) {
            assertEquals(i.hanzi, i.hanzi, i.tokens.joinToString("") { it.text })
            for (t in i.tokens) if (t.py.isNotEmpty()) {
                assertEquals("${i.hanzi}: ${t.text} ${t.py}", t.text.length, t.py.split(' ').size)
                for (s in t.py.split(' ')) assertTrue("${i.hanzi}: $s", Regex("[a-z]+[1-5]").matches(s))
            }
            assertTrue(i.en.isNotBlank())
        }
        assertEquals("nǐhǎo ma", lib.first { it.hanzi == "你好吗？" }.pinyin)
    }

    // ---- verdicts ----

    @Test fun aLoneSyllableIsNeverCalledWrong() {
        fun heard(vararg syl: String) = Heard("", syl.mapIndexed { i, y -> HeardSyl(y, i * 0.3f, i * 0.3f + 0.3f, null) }, null, 1f)
        val one = heard("da1").check(Pinyin.spoken(Data.segment("他")))
        assertEquals(Verdict.UNSURE, one.marks.single().sound)
        assertEquals("da", one.loneHeard)
        assertTrue(one.passed)
        val two = heard("ni3", "gao3").check(Pinyin.spoken(Data.segment("你好")))
        assertEquals(listOf(Verdict.RIGHT, Verdict.WRONG), two.marks.map { it.sound })
        assertNull(two.loneHeard)
    }

    // ---- pitch ----

    private fun tone(f0: Float, f1: Float, seconds: Float = 0.4f): FloatArray {
        val n = (seconds * Pitch.SR).toInt()
        val x = FloatArray(n)
        var ph = 0.0
        for (i in 0 until n) {
            val f = f0 + (f1 - f0) * i / n
            ph += 2 * PI * f / Pitch.SR
            x[i] = (0.5 * sin(ph) + 0.2 * sin(2 * ph) + 0.1 * sin(3 * ph)).toFloat()
        }
        return x
    }

    @Test fun pitchIsMeasured() {
        for (f in listOf(90f, 130f, 220f, 310f, 420f)) {
            val p = Pitch.track(tone(f, f))
            val mid = p[p.size / 2]
            assertTrue("$f -> $mid", abs(mid - f) / f < 0.02f)
        }
        val silence = Pitch.track(FloatArray(8000))
        assertTrue(silence.all { it == 0f })
    }

    @Test fun contoursFollowTheVoice() {
        val quiet = FloatArray(3200)
        val x = quiet + tone(200f, 300f) + quiet + tone(300f, 180f) + quiet
        val f0 = Pitch.track(x)
        val rise = Pitch.contour(f0, 0.15f, 0.65f)!!
        val fall = Pitch.contour(f0, 0.75f, 1.3f)!!
        assertTrue(rise.pts.last() - rise.pts.first() > 4f)
        assertTrue(fall.pts.first() - fall.pts.last() > 5f)
        assertNull(Pitch.contour(f0, 0f, 0.15f))
        val r = Pitch.range(f0)!!
        assertTrue(r.lo < r.med && r.med < r.hi)
        // the network gives four chances that sum to one, and tells a clear rise from a clear fall
        val pr = Pitch.tones(Pitch.features(rise, r, null, fall.pts.first(), false))
        val pf = Pitch.tones(Pitch.features(fall, r, rise.pts.last(), null, true))
        assertEquals(1f, pr.sum(), 1e-4f)
        assertEquals(1, pr.indices.maxByOrNull { pr[it] })      // tone 2 (rising)
        assertEquals(3, pf.indices.maxByOrNull { pf[it] })      // tone 4 (falling)
        assertNotNull(pf)
    }
}
