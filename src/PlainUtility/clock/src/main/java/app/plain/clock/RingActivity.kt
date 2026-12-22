package app.plain.clock

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView
import app.plain.lang.PlainLang
import app.plain.lang.tr
import java.lang.ref.WeakReference
import java.text.SimpleDateFormat
import java.util.Date
import kotlin.math.hypot

/**
 * The ringing alarm, full screen (over the lock screen, waking the screen). It is turned off only with the alarm's
 * gesture ([AlarmMath.STOP_TRACE], [AlarmMath.STOP_HOLD], [AlarmMath.STOP_SLIDE]); Snooze is a plain tap. Back and the
 * volume keys do nothing here (half asleep, they must not silence it). Leaving the screen doesn't stop the sound:
 * the notification brings it back.
 */
class RingActivity : Activity() {
    private val main = Handler(Looper.getMainLooper())
    private lateinit var time: TextView
    private lateinit var what: TextView
    private lateinit var body: LinearLayout
    private var shownId = 0L

    override fun onCreate(b: Bundle?) {
        PlainLang.init(this)
        super.onCreate(b)
        setShowWhenLocked(true)
        setTurnScreenOn(true)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        current = WeakReference(this)
        body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setBackgroundColor(C.BG)
            setPadding(dp(20), dp(56), dp(20), dp(24))
        }
        setContentView(body)
        build()
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        build()
    }

    private fun build() {
        val id = Alarms.ringing(this)
        if (id == 0L) { finish(); return }
        val a = Alarms.get(this, id) ?: Alarm(id, 0)
        if (id == shownId) return
        shownId = id
        body.removeAllViews()
        time = text("", 76f, C.TEXT).apply {
            typeface = Typeface.create("sans-serif-light", Typeface.NORMAL)
            fontFeatureSettings = "tnum"
            gravity = Gravity.CENTER
        }
        body.addView(time, LinearLayout.LayoutParams(-1, -2))
        what = text(a.label.trim().ifEmpty { tr("Alarm", "Alarm") } + (if (Alarms.testing(this)) tr(" · try", " · deneme") else ""), 17f, C.DIM, lines = 2).apply { gravity = Gravity.CENTER }
        body.addView(what, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) })
        body.addView(View(this), LinearLayout.LayoutParams(-1, 0, 1f))

        body.addView(text(AlarmMath.stopLabel(a.stopBy) + tr(" to turn it off", ""), 13f, C.LABEL, lines = 2).apply { gravity = Gravity.CENTER },
            LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) })
        val done = { done() }
        when (a.stopBy) {
            AlarmMath.STOP_HOLD -> body.addView(HoldView(this, done), LinearLayout.LayoutParams(-1, dp(200)))
            AlarmMath.STOP_SLIDE -> body.addView(SlideView(this, done), LinearLayout.LayoutParams(-1, dp(68)))
            else -> body.addView(TraceView(this, done), LinearLayout.LayoutParams(-1, dp(320)))
        }
        val snoozeLabel = if (Alarms.testing(this)) tr("End the try", "Denemeyi bitir")
            else tr("Snooze ${Alarms.snoozeMinutes(this)} min", "${Alarms.snoozeMinutes(this)} dk ertele")
        body.addView(pill(snoozeLabel) { Alarms.snooze(this); finish() }, LinearLayout.LayoutParams(-1, dp(52)).apply { topMargin = dp(24) })
        tick.run()
    }

    private fun done() {
        Alarms.stop(this)
        finish()
    }

    private val tick = object : Runnable {
        override fun run() {
            main.removeCallbacks(this)
            if (Alarms.ringing(this@RingActivity) == 0L) { finish(); return }
            if (::time.isInitialized) time.text = SimpleDateFormat("HH:mm", PlainLang.locale).format(Date())
            main.postDelayed(this, 1000 - System.currentTimeMillis() % 1000 + 20)
        }
    }

    override fun onResume() { super.onResume(); tick.run() }
    override fun onPause() { main.removeCallbacks(tick); super.onPause() }

    override fun onDestroy() {
        if (current?.get() === this) current = null
        super.onDestroy()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() { /* turning it off takes the gesture */ }

    override fun onKeyDown(code: Int, e: KeyEvent?): Boolean =
        if (code == KeyEvent.KEYCODE_VOLUME_DOWN || code == KeyEvent.KEYCODE_VOLUME_UP || code == KeyEvent.KEYCODE_VOLUME_MUTE) true
        else super.onKeyDown(code, e)

    companion object {
        private var current: WeakReference<RingActivity>? = null

        fun intent(c: Context): Intent = Intent(c, RingActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_USER_ACTION)

        fun open(c: Context) { try { c.startActivity(intent(c)) } catch (_: Exception) {} }

        /** The alarm was stopped elsewhere (snoozed from the notification, deleted, timed out). */
        fun close() { Handler(Looper.getMainLooper()).post { current?.get()?.finish() } }
    }
}

