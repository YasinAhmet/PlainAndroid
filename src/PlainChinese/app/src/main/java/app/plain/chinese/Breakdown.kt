package app.plain.chinese

import android.app.Dialog
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.Window
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/**
 * A piece of Chinese taken apart: the sentence with pinyin over every word, Listen / Slow / Say it, the pronunciation
 * check's result, and then word by word (a single word goes on to its meanings and its characters: parts, origin and
 * stroke order).
 */
class Breakdown(private val a: TabActivity, private val tokens: List<Token>, private val english: String?, private val headOnly: Boolean = false) {
    val view: LinearLayout = a.column()
    private val feedback = FrameLayout(a)
    private lateinit var sayPill: TextView
    private val level = LevelView(a)
    private val whole = tokens.joinToString("") { it.text }
    private val words = tokens.filter { it.py.isNotEmpty() }

    init { build() }

    private fun build() {
        val chips = Flow(a, a.dp(6), a.dp(8)).apply { setPadding(a.dp(18), a.dp(6), a.dp(18), a.dp(4)) }
        val big = if (whole.length <= 4) 34f else if (whole.length <= 10) 26f else 21f
        for (t in tokens) {
            val col = LinearLayout(a).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER_HORIZONTAL; setPadding(a.dp(2), a.dp(2), a.dp(2), a.dp(2)) }
            col.addView(a.text(if (t.py.isEmpty()) " " else t.py.split(' ').joinToString("") { Pinyin.mark(it) }, 12.5f, C.DIM).apply { gravity = Gravity.CENTER })
            col.addView(a.text(t.text, big, if (t.py.isEmpty()) C.LABEL else C.TEXT).apply { gravity = Gravity.CENTER; includeFontPadding = false; setPadding(0, a.dp(3), 0, 0) })
            if (t.py.isNotEmpty() && words.size > 1 && !headOnly) { col.background = ripple(null, GradientDrawable().apply { setColor(-1); cornerRadius = a.dpf(8f) }); col.setOnClickListener { Detail.show(a, listOf(t), null) } }
            chips.addView(col)
        }
        view.addView(chips)
        if (!english.isNullOrBlank()) view.addView(a.text(english, 15f, C.DIM, lines = 0).apply { setPadding(a.dp(20), a.dp(4), a.dp(20), a.dp(2)) })

        sayPill = a.pill(tr("Say it", "Söyle"), C.ACCENT, C.ACCENT) { say() }
        if (headOnly) return
        val actions = a.row(
            a.pill(tr("Listen", "Dinle")) { Speech.speak(whole, Prefs.slow(a)) }.apply { setOnLongClickListener { Speech.speak(whole, !Prefs.slow(a)); true } },
            View(a).apply { layoutParams = LinearLayout.LayoutParams(a.dp(8), 1) },
            sayPill,
        ).apply { setPadding(a.dp(20), a.dp(12), a.dp(20), a.dp(4)) }
        if (words.isNotEmpty()) view.addView(actions)
        view.addView(level, LinearLayout.LayoutParams(MATCH, a.dp(2)).apply { leftMargin = a.dp(20); rightMargin = a.dp(20); topMargin = a.dp(6) })
        level.visibility = View.INVISIBLE
        view.addView(feedback)

