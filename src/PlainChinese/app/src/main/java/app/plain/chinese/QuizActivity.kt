package app.plain.chinese

import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import app.plain.hub.Hub
import app.plain.ui.Ic
import app.plain.ui.Sheet

/**
 * Quiz tab. Pick a level, a topic, words / sentences and a mode:
 *  - Meaning: see the Chinese, pick what it means.   - Chinese: see the meaning, pick the Chinese.
 *  - Listen: hear it, pick what it means.            - Speak: say it; sounds and tones are checked (see [Heard.check]).
 * Missed entries are listed at the end.
 */
class QuizActivity : TabActivity() {
    private enum class Mode { MEANING, CHINESE, LISTEN, SPEAK }

    private var level = 1
    private var cat = "all"
    private var kind = 0            // 0 words, 1 sentences, 2 both
    private var mode = Mode.MEANING
    private var count = 10

    private var questions: List<Data.Item> = emptyList()
    private var pool: List<Data.Item> = emptyList()
    private var index = 0
    private var right = 0
    private var answered = false
    private var firstTry = true
    private val missed = ArrayList<Data.Item>()
    private var running = false

    private lateinit var content: LinearLayout
    private lateinit var scroll: ScrollView
    private var bar: LinearLayout? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Hub.gate(this, "quiz")) { finish(); return }
        level = Prefs.get(this, "quiz_level", 1); cat = Prefs.getS(this, "quiz_cat", "all"); kind = Prefs.get(this, "quiz_kind", 0)
        mode = Mode.entries[Prefs.get(this, "quiz_mode", 0).coerceIn(0, 3)]; count = Prefs.get(this, "quiz_count", 10)
        content = column()
        scroll = ScrollView(this).apply { isVerticalScrollBarEnabled = false; isFillViewport = true; addView(content) }
        setContentView(Hub.wrap(this, "quiz", scroll))
        Hub.titleEnd(this)?.addView(icon(R.drawable.ic_more, tr("Menu", "Menü"), C.DIM) { menu() })
        bar = Hub.bar(this)
        Data.whenReady(this) { setup() }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (running) { ear.cancel(); Speech.stopSpeaking(); setup() } else @Suppress("DEPRECATION") super.onBackPressed()
    }

    // ---- choosing ---------------------------------------------------------------------------------------------------

    private fun setup() {
        running = false
        Hub.setTitle(this, null); Hub.setBack(this, null)
        content.removeAllViews(); content.gravity = Gravity.TOP
        fun group(title: String, labels: List<String>, selected: Int, onPick: (Int) -> Unit) {
            content.addView(heading(title))
            val flow = Flow(this, dp(8), dp(8)).apply { setPadding(dp(18), dp(2), dp(18), dp(2)) }
            val views = ArrayList<TextView>()
            labels.forEachIndexed { i, l ->
                val p = pill(l) { views.forEachIndexed { k, v -> v.choose(k == i) }; onPick(i) }
                p.choose(i == selected); views.add(p); flow.addView(p)
            }
            content.addView(flow)
        }
        group(tr("Level", "Seviye"), Data.LEVELS, level - 1) { level = it + 1; Prefs.set(this, "quiz_level", level) }
        val cats = listOf("all") + Data.CATS
        group(tr("Topic", "Konu"), cats.map { if (it == "all") tr("Everything", "Hepsi") else if (it == "hsk") tr("Full word list", "Tam kelime listesi") else catName(it) },
            cats.indexOf(cat).coerceAtLeast(0)) { cat = cats[it]; Prefs.setS(this, "quiz_cat", cat) }
        group(tr("Ask about", "Sorulacak"), listOf(tr("Words", "Kelimeler"), tr("Sentences", "Cümleler"), tr("Both", "İkisi de")), kind) { kind = it; Prefs.set(this, "quiz_kind", kind) }
        group(tr("How", "Nasıl"), listOf(tr("Pick the meaning", "Anlamı seç"), tr("Pick the Chinese", "Çincesini seç"), tr("Listen and pick", "Dinle ve seç"), tr("Speak it", "Söyle")),
            mode.ordinal) { mode = Mode.entries[it]; Prefs.set(this, "quiz_mode", it) }
        val counts = listOf(10, 20, 40)
        group(tr("Questions", "Soru sayısı"), counts.map { it.toString() }, counts.indexOf(count).coerceAtLeast(0)) { count = counts[it]; Prefs.set(this, "quiz_count", count) }
        content.addView(View(this), LinearLayout.LayoutParams(1, dp(16)))
        setBar(pill(tr("Start", "Başla"), C.ACCENT, C.ACCENT) { start(null) })
    }

    private fun setBar(vararg views: View) {
        val b = bar ?: return
        b.removeAllViews()
        views.forEachIndexed { i, v -> b.addView(v, LinearLayout.LayoutParams(0, dp(44), 1f).apply { if (i > 0) marginStart = dp(8) }) }
    }

    private fun candidates(): List<Data.Item> = Data.library.filter {
        it.level == level && (cat == "all" || it.cat == cat) && (kind == 2 || it.sentence == (kind == 1))
    }.distinctBy { it.hanzi }

    private fun start(only: List<Data.Item>?) {
        val c = candidates()
        // wrong answers are drawn from the whole level, so even a small topic has enough of them
        pool = Data.library.filter { it.level == level }.distinctBy { it.hanzi }
        val from = only ?: c
        if (from.isEmpty() || pool.size < 4) {
            toast(if (kind == 1 && cat == "hsk") tr("The full word list has no sentences. Pick Words or another topic.", "Tam kelime listesinde cümle yok. Kelimeler'i ya da başka konu seçin.")
                else tr("Nothing to ask with these choices.", "Bu seçimlerle sorulacak bir şey yok."))
            return
        }
        questions = from.shuffled().take(if (only != null) only.size else count)
        index = 0; right = 0; missed.clear(); running = true
        Hub.setBack(this) { ear.cancel(); Speech.stopSpeaking(); setup() }
        ask()
    }

    // ---- asking -----------------------------------------------------------------------------------------------------

    private fun ask() {
        val q = questions[index]
        answered = false; firstTry = true
        ear.cancel(); Speech.stopSpeaking()
        Hub.setTitle(this, "${index + 1} / ${questions.size}")
        content.removeAllViews(); content.gravity = Gravity.TOP
        scroll.scrollTo(0, 0)
        when (mode) {
            Mode.SPEAK -> askSpeak(q)
            else -> askPick(q)
        }
    }

    private fun prompt(q: Data.Item, chinese: Boolean): View {
        val col = column().apply { gravity = Gravity.CENTER_HORIZONTAL; setPadding(dp(20), dp(22), dp(20), dp(18)) }
        if (chinese) {
            if (Prefs.get(this, "quiz_pinyin", 1) == 1) col.addView(text(q.pinyin, 14f, C.DIM, lines = 0).apply { gravity = Gravity.CENTER })
            col.addView(text(q.hanzi, if (q.hanzi.length <= 4) 40f else if (q.hanzi.length <= 12) 26f else 21f, C.TEXT, lines = 0).apply { gravity = Gravity.CENTER; setPadding(0, dp(6), 0, 0) })
        } else col.addView(text(q.en, 20f, C.TEXT, lines = 0).apply { gravity = Gravity.CENTER })
        return col
    }

    private fun askPick(q: Data.Item) {
        val showChinese = mode == Mode.MEANING
        val reveal = FrameLayout(this)
        when (mode) {
            Mode.LISTEN -> {
                val play = icon(R.drawable.ic_volume, tr("Play again", "Yeniden çal"), C.ACCENT) { Speech.speak(q.hanzi, Prefs.slow(this)) }.apply {
                    background = ripple(ring(C.ACCENT), ring(C.BG)); setPadding(dp(22), dp(22), dp(22), dp(22))
                    setOnLongClickListener { Speech.speak(q.hanzi, !Prefs.slow(this@QuizActivity)); true }
                }
                content.addView(FrameLayout(this).apply { setPadding(0, dp(26), 0, dp(10)); addView(play, FrameLayout.LayoutParams(dp(84), dp(84), Gravity.CENTER)) })
                content.addView(text(tr("Tap to hear it again; hold for the other speed.", "Yeniden duymak için dokunun; diğer hız için basılı tutun."), 12.5f, C.LABEL, lines = 2).apply { gravity = Gravity.CENTER; setPadding(dp(20), 0, dp(20), dp(8)) })
                Speech.speak(q.hanzi, Prefs.slow(this))
            }
            else -> content.addView(prompt(q, showChinese))
        }
        content.addView(reveal)
        // three wrong answers of the same kind (word / sentence), none looking like the right one
        val wrong = pool.filter { it.sentence == q.sentence && it.hanzi != q.hanzi && it.en != q.en }.shuffled().take(3)
        val options = (wrong + q).shuffled()
        val views = ArrayList<TextView>()
        val chineseOptions = mode == Mode.CHINESE
        for (o in options) {
            val label = if (chineseOptions) o.hanzi else o.en
            val v = text(label, if (chineseOptions) 19f else 15.5f, C.TEXT, lines = 4).apply {
                minHeight = dp(56); gravity = Gravity.CENTER_VERTICAL
                setPadding(dp(16), dp(10), dp(16), dp(10))
                background = ripple(outline(dpf(12f), C.OUTLINE_BTN))
            }
            v.setOnClickListener {
                if (answered) return@setOnClickListener
                answered = true
                val ok = o === q
                if (ok) right++ else missed.add(q)
                views.forEachIndexed { k, t ->
                    val isRight = options[k] === q
                    if (isRight) { t.background = outline(dpf(12f), C.GREEN); t.setTextColor(C.GREEN) }
                    else if (options[k] === o) { t.background = outline(dpf(12f), C.RED); t.setTextColor(C.RED) }
                    else t.setTextColor(C.FAINT)
                    // after answering, every option shows both sides: that is where the learning is
                    t.text = if (chineseOptions) options[k].hanzi + "\n" + options[k].pinyin + "  ·  " + options[k].en else options[k].en + "\n" + options[k].hanzi + "  " + options[k].pinyin
                }
                if (mode == Mode.LISTEN) reveal.addView(prompt(q, true))
                if (mode != Mode.LISTEN) Speech.speak(q.hanzi, Prefs.slow(this))
                nextBar()
            }
            views.add(v)
            content.addView(v, LinearLayout.LayoutParams(MATCH, WRAP).apply { leftMargin = dp(16); rightMargin = dp(16); topMargin = dp(8) })
        }
        content.addView(View(this), LinearLayout.LayoutParams(1, dp(16)))
        setBar(pill(tr("Skip", "Geç")) { if (!answered) { missed.add(q); next() } })
    }

    private fun askSpeak(q: Data.Item) {
        content.addView(text(tr("Say this aloud. Tap Listen first if you like.", "Bunu sesli söyleyin. İsterseniz önce Dinle'ye dokunun."), 13f, C.LABEL, lines = 2).pad(20, 14, 20, 4))
        val result = FrameLayout(this)
        val mic = ImageView(this)
        val status = text(tr("Tap the mic and speak", "Mikrofona dokunup konuşun"), 13.5f, C.DIM, lines = 2).apply { gravity = Gravity.CENTER }
        val level = LevelView(this)
        content.addView(Breakdown(this, q.tokens, q.en, headOnly = true).view)
        content.addView(row(pill(tr("Listen", "Dinle")) { Speech.speak(q.hanzi, Prefs.slow(this)) }.apply { setOnLongClickListener { Speech.speak(q.hanzi, !Prefs.slow(this@QuizActivity)); true } }).apply { setPadding(dp(20), dp(10), dp(20), dp(4)) })
        content.addView(result)
        content.addView(View(this), LinearLayout.LayoutParams(1, dp(16)))
        fun listen() {
            ear.toggle({ st, lv ->
                val rec = st == Ear.State.RECORDING
                mic.tint(if (rec) C.REC else C.ACCENT)
                mic.setImageResource(if (rec) R.drawable.ic_stop else Ic.MIC)
                mic.background = ripple(ring(if (rec) C.REC else C.ACCENT), ring(C.BG))
                level.visibility = if (rec) View.VISIBLE else View.INVISIBLE; level.level = lv
                status.text = when (st) {
                    Ear.State.RECORDING -> tr("Listening…", "Dinliyor…")
                    Ear.State.THINKING -> tr("Checking…", "İnceleniyor…")
                    else -> tr("Tap the mic to try again", "Yeniden denemek için mikrofona dokunun")
                }
            }) { h ->
                result.removeAllViews()
                if (h == null) { result.addView(text(tr("Nothing was heard.", "Bir şey duyulmadı."), 14f, C.DIM).pad(20, 8, 20, 0)); return@toggle }
                val check = h.check(Pinyin.spoken(q.tokens))
                val col = column()
                if (h.text.isNotEmpty() && h.text != q.hanzi.filter { Data.isHan(it) }) col.addView(text(tr("Written down as: ", "Yazıya dökülen: ") + h.text, 13f, C.LABEL, lines = 2).pad(20, 8, 20, 0))
                col.addView(Feedback.view(this, check, h, strict = true).apply { setPadding(0, dp(8), 0, 0) })
                result.addView(col)
                if (firstTry) { if (check.passed) right++ else missed.add(q) }
                firstTry = false
                answered = true
                speakBar(mic, status, level, ::listen, done = true)
            }
        }
        mic.apply {
            setImageResource(Ic.MIC); tint(C.ACCENT); contentDescription = tr("Speak", "Konuş")
            setPadding(dp(11), dp(11), dp(11), dp(11)); background = ripple(ring(C.ACCENT), ring(C.BG)); setOnClickListener { listen() }
        }
        speakBar(mic, status, level, ::listen, done = false)
    }

    private fun speakBar(mic: ImageView, status: TextView, level: LevelView, listen: () -> Unit, done: Boolean) {
        val b = bar ?: return
        b.removeAllViews()
        val mid = column(status, level.apply { visibility = View.INVISIBLE }).apply { gravity = Gravity.CENTER }
        (level.parent as? LinearLayout)?.let { level.layoutParams = LinearLayout.LayoutParams(MATCH, dp(2)).apply { topMargin = dp(4) } }
        b.addView(mic, LinearLayout.LayoutParams(dp(44), dp(44)))
        b.addView(mid, LinearLayout.LayoutParams(0, WRAP, 1f).apply { marginStart = dp(10); marginEnd = dp(10) })
        val last = index == questions.size - 1
        b.addView(pill(if (done) (if (last) tr("Finish", "Bitir") else tr("Next", "Sonraki")) else tr("Skip", "Geç"), if (done) C.ACCENT else C.TEXT, if (done) C.ACCENT else C.OUTLINE_BTN) {
            if (!answered) missed.add(questions[index])
            next()
        }, LinearLayout.LayoutParams(WRAP, dp(44)))
    }

    private fun nextBar() {
        val last = index == questions.size - 1
        setBar(pill(if (last) tr("Finish", "Bitir") else tr("Next", "Sonraki"), C.ACCENT, C.ACCENT) { next() })
    }

    private fun next() {
        ear.cancel(); Speech.stopSpeaking()
        if (index + 1 >= questions.size) finishQuiz() else { index++; ask() }
    }

    // ---- result -----------------------------------------------------------------------------------------------------

    private fun finishQuiz() {
        running = false
        Hub.setTitle(this, tr("Result", "Sonuç")); Hub.setBack(this) { setup() }
        content.removeAllViews(); content.gravity = Gravity.TOP
        content.addView(text("$right / ${questions.size}", 46f, if (right == questions.size) C.GREEN else C.TEXT).apply {
            gravity = Gravity.CENTER; typeface = android.graphics.Typeface.create("sans-serif-light", android.graphics.Typeface.NORMAL)
            fontFeatureSettings = "tnum"; setPadding(0, dp(28), 0, dp(4))
        })
        content.addView(text(Data.LEVELS[level - 1] + "  ·  " + (if (cat == "all") tr("Everything", "Hepsi") else catName(cat)), 13f, C.LABEL).apply { gravity = Gravity.CENTER })
        val m = missed.distinctBy { it.hanzi }
        if (m.isNotEmpty()) {
            content.addView(heading(tr("To go over", "Tekrar edilecekler")))
            for (i in m) content.addView(row(
                column(text(i.hanzi, 18f, C.TEXT, lines = 3), text(i.pinyin, 12.5f, C.DIM, lines = 2), text(i.en, 13f, C.LABEL, lines = 2)).apply { layoutParams = LinearLayout.LayoutParams(0, WRAP, 1f) },
                text("›", 18f, C.FAINT),
            ).apply {
                minimumHeight = dp(54); setPadding(dp(20), dp(8), dp(20), dp(8))
                background = ripple(null, android.graphics.drawable.ColorDrawable(-1))
                setOnClickListener { Detail.show(this@QuizActivity, i.tokens, i.en) }
            })
        }
        content.addView(View(this), LinearLayout.LayoutParams(1, dp(16)))
        if (m.isNotEmpty()) setBar(pill(tr("Missed only", "Yalnız yanlışlar")) { start(m) }, pill(tr("New round", "Yeni tur"), C.ACCENT, C.ACCENT) { start(null) })
        else setBar(pill(tr("Change", "Değiştir")) { setup() }, pill(tr("New round", "Yeni tur"), C.ACCENT, C.ACCENT) { start(null) })
    }

    private fun menu() {
        val s = Sheet(this, C.ACCENT).header(tr("Quiz", "Sınav"), tr("In Speak it, a round counts your first try at each entry; you can retry as often as you like.",
            "Söyle'de her girdi için ilk denemeniz sayılır; istediğiniz kadar yeniden deneyebilirsiniz."))
            .section(null)
            .toggle(Ic.EYE, tr("Show pinyin in questions", "Sorularda pinyin göster"), Prefs.get(this, "quiz_pinyin", 1) == 1) { Prefs.set(this, "quiz_pinyin", if (it) 1 else 0) }
        commonRows(s).show()
    }
}
