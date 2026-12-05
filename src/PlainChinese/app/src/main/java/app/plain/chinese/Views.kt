package app.plain.chinese

import android.app.Activity
import android.content.Context
import android.graphics.Canvas
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PathMeasure
import android.os.SystemClock
import android.text.SpannableString
import android.text.Spanned
import android.text.style.ForegroundColorSpan
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import kotlin.math.max
import kotlin.math.min

/**
 * One syllable's pitch: the speaker's own line, drawn over the dotted shape the tone should have. Height = the
 * speaker's range (bottom = their lowest, top = their highest).
 */
class ContourView(c: Context) : View(c) {
    private var pts: FloatArray? = null
    private var lo = 0f; private var hi = 1f
    private var ideal = 0
    private var color = C.TEXT
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND; strokeWidth = c.dpf(2f) }
    private val ghost = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND; strokeWidth = c.dpf(1.5f); color = C.FAINT
        pathEffect = DashPathEffect(floatArrayOf(c.dpf(2f), c.dpf(3f)), 0f)
    }
    private val path = Path()

    /** [tone]: the tone the syllable should have (0 = none drawn); [contour]: what the voice did (null = nothing heard). */
    fun set(contour: Pitch.Contour?, range: Pitch.Range?, tone: Int, lineColor: Int) {
        pts = contour?.pts; ideal = tone; color = lineColor
        if (range != null) { val span = max(range.hi - range.lo, 5f); lo = range.lo - span * 0.15f; hi = range.lo + span * 1.15f }
        invalidate()
    }

    override fun onDraw(cv: Canvas) {
        val w = width.toFloat(); val h = height.toFloat()
        val m = context.dpf(4f)
        fun y5(level: Float) = h - m - (level - 1f) / 4f * (h - 2 * m)      // the 1-5 scale tones are described on
        val shape = IDEAL.getOrNull(ideal)
        if (shape != null) {
            path.reset()
            for ((i, v) in shape.withIndex()) { val x = m + i * (w - 2 * m) / (shape.size - 1); if (i == 0) path.moveTo(x, y5(v)) else path.lineTo(x, y5(v)) }
            cv.drawPath(path, ghost)
        }
        val p = pts ?: return
        path.reset()
        for (i in p.indices) {
            val x = m + i * (w - 2 * m) / (p.size - 1)
            val y = h - m - ((p[i] - lo) / (hi - lo)).coerceIn(0f, 1f) * (h - 2 * m)
            if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
        }
        line.color = color
        cv.drawPath(path, line)
    }

    private companion object {
        /** Tone shapes on the usual 1 (low) - 5 (high) scale: 1st 55, 2nd 35, 3rd 214, 4th 51. */
        val IDEAL = listOf(null, floatArrayOf(5f, 5f, 5f), floatArrayOf(3f, 3.6f, 5f), floatArrayOf(2f, 1f, 1.4f, 3.5f), floatArrayOf(5f, 3.2f, 1f))
    }
}

/**
 * A character drawn stroke by stroke in writing order, as centre lines (no filled shapes). Tap to draw it again.
 * The animation runs once and only while the view is on screen.
 */
class StrokeView(c: Context) : View(c) {
    private var strokes: List<FloatArray> = emptyList()
    private var t0 = 0L
    private val paths = ArrayList<Path>()
    private val pm = PathMeasure()
    private val part = Path()
    private val p = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND }

    init { setOnClickListener { replay() } }

    fun set(h: Data.Hanzi?) { strokes = h?.strokes ?: emptyList(); paths.clear(); replay() }

    fun replay() { t0 = SystemClock.uptimeMillis(); invalidate() }

    override fun onSizeChanged(w: Int, h: Int, ow: Int, oh: Int) { paths.clear() }

    override fun onDraw(cv: Canvas) {
        if (strokes.isEmpty()) return
        val size = min(width, height).toFloat()
        val s = size / 1024f
        if (paths.isEmpty()) for (st in strokes) paths.add(Path().apply {
            for (i in 0 until st.size / 2) { val x = st[i * 2] * s; val y = st[i * 2 + 1] * s; if (i == 0) moveTo(x, y) else lineTo(x, y) }
        })
        p.strokeWidth = max(size / 26f, context.dpf(1.5f))
        val pos = (SystemClock.uptimeMillis() - t0) / PER_STROKE
        val done = pos.toInt()
        for ((i, path) in paths.withIndex()) {
            when {
                i < done -> { p.color = C.TEXT; cv.drawPath(path, p) }
                i == done -> {
                    p.color = C.FAINT; cv.drawPath(path, p)
                    pm.setPath(path, false)
                    part.reset()
                    pm.getSegment(0f, pm.length * (pos - done), part, true)
                    p.color = C.ACCENT; cv.drawPath(part, p)
                }
                else -> { p.color = C.FAINT; cv.drawPath(path, p) }
            }
        }
        if (done < paths.size && isShown) postInvalidateOnAnimation()
    }

    private companion object { const val PER_STROKE = 420f }
}

