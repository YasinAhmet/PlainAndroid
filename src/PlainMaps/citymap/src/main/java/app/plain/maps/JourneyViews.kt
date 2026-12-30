package app.plain.maps

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Typeface
import android.view.MotionEvent
import android.view.View
import kotlin.math.max
import kotlin.math.min

/** Something along a time axis from [lo] to [hi] (seconds). */
abstract class Timed(ctx: Context, protected val lo: Int, protected val hi: Int, private val heightDp: Int) : View(ctx) {
    protected val d = resources.displayMetrics.density
    protected val p = Paint(Paint.ANTI_ALIAS_FLAG)
    private val pad = 5 * d

    override fun onMeasure(w: Int, h: Int) = setMeasuredDimension(MeasureSpec.getSize(w), (heightDp * d).toInt())

    protected fun x(t: Int) = pad + (t - lo).toFloat() / max(1, hi - lo) * (width - 2 * pad)
    protected fun time(x: Float) = lo + ((x - pad) / max(1f, width - 2 * pad) * (hi - lo)).toInt()

    /** The round times on the axis, with room for their names. */
    protected fun ticks(): List<Int> {
        val px = (width - 2 * pad) / max(1, hi - lo)
        val step = STEPS.firstOrNull { it * px >= 52 * d } ?: 43_200
        return generateSequence(Math.floorDiv(lo + step - 1, step) * step) { it + step }.takeWhile { it <= hi }.toList()
    }

    /** Writes [s] around ([cx], [cy]); not at all when it is wider than [most]. */
    protected fun write(c: Canvas, s: String, cx: Float, cy: Float, sp: Float, color: Int, bold: Boolean = false, most: Float = Float.MAX_VALUE): Boolean {
        p.style = Paint.Style.FILL; p.color = color; p.textAlign = Paint.Align.CENTER
        p.textSize = sp * resources.displayMetrics.scaledDensity; p.typeface = if (bold) Typeface.DEFAULT_BOLD else Typeface.DEFAULT
        if (p.measureText(s) > most) return false
        c.drawText(s, cx, cy - (p.ascent() + p.descent()) / 2, p)
        return true
    }

    /** A block of time: outlined, as everything here is. */
    protected fun block(c: Canvas, x0: Float, x1: Float, y0: Float, y1: Float, color: Int, strong: Boolean) {
        val w = (if (strong) 2f else 1.2f) * d
        p.style = Paint.Style.FILL; p.color = 0xFF000000.toInt() // outlined, not filled: only hides the lines behind it
        c.drawRoundRect(x0, y0, x1, y1, 5 * d, 5 * d, p)
        p.style = Paint.Style.STROKE; p.strokeWidth = w; p.color = color
        c.drawRoundRect(x0 + w / 2, y0 + w / 2, max(x1 - w / 2, x0 + w / 2 + 1), y1 - w / 2, 5 * d, 5 * d, p)
        p.style = Paint.Style.FILL
    }

    private companion object { val STEPS = intArrayOf(300, 600, 900, 1800, 3600, 7200, 10_800, 21_600) }
}

/** The times over a list of [StripView]s. */
class AxisView(ctx: Context, lo: Int, hi: Int) : Timed(ctx, lo, hi, 16) {
    override fun onDraw(c: Canvas) { for (t in ticks()) x(t).let { if (it > 16 * d && it < width - 16 * d) write(c, Times.clock(t), it, height / 2f, 10.5f, C.DIM) } }
}

/** A journey: its rides as blocks in the lines' colours, waiting as a line, walking as dots; dashed at the end how much later one is there when a change fails. */
class StripView(ctx: Context, private val j: Journeys.Journey, private val colors: IntArray, lo: Int, hi: Int, private val now: Int? = null) : Timed(ctx, lo, hi, 26) {
    init { contentDescription = j.legs.joinToString(", ") { "${it.p.title} ${Times.clock(it.dep)} – ${Times.clock(it.arr)}" } }

