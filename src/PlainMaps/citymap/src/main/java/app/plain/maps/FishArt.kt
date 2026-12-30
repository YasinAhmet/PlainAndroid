package app.plain.maps

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Shader
import android.os.Handler
import android.os.Looper
import android.util.LruCache
import android.view.View
import app.plain.lang.tr
import org.json.JSONObject
import java.util.concurrent.Executors
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.sin

/** The fish's pictures and what to look at in them (shared/maps/fish, drawn by tools/build_fish_art.py). */
object FishArt {
    /** A mark on the picture, as parts of its width and height. */
    class Mark(val x: Float, val y: Float, val text: String)
    /** [usual], [most]: length in cm. [note]: what it is mixed up with. */
    class Look(val usual: String, val most: String, val marks: List<Mark>, val note: String)

    const val RATIO = 560f / 1200f
    private val main by lazy { Handler(Looper.getMainLooper()) }
    private val pool = Executors.newSingleThreadExecutor { Thread(it, "fish-art").apply { isDaemon = true } }
    private val cache by lazy { object : LruCache<String, Bitmap>(12 shl 20) { override fun sizeOf(key: String, value: Bitmap) = value.byteCount } }
    private var looks: Map<String, Look>? = null
    private var lang = ""

    fun parse(json: String): Map<String, Look> {
        val o = JSONObject(json)
        return o.keys().asSequence().associateWith { k ->
            val j = o.getJSONObject(k); val n = j.getJSONArray("note")
            Look(j.getString("usual"), j.getString("most"), marks(j.getJSONArray("marks")),
                tr(n.getString(0), n.getString(1)))
        }
    }

    fun look(ctx: Context, id: String): Look? {
        val l = tr("en", "tr")
        if (looks == null || lang != l) looks = try { parse(ctx.assets.open("fish/looks.json").use { it.readBytes().toString(Charsets.UTF_8) }) } catch (_: Exception) { emptyMap() }
        lang = l
        return looks!![id]
    }

    private var baits: Map<String, List<Mark>>? = null
    private var baitLang = ""

    /** The marks on an article's drawing (tools/build_bait_art.py). */
    fun marks(ctx: Context, id: String): List<Mark> {
        val l = tr("en", "tr")
        if (baits == null || baitLang != l) baits = try {
            marks(ctx.assets.open("fish/baits.json").use { it.readBytes().toString(Charsets.UTF_8) })
        } catch (_: Exception) { emptyMap() }
        baitLang = l
        return baits!![id] ?: emptyList()
    }

    fun marks(json: String): Map<String, List<Mark>> = JSONObject(json).let { o -> o.keys().asSequence().associateWith { marks(o.getJSONArray(it)) } }

    private fun marks(m: org.json.JSONArray) = List(m.length()) { i -> m.getJSONArray(i).let { Mark(it.getDouble(0).toFloat(), it.getDouble(1).toFloat(), tr(it.getString(2), it.getString(3))) } }

    /** Hands over the picture, at once if it is at hand, otherwise a moment later. */
    fun load(ctx: Context, id: String, small: Boolean, then: (Bitmap) -> Unit) {
        val key = if (small) "$id/s" else id
        cache.get(key)?.let { return then(it) }
        val assets = ctx.applicationContext.assets
        pool.execute {
            val b = try {
                assets.open("fish/$id.webp").use { BitmapFactory.decodeStream(it, null, BitmapFactory.Options().apply { inSampleSize = if (small) 4 else 1 }) }
            } catch (_: Exception) { null } ?: return@execute
            main.post { cache.put(key, b); then(b) }
        }
    }

    /**
     * Where the marks' numbers go: along the upper or lower edge, whichever is nearer, at least [gap] apart. A number that would cover
     * a mark there goes beside its own, to the clearest place around it.
     */
    fun numbers(marks: List<Mark>, w: Float, h: Float, gap: Float): List<Pair<Float, Float>> {
        val x = FloatArray(marks.size) { marks[it].x * w }
        for (up in listOf(true, false)) {
            val l = marks.indices.filter { (marks[it].y < .5f) == up }.sortedBy { x[it] }
            for (k in l.indices) x[l[k]] = maxOf(x[l[k]], if (k == 0) gap * .6f else x[l[k - 1]] + gap)
            for (k in l.indices.reversed()) x[l[k]] = minOf(x[l[k]], if (k == l.size - 1) w - gap * .6f else x[l[k + 1]] - gap)
        }
        val at = marks.indices.map { x[it] to if (marks[it].y < .5f) gap * .6f else h - gap * .6f }.toMutableList()
        val dots = marks.map { it.x * w to it.y * h }
        for (i in at.indices.filter { i -> dots.any { dist(at[i], it) < gap * .6f } }) {
            val m = gap * .6f; var best = -1f; val own = dots[i]
            for (r in floatArrayOf(1.5f, 2.1f)) for (turn in AROUND) {
                val a = Math.toRadians(turn.toDouble())
                val q = own.first + r * gap * cos(a).toFloat() to own.second + r * gap * sin(a).toFloat() * if (own.second > h / 2) -1 else 1
                if (q.first !in m..w - m || q.second !in m..h - m) continue
                // how much room there is to the other marks and numbers, and beside the line to the mark
                var room = 1.6f * gap
                for (k in marks.indices) if (k != i) room = minOf(room, dist(q, at[k]), dist(q, dots[k]), 2 * aside(dots[k], q, own))
                if (room > best + .01f * gap) { best = room; at[i] = q }
            }
        }
        return at
    }

