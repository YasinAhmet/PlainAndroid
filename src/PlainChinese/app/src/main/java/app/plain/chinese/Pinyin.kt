package app.plain.chinese

import java.text.Normalizer

/**
 * Pinyin helpers. Inside the app a syllable is "numbered": lower-case letters + a tone digit 1-5 (5 = neutral),
 * ü written as v ("nv3", "lve4"), the way the dictionary data stores it. [mark] makes the form people read ("nǚ").
 */
object Pinyin {
    private val INITIALS = listOf("zh", "ch", "sh", "b", "p", "m", "f", "d", "t", "n", "l", "g", "k", "h", "j", "q", "x", "r", "z", "c", "s", "y", "w")
    private val INITIAL_SET = INITIALS.toSet()
    private const val TONES = "āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ"
    private const val PLAIN = "aeiouv"

    fun tone(syl: String): Int = syl.lastOrNull()?.digitToIntOrNull() ?: 5
    fun base(syl: String): String = if (syl.lastOrNull()?.isDigit() == true) syl.dropLast(1) else syl

    /** "hao3" -> "hǎo"; "lv4" -> "lǜ"; "r5" -> "r". Anything that is not a numbered syllable comes back unchanged. */
    fun mark(syl: String): String {
        val t = syl.lastOrNull()?.digitToIntOrNull() ?: return syl
        val b = syl.dropLast(1)
        if (t !in 1..4) return b.replace('v', 'ü')
        val i = when {
            'a' in b -> b.indexOf('a')
            'e' in b -> b.indexOf('e')
            "ou" in b -> b.indexOf('o')
            else -> b.indexOfLast { it in PLAIN }
        }
        if (i < 0) return b
        val marked = TONES[PLAIN.indexOf(b[i]) * 4 + (t - 1)]
        return (b.substring(0, i) + marked + b.substring(i + 1)).replace('v', 'ü')
    }

    /** "ni3 hao3" -> "nǐ hǎo". */
    fun markAll(py: String): String = py.split(' ').filter { it.isNotEmpty() }.joinToString(" ") { mark(it) }

    /** "hǎo" -> "hao3" (no mark = neutral, 5). */
    fun number(marked: String): String {
        var tone = 5
        val sb = StringBuilder()
        for (ch in Normalizer.normalize(marked.lowercase(), Normalizer.Form.NFD)) when (ch) {
            '̄' -> tone = 1
            '́' -> tone = 2
            '̌' -> tone = 3
            '̀' -> tone = 4
            '̈' -> { if (sb.isNotEmpty() && sb.last() == 'u') sb.setCharAt(sb.length - 1, 'v') }
            else -> sb.append(ch)
        }
        return sb.toString() + tone
    }

    /** The consonant a syllable starts with ("" when it starts with a vowel) and the rest: "zhuang" -> "zh" + "uang". */
    fun split(base: String): Pair<String, String> {
        for (i in INITIALS) if (base.startsWith(i) && base.length > i.length) return i to base.substring(i.length)
        return "" to base
    }

    /**
     * The sound recogniser writes a syllable as an initial token and a toned final token ("x", "iǎng"; just "ài" when
     * there is no initial). Joins them into numbered syllables, with the time each syllable started.
     */
    fun fromTokens(tokens: Array<String>, times: FloatArray): List<Pair<String, Float>> {
        val out = ArrayList<Pair<String, Float>>()
        var ini = ""
        var start = -1f
        for ((k, tok) in tokens.withIndex()) {
            val t = times.getOrElse(k) { 0f }
            if (tok.isEmpty() || tok[0].isUpperCase() || tok[0] == '<' || tok[0] == '#' || tok[0] == '○') continue   // letters, markers
            if (tok in INITIAL_SET) { ini = tok; start = t; continue }
            val n = number(tok)
            out.add((ini + n) to (if (start >= 0f) start else t))
            ini = ""; start = -1f
        }
        return out
    }

