package app.plain.maps

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import android.util.LruCache
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow

/**
 * Draws one map tile from the offline cells. OLED style (2026-11-28): the ground is black, and coastlines, lakes and
 * parks are outlines only (lit pixels cost battery), with streets the bus "web" (every İETT route, faint, so busy corridors glow brighter), rail and
 * ferry lines in their colours, then stops, places and labels.
 */
class TileRenderer(private val card: Int, private val store: Store, private val density: Float, val size: Int) {
    companion object {
        /** The ground, inside and outside the synced area: black (unlit OLED pixels). */
        const val NODATA = 0xFF000000.toInt()
        /** Coastlines and lake shores. */
        const val WATER_EDGE = 0xFF3A7CA5.toInt()
        const val WEB = 0xFF26C6DA.toInt()

        /** Decoded cells of all cities, by the memory they take. */
        private val cells = object : LruCache<Long, List<Feature>>((Runtime.getRuntime().maxMemory() / 5).toInt().coerceIn(24 shl 20, 90 shl 20)) {
            override fun sizeOf(key: Long, value: List<Feature>) = 64 + value.sumOf { it.xy.size * 4 + 90 }
        }
    }

    /** Forgets this city's cells. */
    fun clear() { piers = null; for (k in cells.snapshot().keys) if ((k ushr 58).toInt() == card) cells.remove(k) }

    private fun cell(lvl: Int, x: Int, y: Int): List<Feature> {
        val k = (card.toLong() shl 58) or (lvl.toLong() shl 56) or (x.toLong() shl 28) or y.toLong()
        cells.get(k)?.let { return it }
        val f = ArrayList<Feature>()
        for (b in store.cells(lvl, x, y)) try { f.addAll(Cells.decode(b)) } catch (_: Exception) {}
        f.sortBy { it.kind } // the dolmuş lines come from a second file
        cells.put(k, f)
        return f
    }