        if (words.size == 1) wordDetail(words[0])
        else if (words.size > 1) {
            view.addView(a.heading(tr("Word by word", "Kelime kelime")))
            for (t in words.distinctBy { it.text + it.py }) view.addView(wordRow(t))
        }
    }

    private fun say() {
        a.ear.toggle({ st, lv ->
            level.visibility = if (st == Ear.State.RECORDING) View.VISIBLE else View.INVISIBLE
            level.level = lv
            sayPill.text = when (st) {
                Ear.State.RECORDING -> tr("Listening… tap to stop", "Dinliyor… durdurmak için dokun")
                Ear.State.THINKING -> tr("Checking…", "İnceleniyor…")
                else -> tr("Say it", "Söyle")
            }
            sayPill.background = ripple(a.outline(a.dpf(20f), if (st == Ear.State.RECORDING) C.REC else C.ACCENT))
            sayPill.setTextColor(if (st == Ear.State.RECORDING) C.REC else C.ACCENT)
        }) { h -> showHeard(h, strict = true) }
    }

    /** Shows how a recording compares with this text. [strict]: the learner was reading it (see [Feedback.view]). */
    fun showHeard(h: Heard?, strict: Boolean): Check? {
        feedback.removeAllViews()
        if (h == null) {
            feedback.addView(a.text(tr("Nothing was heard. Tap and speak after the button turns red.", "Bir şey duyulmadı. Düğme kırmızı olunca konuşun."), 14f, C.DIM, lines = 3).pad(20, 8, 20, 0))
            return null
        }
        val check = h.check(Pinyin.spoken(tokens))
        val col = a.column()
        if (strict && h.text.isNotEmpty() && h.text != whole.filter { Data.isHan(it) })
            col.addView(a.text(tr("Written down as: ", "Yazıya dökülen: ") + h.text, 13f, C.LABEL, lines = 2).pad(20, 8, 20, 0))
        col.addView(Feedback.view(a, check, h, strict).apply { setPadding(0, a.dp(8), 0, 0) })
        feedback.addView(col)
        return check
    }

    private fun wordRow(t: Token): View {
        val left = a.text(t.text, 19f, C.TEXT).apply { minWidth = a.dp(64) }
        val mid = a.column(
            a.text(Pinyin.markAll(t.py), 13.5f, C.DIM),
            a.text(Data.gloss(t.text).ifEmpty { tr("not in the dictionary", "sözlükte yok") }, 13.5f, C.LABEL, lines = 2),
        )
        return a.row(left, mid.apply { layoutParams = LinearLayout.LayoutParams(0, WRAP, 1f) }, a.text("›", 18f, C.FAINT)).apply {
            minimumHeight = a.dp(54)
            setPadding(a.dp(20), a.dp(8), a.dp(20), a.dp(8))
            background = ripple(null, ColorDrawable(-1))
            setOnClickListener { Detail.show(a, listOf(t), null) }
        }
    }

    private fun wordDetail(t: Token) {
        val w = Data.word(t.text)
        val lvl = Levels.of(t.text)
        if (w != null) {
            view.addView(a.heading(if (lvl > 0) tr("Meaning", "Anlam") + "  ·  " + Data.LEVELS[lvl - 1] else tr("Meaning", "Anlam")))
            // the reading used here first, then the word's other readings
            for (r in w.readings.sortedBy { it.py != t.py }) {
                view.addView(a.text(Pinyin.markAll(r.py), 13.5f, if (r.py == t.py) C.ACCENT else C.DIM).pad(20, 6, 20, 0))
                view.addView(a.text(r.defs, 15f, C.TEXT, lines = 0).apply { setPadding(a.dp(20), a.dp(2), a.dp(20), a.dp(4)); setLineSpacing(a.dpf(2f), 1f) })
            }
        }
        val chars = t.text.filter { Data.isHan(it) }.toList().distinct()
        if (chars.isEmpty()) return
        view.addView(a.heading(if (chars.size == 1) tr("The character", "Karakter") else tr("Its characters", "Karakterleri")))
        for (c in chars) view.addView(charCard(c, single = t.text.length == 1))
    }

    private fun charCard(c: Char, single: Boolean): View {
        val h = Data.hanzi(c)
        val card = a.column().apply { background = a.outline(a.dpf(12f)); setPadding(a.dp(14), a.dp(14), a.dp(14), a.dp(12)) }
        val strokes = StrokeView(a).apply { set(h); contentDescription = tr("Stroke order: tap to replay", "Yazım sırası: yinelemek için dokun") }
        val info = a.column()
        info.addView(a.row(a.text(c.toString(), 22f, C.TEXT), a.text("  " + (h?.pinyin?.joinToString(", ") ?: ""), 14f, C.DIM)))
        info.addView(a.text(h?.meaning ?: Data.gloss(c.toString()), 14f, C.TEXT, lines = 3).apply { setPadding(0, a.dp(4), 0, 0) })
        val n = h?.strokes?.size ?: 0
        val facts = ArrayList<String>()
        if (n > 0) facts.add(if (n == 1) tr("1 stroke", "1 çizgi") else tr("$n strokes", "$n çizgi"))
        if (!h?.radical.isNullOrEmpty()) facts.add(tr("radical ", "kök ") + h!!.radical)
        info.addView(a.text(facts.joinToString("  ·  "), 12.5f, C.LABEL).apply { setPadding(0, a.dp(4), 0, 0) })
        card.addView(a.row(strokes.apply { layoutParams = LinearLayout.LayoutParams(a.dp(92), a.dp(92)) },
            info.apply { layoutParams = LinearLayout.LayoutParams(0, WRAP, 1f).apply { leftMargin = a.dp(14) } }).apply { gravity = Gravity.TOP })
        if (h != null) {
            origin(h)?.let { card.addView(a.text(it, 13.5f, C.DIM, lines = 0).apply { setPadding(0, a.dp(10), 0, 0); setLineSpacing(a.dpf(2f), 1f) }) }
            val parts = h.parts.filter { Data.hanzi(it) != null }
            if (parts.isNotEmpty()) {
                val flow = Flow(a, a.dp(6), a.dp(6)).apply { setPadding(0, a.dp(10), 0, 0) }
                for (p in parts) {
                    val m = Data.hanzi(p)?.meaning?.split(Regex("[,;]"))?.firstOrNull()?.trim().orEmpty()
                    flow.addView(a.text("$p  $m", 13f, C.DIM).apply {
                        setPadding(a.dp(10), a.dp(6), a.dp(10), a.dp(6)); maxWidth = a.dp(220)
                        background = ripple(a.outline(a.dpf(16f), C.OUTLINE_BTN))
                        setOnClickListener { Detail.show(a, listOf(Token(p.toString(), Data.hanzi(p)?.pinyin?.firstOrNull()?.let { Pinyin.number(it) } ?: "")), null) }
                    })
                }
                card.addView(flow)
            }
        }
        if (!single) { card.isClickable = true }
        return FrameLayout(a).apply { setPadding(a.dp(16), a.dp(4), a.dp(16), a.dp(6)); addView(card) }
    }

    /** Where the character comes from, in a sentence. The hints are English notes from the source data. */
    private fun origin(h: Data.Hanzi): String? {
        fun part(s: String) = s.firstOrNull()?.let { c -> Data.hanzi(c)?.meaning?.split(Regex("[,;]"))?.firstOrNull()?.trim()?.let { "$s ($it)" } } ?: s
        fun sound(s: String) = s.firstOrNull()?.let { c -> Data.hanzi(c)?.pinyin?.firstOrNull()?.let { "$s ($it)" } } ?: s
        val hint = h.hint.trim()
        return when (h.originType) {
            "pictophonetic" -> {
                val sem = h.semantic; val ph = h.phonetic
                when {
                    sem.isNotEmpty() && ph.isNotEmpty() -> tr("Meaning + sound: ${part(sem)} hints at the meaning, ${sound(ph)} gives the sound.", "Anlam + ses: ${part(sem)} anlama işaret eder, ${sound(ph)} sesi verir.")
                    sem.isNotEmpty() -> tr("Meaning + sound: ${part(sem)} hints at the meaning.", "Anlam + ses: ${part(sem)} anlama işaret eder.")
                    ph.isNotEmpty() -> tr("Meaning + sound: ${sound(ph)} gives the sound.", "Anlam + ses: ${sound(ph)} sesi verir.")
                    else -> hint.ifEmpty { null }
                }
            }
            "ideographic" -> if (hint.isEmpty()) null else tr("Built from meanings: ", "Anlamlardan kurulu: ") + hint
            "pictographic" -> if (hint.isEmpty()) null else tr("A picture: ", "Bir resim: ") + hint
            else -> hint.ifEmpty { null }
        }
    }
}