/** A thin line whose length follows the microphone level while recording. */
class LevelView(c: Context) : View(c) {
    private val p = Paint().apply { color = C.REC }
    var level = 0f
        set(v) { field = v; invalidate() }

    override fun onDraw(cv: Canvas) {
        val w = width * level.coerceIn(0.02f, 1f)
        cv.drawRect((width - w) / 2f, 0f, (width + w) / 2f, height.toFloat(), p)
    }
}

/** The result of a pronunciation check as a view: one column per syllable, and a one-line summary on top. */
object Feedback {
    private fun colour(v: Verdict) = when (v) { Verdict.RIGHT -> C.GREEN; Verdict.WRONG -> C.RED; else -> C.DIM }

    /**
     * [strict]: the learner was reading a given text (a wrong syllable is a mistake). Otherwise the text came from the
     * recording itself, so only the tones and the spots where the two recognisers disagree are worth showing.
     */
    fun view(a: Activity, check: Check, heard: Heard, strict: Boolean): View {
        val col = a.column()
        val (msg, color) = summary(check, strict)
        col.addView(a.text(msg, 14f, color, lines = 3).apply { setPadding(a.dp(20), a.dp(4), a.dp(20), a.dp(8)) })
        val flow = Flow(a, a.dp(4), a.dp(10)).apply { setPadding(a.dp(16), 0, a.dp(16), 0) }
        for (m in check.marks) flow.addView(column(a, m, heard))
        col.addView(flow)
        if (check.unsure > 0 || !check.passed || !check.rangeKnown) col.addView(a.text(legend(check), 12.5f, C.LABEL, lines = 0).apply { setPadding(a.dp(20), a.dp(10), a.dp(20), 0) })
        return col
    }

    private fun summary(c: Check, strict: Boolean): Pair<String, Int> {
        val s = c.wrongSounds; val t = c.wrongTones
        if (c.marks.isEmpty()) return tr("Nothing was heard clearly. Try again a little closer to the phone.", "Net bir şey duyulmadı. Telefona biraz daha yakın tekrar deneyin.") to C.DIM
        if (s == 0 && t == 0) return (if (c.unsure == 0) tr("Clear: every sound and tone matched.", "Temiz: her ses ve ton tuttu.")
            else tr("No clear mistakes. The grey spots could not be judged for sure.", "Belirgin hata yok. Gri yerler kesin değerlendirilemedi.")) to C.GREEN
        val parts = ArrayList<String>()
        if (s > 0) parts.add(if (s == 1) tr("1 sound", "1 ses") else tr("$s sounds", "$s ses"))
        if (t > 0) parts.add(if (t == 1) tr("1 tone", "1 ton") else tr("$t tones", "$t ton"))
        val what = parts.joinToString(tr(" and ", " ve "))
        return (if (strict) tr("To fix: $what (in red).", "Düzeltilecek: $what (kırmızı).") else tr("Heard differently: $what (in red).", "Farklı duyuldu: $what (kırmızı).")) to C.RED
    }