    // --------------------------------------------------------------- paints (each render thread has its own)
    private inner class Ctx {
        val fill = Paint().apply { style = Paint.Style.FILL; isAntiAlias = true }
        val edge = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND }
        val line = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND }
        val web = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.BUTT; strokeJoin = Paint.Join.ROUND }
        val ferry = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE; color = 0xAA4FC3F7.toInt(); strokeWidth = density * 1.4f
            pathEffect = DashPathEffect(floatArrayOf(density * 5, density * 4), 0f)
        }
        val rail = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; color = 0xFF4A4F56.toInt(); pathEffect = DashPathEffect(floatArrayOf(density * 3, density * 3), 0f) }
        val text = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xFFB4B8BE.toInt(); textSize = density * 10.5f }
        val halo = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = 0xFF000000.toInt(); textSize = density * 10.5f; style = Paint.Style.STROKE; strokeWidth = density * 2.4f; strokeJoin = Paint.Join.ROUND
        }
        val path = Path()
        val pts = FloatArray(4096)
        val placed = ArrayList<RectF>()
        val names = HashSet<String>()
    }

    private val ctxs = ThreadLocal.withInitial { Ctx() }

    private fun roadColor(k: Int) = when (k) {
        K.MOTORWAY -> 0xFF8C6B3D.toInt()
        K.TRUNK -> 0xFF7C6841.toInt()
        K.PRIMARY -> 0xFF6E6347.toInt()
        K.SECONDARY -> 0xFF5D5B50.toInt()
        K.TERTIARY -> 0xFF50555C.toInt()
        K.MINOR -> 0xFF41464C.toInt()
        K.SERVICE -> 0xFF363A3F.toInt()
        else -> 0xFF33373C.toInt()
    }

    private fun roadWidth(k: Int, tz: Int): Float {
        val base = when (k) {
            K.MOTORWAY -> 4.4f; K.TRUNK -> 4.0f; K.PRIMARY -> 3.6f; K.SECONDARY -> 3.1f; K.TERTIARY -> 2.7f
            K.MINOR -> 2.0f; K.SERVICE -> 1.3f; else -> 0.9f
        }
        val s = 2.0.pow((tz - 15) * 0.55).toFloat()
        val min = if (k >= K.PRIMARY) 0.7f else 0.45f
        return max(base * s, min) * density
    }

    /** Outline colour of an area (nothing is filled). */
    private fun edgeColor(k: Int) = when (k) {
        K.LAND, K.WATER -> WATER_EDGE
        K.PARK -> 0xFF3B6B47.toInt()
        K.FOREST -> 0xFF35603F.toInt()
        else -> 0xFF44503F.toInt()
    }

    /** The stations that are ferry piers. */
    @Volatile private var piers: Set<Long>? = null
    private fun pier(f: Feature) = f.ref in (piers ?: store.piers().also { piers = it })

    /** Is this kind drawn at tile zoom tz? */
    private fun visible(f: Feature, tz: Int): Boolean = when (f.kind) {
        K.PATH -> tz >= 15 && Style.shows("paths")
        K.SERVICE -> tz >= 15
        K.BUS -> Style.shows("bus")
        K.RAIL -> Style.shows("rail")
        K.FERRY -> Style.shows("ferry")
        K.RAILWAY -> tz >= 12 && Style.shows("rail")
        K.STOP -> tz >= 15 && Style.shows("stops") && (f.color == 0 || Style.dolmus)
        K.STATION -> tz >= 12 && (Style.shows("rail") && Style.shows("ferry") || Style.shows(if (pier(f)) "ferry" else "rail"))
        K.POI -> tz >= 17 && Style.shows("places")
        K.PLACE -> false // names are drawn by the view (Label)
        K.DOLMUS -> Style.dolmus && tz >= 10
        else -> true
    }

    // --------------------------------------------------------------- rendering
    private class Placed(val f: Feature, val ox: Double, val s: Double, val oy: Double)

    fun render(tz: Int, tx: Int, ty: Int): Bitmap {
        val c = ctxs.get()!!
        val bmp = Bitmap.createBitmap(size, size, Bitmap.Config.RGB_565)
        val cv = Canvas(bmp)
        cv.drawColor(NODATA)
        val area = store.area ?: return bmp
        val n = (1 shl tz).toDouble()
        // land and sea are both black, the coastline is a line; the area's border is the card's (MapView)
        val ax0 = ((Geo.mx(area.w) * n - tx) * size).toFloat(); val ax1 = ((Geo.mx(area.e) * n - tx) * size).toFloat()
        val ay0 = ((Geo.my(area.n) * n - ty) * size).toFloat(); val ay1 = ((Geo.my(area.s) * n - ty) * size).toFloat()
        if (ax1 < 0 || ay1 < 0 || ax0 > size || ay0 > size) return bmp
        // the coastline polygons are cut at this box: those cut edges are not coast
        val la = store.landArea
        val landBox = if (store.hasLand && la != null) RectF(((Geo.mx(la.w) * n - tx) * size).toFloat(), ((Geo.my(la.n) * n - ty) * size).toFloat(),
            ((Geo.mx(la.e) * n - tx) * size).toFloat(), ((Geo.my(la.s) * n - ty) * size).toFloat()) else null
        cv.save()
        cv.clipRect(ax0, ay0, ax1, ay1)

        val lvl = Levels.forTile(tz)
        val zl = Levels.Z[lvl]
        val list = ArrayList<Placed>()
        if (tz >= zl) {
            val d = tz - zl
            val cx = tx shr d; val cy = ty shr d
            val s = size.toDouble() * (1 shl d)
            for (f in cell(lvl, cx, cy)) list.add(Placed(f, (cx * (1 shl d) - tx).toDouble() * size, s, (cy * (1 shl d) - ty).toDouble() * size))
        } else {
            val d = zl - tz
            val k = 1 shl d
            val s = size.toDouble() / k
            for (yy in 0 until k) for (xx in 0 until k) {
                val cx = (tx shl d) + xx; val cy = (ty shl d) + yy
                for (f in cell(lvl, cx, cy)) list.add(Placed(f, xx * s, s, yy * s))
            }
            list.sortBy { it.f.kind } // stable: keeps each cell's order
        }

        // dots just over the edge, kept in the neighbouring cells: their other half belongs on this tile
        if (tz >= 12) {
            val d = tz - zl
            val s = if (d >= 0) size.toDouble() * (1 shl d) else size.toDouble() / (1 shl -d)
            val x0 = if (d >= 0) tx shr d else tx shl -d; val x1 = if (d >= 0) x0 else x0 + (1 shl -d) - 1
            val y0 = if (d >= 0) ty shr d else ty shl -d; val y1 = if (d >= 0) y0 else y0 + (1 shl -d) - 1
            val near = density * 8
            for (cy in y0 - 1..y1 + 1) for (cx in x0 - 1..x1 + 1) {
                if (cx in x0..x1 && cy in y0..y1 || cx < 0 || cy < 0 || cx >= (1 shl zl) || cy >= (1 shl zl)) continue
                val ox = cx * s - tx.toDouble() * size; val oy = cy * s - ty.toDouble() * size
                if (ox > size + near || oy > size + near || ox + s < -near || oy + s < -near) continue
                for (f in cell(lvl, cx, cy)) if (f.point && (f.kind == K.STATION || f.name == null)) {
                    val x = ox + f.xy[0] * s; val y = oy + f.xy[1] * s
                    if (x > -near && y > -near && x < size + near && y < size + near) list.add(Placed(f, ox, s, oy))
                }
            }
        }

        c.placed.clear(); c.names.clear()
        if (Style.fishing) Style.depth?.let { drawDepth(cv, c, it, list, tz, tx, ty, landBox) }

        val m = density * 24
        val labels = ArrayList<Placed>()
        for (p in list) {
            val f = p.f
            if (!visible(f, tz)) continue
            // cull by bounding box
            val bx0 = p.ox + f.x0 * p.s; val bx1 = p.ox + f.x1 * p.s
            val by0 = p.oy + f.y0 * p.s; val by1 = p.oy + f.y1 * p.s
            if (bx1 < -m || by1 < -m || bx0 > size + m || by0 > size + m) continue
            when {
                f.rings != null -> {
                    if (f.kind == K.LAND && !store.hasLand) continue
                    if (f.kind >= K.PARK && tz < 12) continue // park outlines would only be clutter zoomed out
                    c.edge.color = edgeColor(f.kind)
                    c.edge.strokeWidth = density * (if (f.kind <= K.WATER) (if (tz >= 14) 1.4f else 1.1f) else 1f)
                    buildOutline(c.path, f, p, if (f.kind == K.LAND) landBox else null)
                    cv.drawPath(c.path, c.edge)
                }
                f.point -> {
                    drawPoint(cv, c, f, p, tz)
                    if (f.name != null) labels.add(p)
                }
                else -> {
                    buildLine(c.path, f, p)
                    when (f.kind) {
                        K.BUS -> {
                            c.web.color = WEB
                            c.web.alpha = ((if (tz <= 10) 0x46 else if (tz <= 13) 0x50 else 0x5C) * Style.webAlpha).toInt().coerceIn(4, 255)
                            c.web.strokeWidth = Style.webWidth * density * (if (tz <= 10) 0.9f else if (tz <= 13) 1.3f else if (tz <= 15) 1.9f else 2.6f)
                            cv.drawPath(c.path, c.web)
                        }
                        K.DOLMUS -> {
                            c.web.color = f.color or 0xFF000000.toInt()
                            c.web.alpha = ((if (tz <= 12) 0x48 else 0x60) * Style.webAlpha).toInt().coerceIn(4, 255)
                            c.web.strokeWidth = Style.webWidth * density * (if (tz <= 11) 0.8f else if (tz <= 13) 1.1f else if (tz <= 15) 1.6f else 2.2f)
                            cv.drawPath(c.path, c.web)
                        }
                        K.RAIL -> {
                            c.line.color = f.color or 0xFF000000.toInt()
                            c.line.strokeWidth = Style.railWidth * density * (if (tz <= 11) 2.2f else if (tz <= 14) 3.0f else 4.0f)
                            cv.drawPath(c.path, c.line)
                        }
                        K.FERRY -> { c.ferry.strokeWidth = density * 1.4f * Style.railWidth; cv.drawPath(c.path, c.ferry) }
                        K.RAILWAY -> {
                            c.rail.strokeWidth = density * (if (tz >= 15) 1.6f else 1.0f)
                            cv.drawPath(c.path, c.rail)
                        }
                        else -> {
                            c.line.color = roadColor(f.kind)
                            c.line.strokeWidth = roadWidth(f.kind, tz)
                            cv.drawPath(c.path, c.line)
                            if (f.name != null && tz >= 16 && f.kind >= K.MINOR && Style.shows("streets")) labels.add(p)
                        }
                    }
                }
            }
        }
        // labels last, so nothing draws over them; the most important first
        labels.sortWith(compareBy({ labelRank(it.f) }, { -(it.f.x1 - it.f.x0 + it.f.y1 - it.f.y0) }))
        for (p in labels) drawLabel(cv, c, p, tz)
        cv.restore()
        return bmp
    }

    // --------------------------------------------------------------- the sea floor
    /** Water by depth, its contour lines and some depths in numbers; the land is painted black over it. */
    private fun drawDepth(cv: Canvas, c: Ctx, grid: DepthGrid, list: List<Placed>, tz: Int, tx: Int, ty: Int, landBox: RectF?) {
        val n = (1 shl tz).toDouble()
        val q = 4 // pixels per sample
        val m = size / q + 1
        val v = FloatArray(m * m)
        val lons = DoubleArray(m) { Geo.lon((tx + it * q.toDouble() / size) / n) }
        var any = false
        for (y in 0 until m) {
            val lat = Geo.lat((ty + y * q.toDouble() / size) / n)
            for (x in 0 until m) { val d = grid.at(lat, lons[x]); v[y * m + x] = d; if (d > 0f) any = true }
        }
        cv.save()
        if (landBox != null) cv.clipRect(landBox)
        if (any) {
            paintDepth(cv, c, v, m, q, DepthGrid.STEPS, DepthGrid.COLORS, if (tz < 10) 100f else 0f)
        }
        for (p in list) if (p.f.rings != null && p.f.kind == K.LAND && store.hasLand) { fillArea(c.path, p.f, p); c.fill.color = NODATA; cv.drawPath(c.path, c.fill) }
        cv.restore()
        for (p in list) if (p.f.rings != null && p.f.kind == K.WATER) { fillArea(c.path, p.f, p); c.fill.color = 0xFF10405A.toInt(); cv.drawPath(c.path, c.fill) }
        Style.lakes?.let { drawLakes(cv, c, it, list, tz, tx, ty) }
        if (!any || tz < 10) return
        // numbers in the open water, four to a tile
        depthText(c)
        val r = m / 14
        for (k in 0..3) {
            val x = m * (1 + 2 * (k and 1)) / 4; val y = m * (1 + 2 * (k shr 1)) / 4
            val d = v[y * m + x]
            if (d < 1f || listOf(-r to 0, r to 0, 0 to -r, 0 to r).any { (i, j) -> v[(y + j) * m + x + i] <= 0f }) continue
            if (store.hasLand && land(Geo.mx(lons[x]), (ty + y * q.toDouble() / size) / n)) continue
            text(cv, c, DepthGrid.text(d), (x * q).toFloat(), (y * q).toFloat(), center = true)
        }
    }

    private fun depthText(c: Ctx) {
        c.text.textSize = density * 9.5f; c.halo.textSize = c.text.textSize; c.text.typeface = Typeface.DEFAULT; c.halo.typeface = Typeface.DEFAULT
        c.text.color = 0xFF9ED3E6.toInt()
    }

    /** The bands of [steps] in their colours and the lines between them, from [m]×[m] samples [q] pixels apart; no lines below [from] metres. */
    private fun paintDepth(cv: Canvas, c: Ctx, v: FloatArray, m: Int, q: Int, steps: FloatArray, colors: IntArray, from: Float) {
        val px = IntArray((m - 1) * (m - 1)) { i -> val d = v[i / (m - 1) * m + i % (m - 1)]; if (d <= 0f) 0 else colors[DepthGrid.band(d, steps)] }
        val small = Bitmap.createBitmap(px, m - 1, m - 1, Bitmap.Config.ARGB_8888)
        cv.drawBitmap(small, null, RectF(0f, 0f, size.toFloat(), size.toFloat()), null)
        small.recycle()
        // contours: where a depth step runs through a square of samples
        c.path.rewind()
        val e = FloatArray(8)
        for (y in 0 until m - 1) for (x in 0 until m - 1) {
            val a = v[y * m + x]; val b = v[y * m + x + 1]; val d = v[(y + 1) * m + x + 1]; val f = v[(y + 1) * m + x]
            if (a <= 0f || b <= 0f || d <= 0f || f <= 0f) continue
            val lo = min(min(a, b), min(d, f)); val hi = max(max(a, b), max(d, f))
            for (k in 1 until steps.size) {
                val s = steps[k]
                if (s <= lo) continue
                if (s > hi) break
                if (s < from) continue
                var p = 0
                fun cross(u: Float, w: Float, x0: Int, y0: Int, x1: Int, y1: Int) {
                    if ((u < s) == (w < s) || p >= 8) return
                    val t = (s - u) / (w - u)
                    e[p++] = (x0 + (x1 - x0) * t) * q; e[p++] = (y0 + (y1 - y0) * t) * q
                }
                cross(a, b, x, y, x + 1, y); cross(b, d, x + 1, y, x + 1, y + 1); cross(d, f, x + 1, y + 1, x, y + 1); cross(f, a, x, y + 1, x, y)
                if (p >= 4) { c.path.moveTo(e[0], e[1]); c.path.lineTo(e[2], e[3]) }
                if (p == 8) { c.path.moveTo(e[4], e[5]); c.path.lineTo(e[6], e[7]) }
            }
        }
        c.edge.color = 0x55BFE9F5; c.edge.strokeWidth = density * 0.8f
        cv.drawPath(c.path, c.edge)
    }

    /** The lakes with known depths, cut by the map's own shores. */
    private fun drawLakes(cv: Canvas, c: Ctx, grid: LakeGrid, list: List<Placed>, tz: Int, tx: Int, ty: Int) {
        val n = (1 shl tz).toDouble()
        if (!grid.any(Geo.lat((ty + 1) / n), Geo.lon(tx / n), Geo.lat(ty / n), Geo.lon((tx + 1) / n))) return
        val water = list.filter { it.f.rings != null && it.f.kind == K.WATER }
        if (water.isEmpty()) return
        val q = 4
        val m = size / q + 1
        val v = FloatArray(m * m)
        val lons = DoubleArray(m) { Geo.lon((tx + it * q.toDouble() / size) / n) }
        var any = false
        for (y in 0 until m) {
            val lat = Geo.lat((ty + y * q.toDouble() / size) / n)
            for (x in 0 until m) { val d = grid.at(lat, lons[x]); v[y * m + x] = d; if (d > 0f) any = true }
        }
        if (!any) return
        val all = Path()
        for (p in water) { fillArea(c.path, p.f, p); all.addPath(c.path) }
        cv.save()
        cv.clipPath(all)
        paintDepth(cv, c, v, m, q, LakeGrid.STEPS, LakeGrid.COLORS, 0f)
        cv.restore()
        if (tz < 11) return
        depthText(c)
        fun wet(x: Int, y: Int) = v[y * m + x] > 0f && water.any { inside(it, (x * q).toDouble(), (y * q).toDouble()) }
        val rx = m / 13; val ry = m / 26
        for (k in 0..3) {
            val x = m * (1 + 2 * (k and 1)) / 4; val y = m * (1 + 2 * (k shr 1)) / 4
            if (wet(x, y) && wet(x - rx, y) && wet(x + rx, y) && wet(x, y - ry) && wet(x, y + ry)) text(cv, c, DepthGrid.text(v[y * m + x]), (x * q).toFloat(), (y * q).toFloat(), center = true)
        }
    }

    /** Is this pixel of the tile within an area (and not on one of its islands)? */
    private fun inside(p: Placed, x: Double, y: Double): Boolean {
        val f = p.f; val rings = f.rings!!
        val u = (x - p.ox) / p.s; val w = (y - p.oy) / p.s
        if (u < f.x0 || u > f.x1 || w < f.y0 || w > f.y1) return false
        var on = false
        for (r in rings.indices) {
            val a = rings[r]; val b = if (r + 1 < rings.size) rings[r + 1] else f.xy.size
            var j = b - 2
            for (i in a until b step 2) {
                if ((f.xy[i + 1] > w) != (f.xy[j + 1] > w) && u < (f.xy[j] - f.xy[i]) * (w - f.xy[i + 1]) / (f.xy[j + 1] - f.xy[i + 1]) + f.xy[i]) on = !on
                j = i
            }
        }
        return on
    }

    private fun fillArea(path: Path, f: Feature, p: Placed) {
        path.rewind()
        path.fillType = Path.FillType.EVEN_ODD
        val rings = f.rings!!
        for (r in rings.indices) {
            val b = if (r + 1 < rings.size) rings[r + 1] else f.xy.size
            var i = rings[r]
            while (i < b) {
                val x = (p.ox + f.xy[i] * p.s).toFloat(); val y = (p.oy + f.xy[i + 1] * p.s).toFloat()
                if (i == rings[r]) path.moveTo(x, y) else path.lineTo(x, y)
                i += 2
            }
            path.close()
        }
    }

    /** Is this place (normalised) on land? False too where the coastline isn't known. */
    fun land(x: Double, y: Double): Boolean {
        val lvl = 1
        val n = 1 shl Levels.Z[lvl]
        val cx = (x * n).toInt(); val cy = (y * n).toInt()
        val u = (x * n - cx).toFloat(); val v = (y * n - cy).toFloat()
        for (f in cell(lvl, cx, cy)) {
            if (f.kind != K.LAND || f.rings == null || u < f.x0 || u > f.x1 || v < f.y0 || v > f.y1) continue
            var inside = false
            for (r in f.rings.indices) {
                val a = f.rings[r]; val b = if (r + 1 < f.rings.size) f.rings[r + 1] else f.xy.size
                var j = b - 2
                for (i in a until b step 2) {
                    val yi = f.xy[i + 1]; val yj = f.xy[j + 1]
                    if ((yi > v) != (yj > v) && u < (f.xy[j] - f.xy[i]) * (v - yi) / (yj - yi) + f.xy[i]) inside = !inside
                    j = i
                }
            }
            if (inside) return true
        }
        return false
    }

    private fun labelRank(f: Feature) = when (f.kind) {
        K.MOTORWAY, K.TRUNK, K.PRIMARY -> 8
        K.SECONDARY, K.TERTIARY -> 9
        K.POI -> 11
        else -> 10
    }

    /**
     * The real edges of an area's rings as an open path. Rings were cut into cells (with a little padding) and the
     * coastline's land polygons also at [cutBox]; edges made by those cuts are skipped, so only shores and park
     * borders are drawn. Cell coordinates run 0..1, so a cut edge lies entirely at ≤ 0 or ≥ 1 on one axis.
     */
    private fun buildOutline(path: Path, f: Feature, p: Placed, cutBox: RectF?) {
        path.rewind()
        val rings = f.rings!!
        val xy = f.xy
        val eps = 0.75f
        for (r in rings.indices) {
            val a = rings[r]
            val b = if (r + 1 < rings.size) rings[r + 1] else xy.size
            val cnt = (b - a) / 2
            if (cnt < 2) continue
            var pen = false
            for (k in 0 until cnt) {
                val i0 = a + 2 * k; val i1 = a + 2 * ((k + 1) % cnt)
                val u0 = xy[i0]; val v0 = xy[i0 + 1]; val u1 = xy[i1]; val v1 = xy[i1 + 1]
                val x0 = (p.ox + u0 * p.s).toFloat(); val y0 = (p.oy + v0 * p.s).toFloat()
                val x1 = (p.ox + u1 * p.s).toFloat(); val y1 = (p.oy + v1 * p.s).toFloat()
                val cut = (u0 <= 0f && u1 <= 0f) || (u0 >= 1f && u1 >= 1f) || (v0 <= 0f && v1 <= 0f) || (v0 >= 1f && v1 >= 1f) ||
                    (cutBox != null && (
                        (abs(x0 - cutBox.left) < eps && abs(x1 - cutBox.left) < eps) || (abs(x0 - cutBox.right) < eps && abs(x1 - cutBox.right) < eps) ||
                        (abs(y0 - cutBox.top) < eps && abs(y1 - cutBox.top) < eps) || (abs(y0 - cutBox.bottom) < eps && abs(y1 - cutBox.bottom) < eps)))
                if (cut) { pen = false; continue }
                if (!pen) { path.moveTo(x0, y0); pen = true }
                path.lineTo(x1, y1)
            }
        }
    }

    private fun buildLine(path: Path, f: Feature, p: Placed) {
        path.rewind()
        path.fillType = Path.FillType.WINDING
        val xy = f.xy
        var lx = 0f; var ly = 0f
        val n = xy.size / 2
        for (i in 0 until n) {
            val x = (p.ox + xy[2 * i] * p.s).toFloat(); val y = (p.oy + xy[2 * i + 1] * p.s).toFloat()
            if (i == 0) { path.moveTo(x, y); lx = x; ly = y }
            else if (abs(x - lx) + abs(y - ly) >= 0.6f || i == n - 1) { path.lineTo(x, y); lx = x; ly = y }
        }
    }

    private fun drawPoint(cv: Canvas, c: Ctx, f: Feature, p: Placed, tz: Int) {
        val x = (p.ox + f.xy[0] * p.s).toFloat(); val y = (p.oy + f.xy[1] * p.s).toFloat()
        when (f.kind) {
            K.STOP -> {
                val r = density * (if (tz >= 17) 3.4f else if (tz >= 16) 2.8f else 2.2f)
                c.fill.color = if (f.color == 0) WEB else f.color or 0xFF000000.toInt(); cv.drawCircle(x, y, r + density * 1.1f, c.fill)
                c.fill.color = 0xFFE8FBFD.toInt(); cv.drawCircle(x, y, r, c.fill)
            }
            K.STATION -> {
                val r = density * (if (tz >= 15) 4.6f else 3.4f)
                c.fill.color = f.color or 0xFF000000.toInt(); cv.drawCircle(x, y, r + density * 1.6f, c.fill)
                c.fill.color = 0xFFFFFFFF.toInt(); cv.drawCircle(x, y, r, c.fill)
            }
            K.POI -> {
                val r = density * (if (tz >= 18) 3.0f else 2.3f)
                c.fill.color = 0xFF101214.toInt(); cv.drawCircle(x, y, r + density, c.fill)
                c.fill.color = Poi.color(f.ref.toInt()); cv.drawCircle(x, y, r, c.fill)
            }
        }
    }

    private fun fits(c: Ctx, r: RectF): Boolean {
        val m = density * 2
        if (r.left < m || r.top < m || r.right > size - m || r.bottom > size - m) return false
        for (o in c.placed) if (RectF.intersects(o, r)) return false
        return true
    }

    private fun drawLabel(cv: Canvas, c: Ctx, p: Placed, tz: Int) {
        val f = p.f
        val name = f.name ?: return
        if (f.point) {
            val x = (p.ox + f.xy[0] * p.s).toFloat(); val y = (p.oy + f.xy[1] * p.s).toFloat()
            when (f.kind) {
                K.POI -> if (tz >= 18) {
                    c.text.textSize = density * 10f; c.halo.textSize = density * 10f
                    c.text.color = Poi.color(f.ref.toInt()); c.text.typeface = Typeface.DEFAULT; c.halo.typeface = Typeface.DEFAULT
                    text(cv, c, name, x, y + density * 14, center = true)
                }
            }
            return
        }
        // street name along the road
        if (!c.names.add(name)) return
        c.text.textSize = density * 10f; c.halo.textSize = density * 10f
        c.text.color = 0xFFAEB2B8.toInt(); c.text.typeface = Typeface.DEFAULT; c.halo.typeface = Typeface.DEFAULT
        val tw = c.text.measureText(name)
        val xy = f.xy
        val n = min(xy.size / 2, c.pts.size / 2)
        for (i in 0 until n) { c.pts[2 * i] = (p.ox + xy[2 * i] * p.s).toFloat(); c.pts[2 * i + 1] = (p.oy + xy[2 * i + 1] * p.s).toFloat() }
        // the longest fairly straight run inside the tile
        val m = density * 4
        var bestA = -1; var bestB = -1; var bestLen = 0f
        var a = 0
        while (a < n - 1) {
            var len = 0f
            var b = a
            val h0 = atan2(c.pts[2 * a + 3] - c.pts[2 * a + 1], c.pts[2 * a + 2] - c.pts[2 * a])
            while (b < n - 1) {
                val x0 = c.pts[2 * b]; val y0 = c.pts[2 * b + 1]; val x1 = c.pts[2 * b + 2]; val y1 = c.pts[2 * b + 3]
                if (x0 < m || y0 < m || x0 > size - m || y0 > size - m || x1 < m || y1 < m || x1 > size - m || y1 > size - m) break
                val h = atan2(y1 - y0, x1 - x0)
                var dh = abs(h - h0); if (dh > Math.PI) dh = (2 * Math.PI - dh).toFloat()
                if (dh > 0.45f) break
                len += hypot(x1 - x0, y1 - y0)
                b++
            }
            if (len > bestLen) { bestLen = len; bestA = a; bestB = b }
            a = max(b, a + 1)
        }
        if (bestA < 0 || bestLen < tw + density * 16) return
        val path = c.path
        path.rewind()
        val rev = c.pts[2 * bestB] < c.pts[2 * bestA]
        var bx0 = Float.MAX_VALUE; var by0 = Float.MAX_VALUE; var bx1 = -Float.MAX_VALUE; var by1 = -Float.MAX_VALUE
        for (k in 0..(bestB - bestA)) {
            val i = if (rev) bestB - k else bestA + k
            val x = c.pts[2 * i]; val y = c.pts[2 * i + 1]
            if (k == 0) path.moveTo(x, y) else path.lineTo(x, y)
            bx0 = min(bx0, x); by0 = min(by0, y); bx1 = max(bx1, x); by1 = max(by1, y)
        }
        val box = RectF(bx0 - density * 5, by0 - density * 5, bx1 + density * 5, by1 + density * 5)
        for (o in c.placed) if (RectF.intersects(o, box)) return
        c.placed.add(box)
        val off = (bestLen - tw) / 2
        cv.drawTextOnPath(name, path, off, density * 3.5f, c.halo)
        cv.drawTextOnPath(name, path, off, density * 3.5f, c.text)
    }

    private fun text(cv: Canvas, c: Ctx, s: String, x: Float, y: Float, center: Boolean) {
        val w = c.text.measureText(s)
        val left = if (center) x - w / 2 else x
        val r = RectF(left - density * 6, y - c.text.textSize - density * 3, left + w + density * 6, y + density * 6)
        if (!fits(c, r)) return
        c.placed.add(r)
        cv.drawText(s, left, y, c.halo)
        cv.drawText(s, left, y, c.text)
    }
}