    private val AROUND = intArrayOf(35, 145, 0, 180, 60, 120, 90) // degrees up from the ground (down from the surface), the best first

    private fun dist(a: Pair<Float, Float>, b: Pair<Float, Float>) = hypot(a.first - b.first, a.second - b.second)

    /** How far [p] is from the line between [a] and [b]. */
    private fun aside(p: Pair<Float, Float>, a: Pair<Float, Float>, b: Pair<Float, Float>): Float {
        val x = b.first - a.first; val y = b.second - a.second
        val t = (((p.first - a.first) * x + (p.second - a.second) * y) / (x * x + y * y)).coerceIn(0f, 1f)
        return dist(p, a.first + t * x to a.second + t * y)
    }

    /** A fish on its light plate; with numbers where the marks are if [marks] are given. */
    class Plate(ctx: Context, id: String, private val small: Boolean, private val marks: List<Mark> = emptyList()) : View(ctx) {
        private val d = resources.displayMetrics.density
        private var bmp: Bitmap? = null
        private val back = Paint(Paint.ANTI_ALIAS_FLAG)
        private val pic = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
        private val dot = Paint(Paint.ANTI_ALIAS_FLAG)
        private val num = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xFFFFFFFF.toInt(); textAlign = Paint.Align.CENTER; textSize = 11.5f * d; isFakeBoldText = true }
        private val r = RectF()

        init { load(ctx, id, small) { bmp = it; invalidate() } }

        override fun onMeasure(w: Int, h: Int) {
            val x = if (small && MeasureSpec.getMode(w) != MeasureSpec.EXACTLY) (70 * d).toInt() else MeasureSpec.getSize(w)
            setMeasuredDimension(x, if (small && MeasureSpec.getMode(h) == MeasureSpec.EXACTLY) MeasureSpec.getSize(h) else if (small) (38 * d).toInt() else (x * RATIO).toInt())
        }

        override fun onSizeChanged(w: Int, h: Int, ow: Int, oh: Int) {
            back.shader = LinearGradient(0f, 0f, 0f, h.toFloat(), 0xFFDCE5E9.toInt(), 0xFFB4C2C9.toInt(), Shader.TileMode.CLAMP)
        }

        override fun onDraw(c: Canvas) {
            val w = width.toFloat(); val h = height.toFloat(); val round = (if (small) 7 else 12) * d
            r.set(0f, 0f, w, h)
            c.drawRoundRect(r, round, round, back)
            val pw = w - 4 * d; val ph = pw * RATIO
            r.set(2 * d, (h - ph) / 2, 2 * d + pw, (h + ph) / 2)
            bmp?.let { c.drawBitmap(it, null, r, pic) }
            // the numbers stand at the edge, each with a line to what it is about
            val at = numbers(marks, w, h, 23 * d)
            for ((i, m) in marks.withIndex()) {
                val (x, y) = at[i]
                val mx = r.left + m.x * r.width(); val my = r.top + m.y * r.height()
                dot.strokeWidth = 3.2f * d; dot.color = 0xCCFFFFFF.toInt(); c.drawLine(x, y, mx, my, dot)
                dot.strokeWidth = 1.4f * d; dot.color = 0xFF0B3A5C.toInt(); c.drawLine(x, y, mx, my, dot)
                dot.color = 0xFFFFFFFF.toInt(); c.drawCircle(mx, my, 3.6f * d, dot)
                dot.color = 0xFFD9473F.toInt(); c.drawCircle(mx, my, 2.5f * d, dot)
                dot.color = 0xFFFFFFFF.toInt(); c.drawCircle(x, y, 9.5f * d, dot)
                dot.color = 0xFF0B3A5C.toInt(); c.drawCircle(x, y, 8.2f * d, dot)
                c.drawText("${i + 1}", x, y + 4.1f * d, num)
            }
        }
    }

    /** Twelve bars, how good each month is; [now] is 1 … 12. [shut]: the months of the closed season. */
    class Months(ctx: Context, private val value: IntArray, private val shut: BooleanArray, private val now: Int) : View(ctx) {
        private val d = resources.displayMetrics.density
        private val p = Paint(Paint.ANTI_ALIAS_FLAG)
        private val t = Paint(Paint.ANTI_ALIAS_FLAG).apply { textAlign = Paint.Align.CENTER; textSize = 11f * d }
        private val r = RectF()

        override fun onMeasure(w: Int, h: Int) = setMeasuredDimension(MeasureSpec.getSize(w), (92 * d).toInt())

        override fun onDraw(c: Canvas) {
            val cw = width / 12f; val base = height - 20 * d; val top = 6 * d
            for (i in 0 until 12) {
                val x = i * cw
                r.set(x + 3 * d, top, x + cw - 3 * d, base)
                p.color = if (i + 1 == now) 0x40FFFFFF else 0x14FFFFFF
                c.drawRoundRect(r, 4 * d, 4 * d, p)
                r.top = base - max(3 * d, (base - top) * value[i] / 100f)
                p.color = if (shut[i]) C.RED else Fishing.color(value[i])
                c.drawRoundRect(r, 4 * d, 4 * d, p)
                t.color = if (i + 1 == now) C.TEXT else C.DIM; t.isFakeBoldText = i + 1 == now
                c.drawText(Fishing.month(i + 1).take(3), x + cw / 2, height - 5 * d, t)
            }
        }

        private fun max(a: Float, b: Float) = if (a > b) a else b
    }
}