    private fun legend(c: Check): String {
        val l = ArrayList<String>()
        l.add(tr("Solid line: your voice's pitch. Dotted: the tone's shape.", "Düz çizgi: sesinizin perdesi. Noktalı: tonun şekli."))
        val lone = c.loneHeard
        if (lone != null) l.add((if (lone.isEmpty()) "" else tr("It sounded like \"${Pinyin.mark(lone + "5")}\" to the recogniser. ", "Tanıyıcıya \"${Pinyin.mark(lone + "5")}\" gibi geldi. ")) +
            tr("One syllable alone cannot be judged reliably, so the sound is not marked right or wrong; the tone line still counts. Say it inside a phrase for a firm answer.",
                "Tek başına bir hece güvenilir biçimde değerlendirilemez; bu yüzden ses doğru ya da yanlış sayılmadı, ton çizgisi yine geçerli. Kesin sonuç için bir ifade içinde söyleyin."))
        else if (c.unsure > 0) l.add(tr("Grey: the recogniser was not sure, so it is not counted as a mistake.", "Gri: tanıyıcı emin değildi, hata sayılmadı."))
        if (!c.rangeKnown) l.add(tr("The app does not know your voice's range yet, so tones in short words are not marked wrong. Say one full sentence (four syllables or more) once and it will remember.",
            "Uygulama sesinizin aralığını henüz bilmiyor; bu yüzden kısa kelimelerde ton yanlış sayılmıyor. Bir kez tam bir cümle (dört hece ya da daha uzun) söyleyin, hatırlayacaktır."))
        return l.joinToString(" ")
    }

    private fun column(a: Activity, m: Mark, heard: Heard): View {
        val w = m.want
        val marked = Pinyin.mark(w.syl)
        // colour the wanted syllable part by part: the consonant and the rest are judged separately
        val (ini, _) = Pinyin.split(w.base)
        val sp = SpannableString(marked)
        val cut = min(ini.length, marked.length)
        when (m.sound) {
            Verdict.RIGHT -> sp.setSpan(ForegroundColorSpan(C.GREEN), 0, marked.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            Verdict.UNSURE -> sp.setSpan(ForegroundColorSpan(C.DIM), 0, marked.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            else -> {
                if (cut > 0) sp.setSpan(ForegroundColorSpan(if (m.initialOk) C.TEXT else C.RED), 0, cut, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                sp.setSpan(ForegroundColorSpan(if (m.finalOk) C.TEXT else C.RED), cut, marked.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
        }
        val col = LinearLayout(a).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER_HORIZONTAL; minimumWidth = a.dp(56) }
        col.addView(a.text(w.ch.toString(), 20f, C.TEXT).apply { gravity = Gravity.CENTER })
        col.addView(a.text(sp, 13.5f).apply { gravity = Gravity.CENTER })
        val shown = when { w.ok.size >= 4 -> 0; w.ok.size == 1 -> w.ok.first(); else -> w.tone }
        col.addView(ContourView(a).apply { set(m.got?.contour, heard.range, shown, colour(if (m.tone == Verdict.FREE) Verdict.UNSURE else m.tone)) },
            LinearLayout.LayoutParams(a.dp(48), a.dp(34)).apply { topMargin = a.dp(2) })
        val notes = ArrayList<CharSequence>()
        if (m.sound != Verdict.RIGHT) notes.add(if (m.got == null) tr("missing", "eksik") else "“" + Pinyin.mark(m.got.base + "5") + "”" + (if (m.sound == Verdict.UNSURE) "?" else ""))
        when (m.tone) {
            Verdict.WRONG -> notes.add(tr("tone ${m.got?.pitchTone}", "${m.got?.pitchTone}. ton"))
            Verdict.UNSURE -> if (m.got != null) notes.add(tr("tone ?", "ton ?"))
            else -> {}
        }
        if (w.changed != 0 && m.tone != Verdict.WRONG && notes.size < 2) notes.add("→ " + Pinyin.mark(w.base + w.changed))
        val noteColor = if (m.sound == Verdict.WRONG || m.tone == Verdict.WRONG) C.RED else C.LABEL
        col.addView(a.text(notes.joinToString("\n"), 11.5f, noteColor, lines = 2).apply { gravity = Gravity.CENTER; minLines = 2 })
        return col
    }
}