private fun View.buzz() = performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)

/** Trace 4 numbered dots in order, in one stroke (random places each ring). Lifting or a wrong dot starts over. */
class TraceView(c: Context, private val onDone: () -> Unit) : View(c) {
    private var dots: List<Pair<Float, Float>> = emptyList()
    private var reached = 0
    private val path = Path()
    private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = c.dpf(1).coerceAtLeast(1f) }
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE; strokeWidth = c.dpf(3); color = C.ACCENT; strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND
    }
    private val num = Paint(Paint.ANTI_ALIAS_FLAG).apply { textSize = c.dpf(20); textAlign = Paint.Align.CENTER }
    private val r = c.dpf(26)
    private val hit = c.dpf(34)

    init { contentDescription = tr("Trace the dots 1, 2, 3 and 4 in order", "1, 2, 3 ve 4 noktalarını sırayla çizin") }

    override fun onSizeChanged(w: Int, h: Int, ow: Int, oh: Int) {
        dots = TraceMath.dots(java.util.Random(), w.toFloat(), h.toFloat(), context.dpf(40))
        reset()
    }

    private fun reset() { reached = 0; path.reset(); invalidate() }

    private fun near(i: Int, x: Float, y: Float) = hypot(dots[i].first - x, dots[i].second - y) <= hit

    override fun onTouchEvent(e: MotionEvent): Boolean {
        if (dots.size < 4) return false
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                if (!near(0, e.x, e.y)) return true
                reached = 1; path.reset(); path.moveTo(dots[0].first, dots[0].second); path.lineTo(e.x, e.y); buzz()
            }
            MotionEvent.ACTION_MOVE -> {
                if (reached == 0) return true
                path.lineTo(e.x, e.y)
                for (i in dots.indices) if (i >= reached && near(i, e.x, e.y)) {
                    if (i == reached) {
                        reached++; buzz()
                        if (reached == 4) { invalidate(); onDone(); return true }
                    } else { reset(); return true }   // a dot out of order
                }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> if (reached < 4) reset()
        }
        invalidate()
        return true
    }

    override fun onDraw(cv: Canvas) {
        cv.drawPath(path, line)
        dots.forEachIndexed { i, (x, y) ->
            val on = i < reached
            ring.color = if (on) C.ACCENT else if (i == reached) C.DIM else C.OUTLINE_BTN
            cv.drawCircle(x, y, r, ring)
            num.color = if (on) C.ACCENT else C.TEXT
            cv.drawText("${i + 1}", x, y - (num.descent() + num.ascent()) / 2, num)
        }
    }
}