/**
 * Renders tiles on background threads into a bounded memory cache. Only tiles wanted by the
 * latest frame are rendered, so panning never builds a backlog.
 */
class Tiles(threads: Int, cacheBytes: Int, private val render: (Int, Int, Int, Int) -> Bitmap?) {
    companion object {
        fun key(card: Int, z: Int, x: Int, y: Int): Long = (card.toLong() shl 58) or (z.toLong() shl 52) or (x.toLong() shl 26) or y.toLong()
    }

    @Volatile var onLoaded: (() -> Unit)? = null
    private val cache = object : LruCache<Long, Bitmap>(cacheBytes) {
        override fun sizeOf(key: Long, value: Bitmap) = value.byteCount
    }
    private val lock = Object()
    private val wanted = LinkedHashSet<Long>()
    private val inflight = HashSet<Long>()
    @Volatile private var stopped = false
    @Volatile private var gen = 0

    init {
        repeat(threads) { kotlin.concurrent.thread(isDaemon = true, name = "tiles-$it", priority = Thread.NORM_PRIORITY - 1) { work() } }
    }

    fun get(k: Long): Bitmap? = cache.get(k)
    fun beginFrame() = synchronized(lock) { wanted.clear() }
    fun want(k: Long) = synchronized(lock) { if (k !in inflight) wanted.add(k) }
    fun endFrame() = synchronized(lock) { if (wanted.isNotEmpty()) lock.notifyAll() }

