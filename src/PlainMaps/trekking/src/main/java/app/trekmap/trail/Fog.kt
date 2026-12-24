package app.trekmap.trail

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.PorterDuff
import android.graphics.PorterDuffXfermode
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.max

/**
 * The heatmap's fog: covers the map except around the places in it. Drawn into a small mask (a quarter of the screen's
 * resolution; the edges are soft anyway) and only when the map itself redraws. Places closer together than a fraction
 * of their circle are drawn once, so years of history cost no more per frame than the screen has room for.
 */
class Fog(private val density: Float) {
    /** Points as x, y pairs in normalised map coordinates, with the metres around them that are uncovered. */
    class Spots(fixes: List<Heat.Fix>, val radiusM: Double) {
        val n = fixes.size
        val xy = DoubleArray(n * 2).also { a -> fixes.forEachIndexed { i, f -> a[2 * i] = Geo.mx(f.lon); a[2 * i + 1] = Geo.my(f.lat) } }
        val unit = DoubleArray(n) { radiusM / Geo.metersPerUnit(fixes[it].lat.coerceIn(-85.0, 85.0)) }
    }

    var spots: List<Spots> = emptyList()

    private val scale = 4
    private var mask: Bitmap? = null
    private var maskCanvas = Canvas()
    private var seen = BooleanArray(0)
    private val rect = RectF()
    private val cut = Paint(Paint.FILTER_BITMAP_FLAG).apply { xfermode = PorterDuffXfermode(PorterDuff.Mode.DST_OUT) }
    private val fog = Paint(Paint.FILTER_BITMAP_FLAG).apply { color = FOG }
    private val dot = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = DOT }

    /** One soft-edged circle: fully clear over most of it, fading at the rim. */
    private val sprite: Bitmap = Bitmap.createBitmap(128, 128, Bitmap.Config.ARGB_8888).also {
        Canvas(it).drawCircle(64f, 64f, 64f, Paint(Paint.ANTI_ALIAS_FLAG).apply {
            shader = RadialGradient(64f, 64f, 64f, intArrayOf(Color.BLACK, Color.BLACK, 0), floatArrayOf(0f, 0.65f, 1f), Shader.TileMode.CLAMP)
        })
    }

    fun draw(c: Canvas, w: Int, h: Int, world: Double, ox: Double, oy: Double) {
        if (w <= 0 || h <= 0) return
        val mw = ceil(w / scale.toFloat()).toInt(); val mh = ceil(h / scale.toFloat()).toInt()
        var m = mask
        if (m == null || m.width != mw || m.height != mh) {
            m = Bitmap.createBitmap(mw, mh, Bitmap.Config.ALPHA_8)
            mask = m
            maskCanvas = Canvas(m)
        }
        m.eraseColor(Color.BLACK)
        for (s in spots) each(s, world, ox, oy, w, h, { r -> r / 4 }) { x, y, r ->
            rect.set((x - r) / scale, (y - r) / scale, (x + r) / scale, (y + r) / scale)
            maskCanvas.drawBitmap(sprite, null, rect, cut)
        }
        rect.set(0f, 0f, (mw * scale).toFloat(), (mh * scale).toFloat())
        c.drawBitmap(m, null, rect, fog)
        // the places themselves, as small dots (they also show where to look before any streets are loaded)
        for (s in spots) each(s, world, ox, oy, w, h, { density * 5 }) { x, y, _ -> c.drawCircle(x, y, density * 1.6f, dot) }
    }

    /** Calls [f] (screen x, y, radius px) for the spots in view, at most one per cell of [cellPx]. */
    private inline fun each(s: Spots, world: Double, ox: Double, oy: Double, w: Int, h: Int, cellPx: (Float) -> Float, f: (Float, Float, Float) -> Unit) {
        if (s.n == 0) return
        val rMin = density * MIN_DP
        val cell = max(cellPx(max((s.unit.min() * world).toFloat(), rMin)), density * 2).toDouble()
        val rMax = max((s.unit.max() * world).toFloat(), rMin)
        // cells are fixed to the map, not the screen: dragging doesn't make the edges flicker
        val gx = floor((ox - rMax) / cell); val gy = floor((oy - rMax) / cell)
        val nx = ceil((w + 2 * rMax) / cell).toInt() + 2; val ny = ceil((h + 2 * rMax) / cell).toInt() + 2
        if (seen.size < nx * ny) seen = BooleanArray(nx * ny) else seen.fill(false, 0, nx * ny)
        for (i in 0 until s.n) {
            val px = s.xy[2 * i] * world; val py = s.xy[2 * i + 1] * world
            val ix = floor(px / cell) - gx; val iy = floor(py / cell) - gy
            if (ix < 0 || iy < 0 || ix >= nx || iy >= ny) continue
            val k = iy.toInt() * nx + ix.toInt()
            if (seen[k]) continue
            seen[k] = true
            f((px - ox).toFloat(), (py - oy).toFloat(), max((s.unit[i] * world).toFloat(), rMin))
        }
    }

    companion object {
        /** Semi-strong: streets stay readable underneath, clearly darker than where you've been. */
        const val FOG = 0xB8000000.toInt()
        const val DOT = 0xB326C6DA.toInt()
        /** Zoomed far out a place still opens a hole this big. */
        const val MIN_DP = 12f
        const val SLOW_M = 300.0
        const val ROUTE_M = 120.0

        fun spots(fixes: List<Heat.Fix>): List<Spots> {
            val (route, slow) = fixes.partition { it.src == Heat.ROUTE }
            return listOf(Spots(slow, SLOW_M), Spots(route, ROUTE_M))
        }
    }
}