/** Hold the circle for 3 seconds; lifting or sliding off it starts over. */
class HoldView(c: Context, private val onDone: () -> Unit) : View(c) {
    private var downAt = 0L
    private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = c.dpf(1).coerceAtLeast(1f); color = C.OUTLINE_BTN }
    private val arc = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = c.dpf(3); color = C.ACCENT; strokeCap = Paint.Cap.ROUND }
    private val label = Paint(Paint.ANTI_ALIAS_FLAG).apply { textSize = c.dpf(16); textAlign = Paint.Align.CENTER; color = C.TEXT }
    private val box = RectF()

    init { contentDescription = tr("Hold for 3 seconds", "3 saniye basılı tutun") }

    private fun rad() = minOf(width, height) / 2f - context.dpf(8)

    override fun onTouchEvent(e: MotionEvent): Boolean {
        val inside = hypot(e.x - width / 2f, e.y - height / 2f) <= rad() + context.dpf(16)
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> if (inside) { downAt = System.currentTimeMillis(); buzz(); postInvalidateOnAnimation() }
            MotionEvent.ACTION_MOVE -> if (!inside && downAt != 0L) { downAt = 0; invalidate() }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> { downAt = 0; invalidate() }
        }
        return true
    }

    override fun onDraw(cv: Canvas) {
        val cx = width / 2f; val cy = height / 2f; val rr = rad()
        cv.drawCircle(cx, cy, rr, ring)
        val held = if (downAt == 0L) 0f else ((System.currentTimeMillis() - downAt) / HOLD_MS.toFloat()).coerceAtMost(1f)
        if (held > 0f) {
            box.set(cx - rr, cy - rr, cx + rr, cy + rr)
            cv.drawArc(box, -90f, 360f * held, false, arc)
        }
        label.color = if (held > 0f) C.ACCENT else C.TEXT
        val s = if (held > 0f) "${(3 - (held * 3).toInt()).coerceAtLeast(1)}" else tr("Hold", "Basılı tut")
        cv.drawText(s, cx, cy - (label.descent() + label.ascent()) / 2, label)
        if (downAt != 0L) {
            if (held >= 1f) { downAt = 0; onDone() } else postInvalidateOnAnimation()
        }
    }

    companion object { const val HOLD_MS = 3000L }
}

/** Drag the knob from the left end all the way to the right end; letting go earlier sends it back. */
class SlideView(c: Context, private val onDone: () -> Unit) : View(c) {
    private var x0 = -1f
    private var pos = 0f
    private val track = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = c.dpf(1).coerceAtLeast(1f); color = C.OUTLINE_BTN }
    private val knob = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = c.dpf(2); color = C.ACCENT }
    private val glyph = Paint(Paint.ANTI_ALIAS_FLAG).apply { textSize = c.dpf(28); textAlign = Paint.Align.CENTER; color = C.ACCENT }
    private val hint = Paint(Paint.ANTI_ALIAS_FLAG).apply { textSize = c.dpf(14); textAlign = Paint.Align.CENTER; color = C.LABEL }
    private val box = RectF()

    init { contentDescription = tr("Slide all the way to the right", "Sonuna kadar sağa kaydırın") }

    private fun kr() = height / 2f - context.dpf(6)
    private fun span() = width - 2 * (kr() + context.dpf(6))

    override fun onTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                val kx = context.dpf(6) + kr() + pos * span()
                if (hypot(e.x - kx, e.y - height / 2f) <= kr() + context.dpf(12)) { x0 = e.x - pos * span(); buzz() }
            }
            MotionEvent.ACTION_MOVE -> if (x0 >= 0f) {
                pos = ((e.x - x0) / span()).coerceIn(0f, 1f)
                if (pos >= 0.97f) { x0 = -1f; pos = 1f; invalidate(); onDone(); return true }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> { x0 = -1f; pos = 0f }
        }
        invalidate()
        return true
    }

    override fun onDraw(cv: Canvas) {
        val h = height.toFloat()
        box.set(1f, 1f, width - 1f, h - 1f)
        cv.drawRoundRect(box, h / 2, h / 2, track)
        if (pos < 0.3f) cv.drawText(tr("slide  ›››", "kaydır  ›››"), width / 2f, h / 2 - (hint.descent() + hint.ascent()) / 2, hint)
        val kx = context.dpf(6) + kr() + pos * span()
        cv.drawCircle(kx, h / 2, kr(), knob)
        cv.drawText("›", kx, h / 2 - (glyph.descent() + glyph.ascent()) / 2, glyph)
    }
}