    /** Drops every tile (new data, another look), or those of one card. */
    fun clear(card: Int = -1) {
        gen++
        if (card < 0) cache.evictAll() else for (k in cache.snapshot().keys) if ((k ushr 58).toInt() == card) cache.remove(k)
    }

    fun shutdown() {
        stopped = true
        onLoaded = null
        synchronized(lock) { wanted.clear(); lock.notifyAll() }
        cache.evictAll()
    }

    private fun work() {
        while (!stopped) {
            val k: Long = synchronized(lock) {
                while (!stopped && wanted.isEmpty()) lock.wait()
                if (stopped) return
                val it = wanted.iterator()
                val k = it.next()
                it.remove()
                inflight.add(k)
                k
            }
            val g = gen
            val z = ((k ushr 52) and 63L).toInt()
            val x = ((k ushr 26) and 0x3FFFFFFL).toInt()
            val y = (k and 0x3FFFFFFL).toInt()
            val bmp = try { render((k ushr 58).toInt(), z, x, y) } catch (_: Throwable) { null }
            synchronized(lock) { inflight.remove(k) }
            if (stopped) return
            // nothing to show (no data yet, or the tile failed): no redraw, else the frame asks for the same tile again
            // and the map redraws non-stop on a city that hasn't been synced
            if (bmp == null) continue
            if (g == gen) cache.put(k, bmp)
            onLoaded?.invoke()
        }
    }
}