/** Which level's word list a word is on (1-6), 0 = none. */
object Levels {
    private var map: HashMap<String, Int>? = null
    fun of(w: String): Int {
        val m = map ?: HashMap<String, Int>().also { m -> for (i in Data.library) if (i.cat == "hsk") m.putIfAbsent(i.hanzi, i.level); map = m }
        return m[w] ?: 0
    }
}

/** A [Breakdown] in a bottom sheet (same look as app.plain.ui.Sheet): opened from word chips, rows and library entries. */
object Detail {
    fun show(a: TabActivity, tokens: List<Token>, english: String?): Dialog {
        val d = Dialog(a)
        val root = LinearLayout(a).apply {
            orientation = LinearLayout.VERTICAL
            background = GradientDrawable().apply {
                setColor(C.BG)
                val r = a.dpf(22f)
                cornerRadii = floatArrayOf(r, r, r, r, 0f, 0f, 0f, 0f)
                setStroke(a.dp(1), C.OUTLINE_BTN)
            }
        }
        root.addView(View(a).apply { background = GradientDrawable().apply { setColor(app.plain.theme.PlainTheme.tone(0xFF4A4A4A.toInt())); cornerRadius = a.dpf(2f) } },
            LinearLayout.LayoutParams(a.dp(36), a.dp(4)).apply { gravity = Gravity.CENTER_HORIZONTAL; topMargin = a.dp(10); bottomMargin = a.dp(8) })
        val scroll = object : ScrollView(a) {
            override fun onMeasure(w: Int, h: Int) {
                var max = (resources.displayMetrics.heightPixels * 0.85f).toInt()
                if (MeasureSpec.getMode(h) != MeasureSpec.UNSPECIFIED) max = minOf(max, MeasureSpec.getSize(h))
                super.onMeasure(w, MeasureSpec.makeMeasureSpec(max.coerceAtLeast(0), MeasureSpec.AT_MOST))
            }
        }.apply { isVerticalScrollBarEnabled = false; overScrollMode = View.OVER_SCROLL_NEVER }
        val b = Breakdown(a, tokens, english)
        b.view.setPadding(0, 0, 0, a.dp(18))
        scroll.addView(b.view)
        root.addView(scroll)
        d.requestWindowFeature(Window.FEATURE_NO_TITLE)
        d.setContentView(root)
        d.setCanceledOnTouchOutside(true)
        d.setOnDismissListener { a.ear.cancel(); Speech.stopSpeaking() }
        d.window?.apply {
            setBackgroundDrawable(ColorDrawable(0))
            setGravity(Gravity.BOTTOM)
            setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            setDimAmount(0.65f)
            setWindowAnimations(android.R.style.Animation_InputMethod)
            navigationBarColor = C.BG
        }
        if (!a.isFinishing && !a.isDestroyed) try { d.show() } catch (_: Exception) {}
        return d
    }
}