    override fun onDraw(c: Canvas) {
        val y = height / 2f
        p.style = Paint.Style.FILL; p.color = C.OUTLINE
        for (t in ticks()) c.drawRect(x(t), 0f, x(t) + d, height.toFloat(), p)
        fun dots(a: Int, b: Int) { p.color = C.DIM; var q = x(a) + 3 * d; while (q < x(b) - 1.5f * d) { c.drawCircle(q, y, 1.3f * d, p); q += 5.5f * d } }
        var t = j.leave
        j.legs.forEachIndexed { i, l ->
            dots(t, t + l.walk)
            if (x(l.dep) - x(l.at) > 3 * d) { p.color = C.DIM; c.drawRect(x(l.at) + d, y - d / 2, x(l.dep) - d, y + d / 2, p) }
            val x0 = x(l.dep); val x1 = max(x(l.arr), x0 + 4 * d)
            block(c, x0, x1, 2 * d, height - 2 * d, colors[i], true)
            write(c, l.p.title, (x0 + x1) / 2, y, 11f, colors[i], true, x1 - x0 - 5 * d)
            t = l.arr
        }
        dots(t, j.arrive)
        if (j.late > j.arrive + 60) {
            val b = x(min(j.late, hi)); var q = x(j.arrive) + 2 * d
            p.color = AMBER
            while (q < b - 2 * d) { c.drawRect(q, y - d, min(q + 4 * d, b), y + d, p); q += 7 * d }
            if (b > x(j.arrive) + 2 * d) c.drawRect(b - 2 * d, 7 * d, b, height - 7 * d, p)
        }
        if (now != null && now in lo..hi) { p.color = C.TEXT; c.drawRect(x(now) - d * .75f, 0f, x(now) + d * .75f, height.toFloat(), p) }
    }
}

/** What to take at a stop, whenever one gets there: every block ends when its ride leaves, and says when one is at the end. The handle is where one gets there: drag it. */
class ForkView(ctx: Context, private val leg: Journeys.Leg, private val color: (Journeys.Way) -> Int, private val moved: (Int) -> Unit) : Timed(ctx, from(leg), until(leg), 64) {
    private var t = leg.at
    init { contentDescription = app.plain.lang.tr("What to take, by the time you get to the stop", "Durağa varış saatine göre ne alınır") }

    override fun onTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> parent.requestDisallowInterceptTouchEvent(true) // else the page scrolls
            MotionEvent.ACTION_MOVE -> {}
            MotionEvent.ACTION_UP -> performClick()
            else -> return true
        }
        val n = time(e.x).coerceIn(lo, hi)
        if (n != t) { t = n; invalidate(); moved(n) }
        return true
    }

    override fun performClick(): Boolean { super.performClick(); return true }

    override fun onDraw(c: Canvas) {
        val chosen = leg.best(t); var a = lo; val top = 8 * d; val h = 36 * d
        for (w in leg.ways) {
            if (w.by < lo) continue
            if (a >= hi) break
            val b = min(w.by, hi); val x0 = x(a) + d; val x1 = max(x(b) - d, x0 + 2 * d); val on = w === chosen; val k = color(w)
            block(c, x0, x1, top, top + h, k, on)
            val ink = if (on) C.TEXT else C.DIM
            if (write(c, w.legs[0].p.title, (x0 + x1) / 2, top + 12 * d, 11.5f, k, true, x1 - x0 - 5 * d)) write(c, (if (w.legs[0].about) "~" else "") + Times.clock(w.arrive), (x0 + x1) / 2, top + 26 * d, 10.5f, ink, most = x1 - x0 - 3 * d)
            a = b
        }
        for (q in ticks()) x(q).let { if (it > 16 * d && it < width - 16 * d) write(c, Times.clock(q), it, top + h + 11 * d, 10.5f, C.DIM) }
        p.color = C.DIM; c.drawRect(x(leg.at) - d / 2, top - 3 * d, x(leg.at) + d / 2, top + h + 3 * d, p) // as planned
        p.color = C.TEXT; c.drawRect(x(t) - d, top - 3 * d, x(t) + d, top + h + 3 * d, p); c.drawCircle(x(t), top - 2 * d, 6 * d, p)
    }

    private companion object {
        fun from(l: Journeys.Leg) = min(l.at, l.ways.first().by) - 300
        fun until(l: Journeys.Leg): Int {
            val by = l.ways.map { it.by }
            return max(l.dep + 900, min(by[min(by.size, by.count { it <= l.dep - l.wait } + 4) - 1], l.dep + 3600)) + 60
        }
    }
}

const val AMBER = 0xFFF2A33A.toInt()

/** Text that goes on with the clock, only while it can be seen. */
class LiveText(ctx: Context, private val say: (LiveText) -> Unit) : android.widget.TextView(ctx) {
    private val tick = object : Runnable { override fun run() { say(this@LiveText); postDelayed(this, 10_000) } }
    override fun onWindowVisibilityChanged(v: Int) { super.onWindowVisibilityChanged(v); removeCallbacks(tick); if (v == VISIBLE) tick.run() }
    override fun onDetachedFromWindow() { removeCallbacks(tick); super.onDetachedFromWindow() }
}
