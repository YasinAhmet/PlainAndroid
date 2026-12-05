package app.plain.chinese

import android.content.Context
import android.os.Handler
import android.os.Looper
import java.io.InputStream
import java.util.concurrent.Executors
import kotlin.math.ln

/**
 * The offline data in assets/data (built by tools/build_data.py): the dictionary (CC-CEDICT), the character notes and
 * stroke lines (Make Me a Hanzi) and the levelled library. Loaded once, off the main thread, and kept while the app lives.
 */
object Data {
    class Reading(val py: String, val defs: String)
    class Word(val text: String, val freq: Int, private val rest: List<String>) {
        /** Readings, the usual one first. */
        val readings: List<Reading> by lazy { (0 until rest.size / 2).map { Reading(rest[it * 2], rest[it * 2 + 1]) } }
        val py: String get() = rest.getOrElse(0) { "" }
        val defs: String get() = rest.getOrElse(1) { "" }
    }

    class Hanzi(val ch: Char, private val f: List<String>) {
        val pinyin: List<String> get() = f[1].split(',').filter { it.isNotEmpty() }
        val meaning: String get() = f[2]
        val radical: String get() = f[3]
        /** The parts the character is built from (the layout marks of the source data are dropped). */
        val parts: List<Char> get() = f[4].filter { isHan(it) || it in '⺀'..'⿟' || it in '㇀'..'㇯' }.toList().distinct().filter { it != ch }
        val originType: String get() = f[5]
        val hint: String get() = f[6]
        val semantic: String get() = f[7]
        val phonetic: String get() = f[8]
        /** Stroke centre lines in writing order, on a 1024 x 1024 grid: x0, y0, x1, y1... per stroke. */
        val strokes: List<FloatArray> by lazy {
            f.getOrElse(9) { "" }.split(';').filter { it.isNotEmpty() }.map { st ->
                val pts = st.split(' ')
                FloatArray(pts.size * 2).also { a ->
                    for ((i, p) in pts.withIndex()) { val c = p.indexOf(','); a[i * 2] = p.substring(0, c).toFloat(); a[i * 2 + 1] = p.substring(c + 1).toFloat() }
                }
            }
        }
    }

    class Item(val level: Int, val cat: String, val sentence: Boolean, val hanzi: String, val seg: String, val py: String, val en: String) {
        val tokens: List<Token> by lazy {
            val a = seg.split('|'); val b = py.split('|')
            a.indices.map { Token(a[it], b.getOrElse(it) { "" }) }
        }
        /** Pinyin as read aloud: "nǐ hǎo ma". */
        val pinyin: String by lazy { tokens.filter { it.py.isNotEmpty() }.joinToString(" ") { t -> t.py.split(' ').joinToString("") { Pinyin.mark(it) } } }
    }

    @Volatile private var words: HashMap<String, Word>? = null
    @Volatile private var chars: HashMap<Char, Hanzi>? = null
    @Volatile var library: List<Item> = emptyList(); private set
    private var logTotal = 1.0
    @Volatile var ready = false; private set
    private val io by lazy { Executors.newSingleThreadExecutor() }
    private val main by lazy { Handler(Looper.getMainLooper()) }
    private val waiting = ArrayList<() -> Unit>()
    private var started = false

    fun isHan(c: Char) = c in '一'..'鿿' || c in '㐀'..'䶿'

    /** Runs [then] on the main thread once the data is in memory (at once when it already is). */
    fun whenReady(ctx: Context, then: () -> Unit) {
        if (ready) { then(); return }
        synchronized(waiting) { waiting.add(then) }
        if (started) return
        started = true
        val app = ctx.applicationContext
        io.execute {
            try { load(app.assets.open("data/dict.tsv"), app.assets.open("data/chars.tsv"), app.assets.open("data/library.tsv")) } catch (_: Exception) {}
            main.post { val l = synchronized(waiting) { waiting.toList().also { waiting.clear() } }; l.forEach { it() } }
        }
    }