    private const val NUMERALS = "零一二三四五六七八九十百千万两几"

    /** One spoken syllable of a text: its character, numbered pinyin, and the tones a correct speaker may give it. */
    class Spoken(val ch: Char, val syl: String, val ok: Set<Int>) {
        val base get() = base(syl)
        val tone get() = tone(syl)
        /** The tone to show as "said as" when it differs from the written one (tone change), else 0. */
        val changed: Int get() = if (ok.size == 1 && tone != 5 && ok.first() != tone) ok.first() else 0
    }

    /**
     * What a text sounds like when spoken correctly: the written tones with the standard tone changes applied
     * (3+3 -> 2+3, 不 before a 4th tone -> 2nd, 一 -> 2nd before a 4th and 4th before the others). Neutral syllables
     * accept any pitch. [tokens]: words with their numbered pinyin ("" for punctuation, which ends a phrase).
     */
    fun spoken(tokens: List<Token>): List<Spoken> {
        class S(val ch: Char?, val syl: String, val t: Int)
        val s = ArrayList<S>()
        for (tk in tokens) {
            if (tk.py.isEmpty()) { s.add(S(null, "", 0)); continue }
            val syls = tk.py.split(' ')
            for ((i, c) in tk.text.withIndex()) { val y = syls.getOrNull(i) ?: continue; s.add(S(c, y, tone(y))) }
        }
        val out = ArrayList<Spoken>()
        for ((i, x) in s.withIndex()) {
            val ch = x.ch ?: continue
            val nxt = s.getOrNull(i + 1)
            val prv = s.getOrNull(i - 1)
            val nt = nxt?.t ?: 0
            val ok: Set<Int> = when {
                x.t == 5 -> setOf(1, 2, 3, 4, 5)
                ch == '不' && nt == 4 -> setOf(2)
                ch == '一' && x.t == 1 -> when {
                    nxt?.ch == null || nxt.ch in NUMERALS || (prv?.ch != null && (prv.ch in NUMERALS || prv.ch == '第')) -> setOf(1)
                    nt == 4 || nxt.ch == '个' -> setOf(2)
                    nt in 1..3 -> setOf(4)
                    else -> setOf(2, 4)
                }
                x.t == 3 && nt == 3 -> if (s.getOrNull(i + 2)?.t == 3 || prv?.t == 3) setOf(2, 3) else setOf(2)
                else -> setOf(x.t)
            }
            out.add(Spoken(ch, x.syl, ok))
        }
        return out
    }

    /**
     * Lines two syllable lists up (fewest changes): for each index of [want], the index in [got] it pairs with (same
     * or replaced syllable), or -1 when it was left out.
     */
    fun align(want: List<String>, got: List<String>): IntArray {
        val n = want.size; val m = got.size
        val d = Array(n + 1) { IntArray(m + 1) }
        for (i in 0..n) d[i][0] = i * 2
        for (j in 0..m) d[0][j] = j * 2
        fun cost(a: String, b: String): Int {
            if (a == b) return 0
            val (ai, af) = split(a); val (bi, bf) = split(b)
            return if (ai == bi || af == bf) 2 else 3       // half right is a closer match than all wrong
        }
        for (i in 1..n) for (j in 1..m)
            d[i][j] = minOf(d[i - 1][j] + 2, d[i][j - 1] + 2, d[i - 1][j - 1] + cost(want[i - 1], got[j - 1]))
        val res = IntArray(n) { -1 }
        var i = n; var j = m
        while (i > 0 && j > 0) {
            when (d[i][j]) {
                d[i - 1][j - 1] + cost(want[i - 1], got[j - 1]) -> { res[i - 1] = j - 1; i--; j-- }
                d[i - 1][j] + 2 -> i--
                else -> j--
            }
        }
        return res
    }
}

/** A word of a sentence with its numbered pinyin ("" for punctuation and other non-Chinese text). */
class Token(val text: String, val py: String)
