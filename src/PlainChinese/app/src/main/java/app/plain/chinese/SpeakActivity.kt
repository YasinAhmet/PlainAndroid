package app.plain.chinese

import android.content.Context
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import app.plain.hub.Hub
import app.plain.ui.Ic
import app.plain.ui.Sheet

/**
 * Speak tab: say something (mic) or type Chinese, and get it taken apart word by word; "Listen" speaks it, "Say it"
 * checks your pronunciation of it. After a recording the result also shows how your voice's pitch moved on every
 * syllable, so a tone the recogniser quietly "fixed" still shows.
 */
class SpeakActivity : TabActivity() {
    private lateinit var content: LinearLayout
    private lateinit var scroll: ScrollView
    private lateinit var field: EditText
    private lateinit var mic: ImageView
    private lateinit var status: TextView
    private lateinit var level: LevelView
    private var shownText = ""

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Hub.gate(this, "speak")) { finish(); return }
        content = column()
        scroll = ScrollView(this).apply { isVerticalScrollBarEnabled = false; addView(content); isFillViewport = true }
        status = text("", 14f, C.REC, lines = 2).apply { setPadding(dp(20), dp(8), dp(20), dp(4)); visibility = View.GONE }
        level = LevelView(this).apply { visibility = View.GONE }
        val root = column(scroll.apply { layoutParams = LinearLayout.LayoutParams(MATCH, 0, 1f) }, status,
            level.apply { layoutParams = LinearLayout.LayoutParams(MATCH, dp(2)).apply { leftMargin = dp(20); rightMargin = dp(20); bottomMargin = dp(6) } })
        setContentView(Hub.wrap(this, "speak", root))
        Hub.setTitle(this, null)

        Hub.titleEnd(this)?.addView(icon(R.drawable.ic_more, tr("Menu", "Menü"), C.DIM) { menu() })
        Hub.bar(this)?.let { bar ->
            field = EditText(this).apply {
                hint = tr("Type Chinese, or tap the mic", "Çince yazın ya da mikrofona dokunun")
                setHintTextColor(C.LABEL)
                setTextColor(C.TEXT)
                textSize = 15f
                maxLines = 3
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
                imeOptions = EditorInfo.IME_ACTION_GO
                setRawInputType(InputType.TYPE_CLASS_TEXT)
                minHeight = dp(44)
                setPadding(dp(16), dp(10), dp(16), dp(10))
                background = outline(dpf(22f), C.OUTLINE_BTN)
                setOnEditorActionListener { _, id, _ -> if (id == EditorInfo.IME_ACTION_GO || id == EditorInfo.IME_ACTION_DONE) { typed(); true } else false }
            }
            mic = icon(Ic.MIC, tr("Speak", "Konuş"), C.ACCENT) { listen() }.apply { background = ripple(ring(C.ACCENT), ring(C.BG)) }
            bar.addView(field, LinearLayout.LayoutParams(0, WRAP, 1f))
            bar.addView(mic, LinearLayout.LayoutParams(dp(44), dp(44)).apply { marginStart = dp(8) })
        }
        empty()
        Data.whenReady(this) { savedInstanceState?.getString("text")?.let { if (it.isNotEmpty()) show(it, null) } }
        selfTest(intent)
    }

    override fun onNewIntent(intent: android.content.Intent) { super.onNewIntent(intent); selfTest(intent) }

    /** Test builds only (adb: --es selftest "你好"): the voice speaks the text and the app listens to that. */
    private fun selfTest(i: android.content.Intent?) {
        val t = i?.getStringExtra("selftest") ?: return
        if (applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE == 0) return
        status.visibility = View.VISIBLE; status.text = "self test…"
        Speech.selfTest(t) { h -> status.visibility = View.GONE; Data.whenReady(this) { heard(h) } }
    }

    override fun onSaveInstanceState(out: Bundle) { super.onSaveInstanceState(out); out.putString("text", shownText) }

    private fun empty() {
        content.removeAllViews()
        content.gravity = Gravity.CENTER
        content.addView(text(tr("Tap the mic and speak Chinese, or type it below.\nYou get every word's meaning, where its characters come from, and how your tones really sounded.",
            "Mikrofona dokunup Çince konuşun ya da aşağıya yazın.\nHer kelimenin anlamını, karakterlerinin kökenini ve tonlarınızın gerçekte nasıl çıktığını görürsünüz."), 14f, C.LABEL, lines = 0).apply {
            gravity = Gravity.CENTER; setPadding(dp(36), 0, dp(36), 0); setLineSpacing(dpf(3f), 1f)
        })
    }

    private fun typed() {
        val t = field.text.toString().trim()
        if (t.isEmpty()) return
        (getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager).hideSoftInputFromWindow(field.windowToken, 0)
        if (t.none { Data.isHan(it) }) { toast(tr("Type Chinese characters here. To find a word by its meaning, search in Library.", "Buraya Çince karakter yazın. Anlamdan kelime bulmak için Kitaplık'ta arayın.")); return }
        Data.whenReady(this) { show(t, null) }
    }

    private fun listen() {
        ear.toggle({ st, lv ->
            val rec = st == Ear.State.RECORDING
            mic.tint(if (rec) C.REC else C.ACCENT)
            mic.setImageResource(if (rec) R.drawable.ic_stop else Ic.MIC)
            mic.background = ripple(ring(if (rec) C.REC else C.ACCENT), ring(C.BG))
            level.visibility = if (rec) View.VISIBLE else View.GONE
            level.level = lv
            status.visibility = if (st == Ear.State.IDLE) View.GONE else View.VISIBLE
            status.setTextColor(if (rec) C.REC else C.DIM)
            status.text = if (rec) tr("Listening… it stops by itself when you finish.", "Dinliyor… bitirdiğinizde kendiliğinden durur.") else tr("Working it out…", "Çözümleniyor…")
        }) { h -> Data.whenReady(this) { heard(h) } }
    }

    private fun heard(h: Heard?) {
        if (h == null || (h.text.isEmpty() && h.syls.isEmpty())) { toast(tr("Nothing was heard.", "Bir şey duyulmadı.")); return }
        if (h.text.isEmpty()) {
            // no words recognised, but sounds were: show them as they are
            content.removeAllViews(); content.gravity = Gravity.TOP
            content.addView(heading(tr("Sounds heard", "Duyulan sesler")))
            content.addView(text(h.syls.joinToString(" ") { Pinyin.mark(it.base + (if (it.pitchTone in 1..4 && it.sure >= Heard.SURE) it.pitchTone else 5)) }, 22f, C.TEXT, lines = 0).pad(20, 4, 20, 8))
            content.addView(text(tr("No words could be made out of this. Try a whole phrase, a little slower.", "Bundan kelime çıkarılamadı. Biraz daha yavaş, tam bir ifade deneyin."), 14f, C.LABEL, lines = 0).pad(20, 0, 20, 0))
            shownText = ""
            return
        }
        field.setText(h.text)
        show(h.text, h)
    }

    private fun show(textIn: String, h: Heard?) {
        shownText = textIn
        content.removeAllViews(); content.gravity = Gravity.TOP
        val b = Breakdown(this, Data.segment(textIn), null)
        content.addView(b.view.apply { setPadding(0, dp(8), 0, dp(24)) })
        if (h != null) b.showHeard(h, strict = false)
        scroll.scrollTo(0, 0)
    }

    private fun menu() {
        val s = Sheet(this, C.ACCENT).header(tr("Speak", "Konuş"), tr("Mic: say anything in Chinese. Field: type or paste Chinese. Hold Listen for the other speed.",
            "Mikrofon: Çince bir şey söyleyin. Alan: Çince yazın ya da yapıştırın. Diğer hız için Dinle'ye basılı tutun."))
        if (shownText.isNotEmpty()) s.section(null).item(Ic.CLOSE, tr("Clear", "Temizle")) { field.setText(""); shownText = ""; empty() }
        commonRows(s).show()
    }
}