    /** Reads the three files (also used by the unit tests, from plain files). */
    fun load(dict: InputStream, charFile: InputStream, lib: InputStream) {
        val w = HashMap<String, Word>(180_000)
        var total = 0L
        dict.bufferedReader().useLines { lines ->
            for (line in lines) {
                val p = line.split('\t')
                if (p.size < 4) continue
                val f = p[1].toIntOrNull() ?: 0
                w[p[0]] = Word(p[0], f, p.subList(2, p.size))
                total += f + 1
            }
        }
        val c = HashMap<Char, Hanzi>(14_000)
        charFile.bufferedReader().useLines { lines ->
            for (line in lines) { val p = line.split('\t'); if (p.size >= 9 && p[0].length == 1) c[p[0][0]] = Hanzi(p[0][0], p) }
        }
        val l = ArrayList<Item>(7000)
        lib.bufferedReader().useLines { lines ->
            for (line in lines) {
                val p = line.split('\t')
                if (p.size >= 7) l.add(Item(p[0].toIntOrNull() ?: continue, p[1], p[2] == "s", p[3], p[4], p[5], p[6]))
            }
        }
        logTotal = ln(total.toDouble().coerceAtLeast(2.0))
        words = w; chars = c; library = l
        ready = true
    }

    fun word(s: String): Word? = words?.get(s)
    fun hanzi(c: Char): Hanzi? = chars?.get(c)

    /** How likely a word is (log), for choosing where words begin and end. */
    internal fun score(s: String): Double {
        val w = words?.get(s)
        var f = w?.freq ?: 0
        if (w != null && s.length > 1 && f == 0) f = 2
        return if (w != null) ln(f + 1.0) - logTotal else ln(0.5) - logTotal
    }

    /**
     * Cuts a text into words (the likeliest split, by word frequency) and gives each its usual reading.
     * Punctuation, Latin letters and digits come back as tokens without pinyin.
     */
    fun segment(text: String): List<Token> {
        val out = ArrayList<Token>()
        var i = 0
        while (i < text.length) {
            if (!isHan(text[i])) {
                var j = i
                while (j < text.length && !isHan(text[j])) j++
                val t = text.substring(i, j).trim()
                if (t.isNotEmpty()) out.add(Token(t, ""))
                i = j; continue
            }
            var j = i
            while (j < text.length && isHan(text[j])) j++
            for (w in cut(text.substring(i, j))) {
                var py = word(w)?.py ?: w.map { c -> hanzi(c)?.pinyin?.firstOrNull()?.let { Pinyin.number(it) } ?: "?5" }.joinToString(" ")
                val prev = out.lastOrNull()?.text
                if (prev == "不" || prev == "得") { if (w == "了") py = "liao3" else if (w == "着") py = "zhao2" }
                out.add(Token(w, py))
            }
            i = j
        }
        return out
    }

    private fun cut(run: String): List<String> {
        val n = run.length
        val best = DoubleArray(n + 1)
        val back = IntArray(n + 1)
        for (i in n - 1 downTo 0) {
            best[i] = -1e18
            for (len in 1..minOf(8, n - i)) {
                val w = run.substring(i, i + len)
                if (len > 1 && word(w) == null) continue
                val s = score(w) + best[i + len]
                if (s > best[i]) { best[i] = s; back[i] = len }
            }
        }
        val out = ArrayList<String>()
        var i = 0
        while (i < n) { out.add(run.substring(i, i + back[i])); i += back[i] }
        return out
    }

    /** A short meaning for a word row: the first few senses of its usual reading. */
    fun gloss(w: String, max: Int = 3): String {
        val d = word(w)?.defs ?: (if (w.length == 1) hanzi(w[0])?.meaning else null) ?: return ""
        return d.split("; ").take(max).joinToString("; ")
    }

    val LEVELS = listOf("A1", "A2", "B1", "B2", "C1", "C2")

    /** Category keys in display order ("hsk" = the level's full official word list). */
    val CATS = listOf("greet", "people", "time", "food", "shop", "move", "home", "health", "work", "feel", "travel", "social", "hsk")
}
