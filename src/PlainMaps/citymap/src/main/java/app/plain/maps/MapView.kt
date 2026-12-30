package app.plain.maps

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Canvas
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Rect
import android.graphics.RectF
import android.view.GestureDetector
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import kotlin.math.abs
import kotlin.math.floor
import kotlin.math.log10
import kotlin.math.log2
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.roundToInt

/**
 * A slippy map that only draws when something changes (gesture, tile arrived, new fix):
 * no continuous frames, so it costs nothing while idle.
 */
@SuppressLint("ViewConstructor")
class MapView(ctx: Context) : View(ctx) {

    /**
     * A line drawn over the map; parts are normalised-mercator x,y pairs. Its Path is built once per
     * zoom band and only moved while panning, so long routes cost almost nothing per frame.
     */
    class Line(val parts: List<DoubleArray>, val color: Int, val widthDp: Float, val casing: Boolean = true, val glow: Boolean = false, val dashed: Boolean = false) {
        internal var path: Path? = null
        internal var builtWorld = 0.0
        internal var x0 = 0.0
        internal var y0 = 0.0
    }

    /** A dot over the map; [glow] adds a soft halo (search results in view). */
    class Dot(val x: Double, val y: Double, val color: Int, val rDp: Float, val ring: Int = 0xFFFFFFFF.toInt(), val label: String? = null, val glow: Boolean = false)

    companion object {
        private const val VEIL = 0xA8000000.toInt()
        /** The round buttons' row over the map, in dp: the cities stay clear of it when all are shown. */
        private const val BUTTONS = 60f

        /** A search result's radius in dp. */
        fun hitRadius(z: Double) = (1.7 + (z - 10) * 0.28).coerceIn(1.7, 3.6).toFloat()

        /** Which of [ds] can be drawn at least [gap] pixels apart, the first ones preferred. Doesn't depend on what is in sight, so nothing jumps while panning. */
        fun apart(ds: List<Dot>, world: Double, gap: Double): List<Int> {
            val grid = HashMap<Long, ArrayList<Int>>()
            val out = ArrayList<Int>()
            for (i in ds.indices) {
                val gx = floor(ds[i].x * world / gap).toLong(); val gy = floor(ds[i].y * world / gap).toLong()
                var free = true
                for (x in gx - 1..gx + 1) for (y in gy - 1..gy + 1) grid[(x shl 32) or (y and 0xFFFFFFFFL)]?.forEach { k ->
                    if (kotlin.math.hypot((ds[k].x - ds[i].x) * world, (ds[k].y - ds[i].y) * world) < gap) free = false
                }
                if (free) { out.add(i); grid.getOrPut((gx shl 32) or (gy and 0xFFFFFFFFL)) { ArrayList(1) }.add(i) }
            }
            return out
        }

        /** The least zoom before the cards are laid out; then the one that shows them all ([minZ]). */
        const val MIN_Z = 6.5
        const val MAX_Z = 20.0
        const val MAX_TILE_Z = 19
        private const val GLIDE_TAU = 0.16
        /** A tap picks this circle; holding grows it to [HOLD_MAX_M] over [HOLD_GROW_S]. */
        const val HOLD_MIN_M = 100.0
        const val HOLD_MAX_M = 400.0
        private const val HOLD_GROW_S = 1.5

        /**
         * One overlay worker for the process (a daemon thread): a worker per MapView was never shut down, so every
         * activity re-creation (language change, process kept) left a thread behind.
         */
        private val OVERLAY = java.util.concurrent.Executors.newSingleThreadExecutor { r -> Thread(r, "map-overlay").apply { isDaemon = true } }
    }

    var cx = Geo.mx(28.98)
    var cy = Geo.my(41.03)
    var zoom = 11.0

    private val density = resources.displayMetrics.density
    /** Tiles are drawn a little larger on dense screens so text stays readable. */
    val tilePx = (256.0 * (density / 2f).coerceIn(1f, 2f)).roundToInt()

    var tiles: Tiles? = null
        set(v) {
            field?.onLoaded = null
            field = v
            v?.onLoaded = { postInvalidate() }
        }

    var lines: List<Line> = emptyList()
        set(v) { field = v; overlayChanged() }
    var dots: List<Dot> = emptyList()
        set(v) { field = v; overlayChanged() }
    /** A dashed circle: x, y (normalised) and radius in metres. */
    var circle: DoubleArray? = null
        set(v) { field = v; invalidate() }

    // ------------------------------------------------------------------ cards
    /** The cities. [cx], [cy], [lines], [dots], [circle] and the position are in the real coordinates of the [active] one. */
    var cards: List<Card> = emptyList()
        private set
    var active = 0
        private set
    var minZ = MIN_Z
        private set
    private var boardW = 1e-3
    private var boardH = 1e-3

    /** Asked before the map makes the city in its middle the active one by itself (not while a sheet of another city is open). */
    var maySwitch: () -> Boolean = { true }
    /** The active city changed, or is about to be used: called before a tap or a hold in another city's card is passed on. */
    var onActive: ((Int) -> Unit)? = null
    /** An icon was tapped. */
    var onMark: ((Mark) -> Unit)? = null
    /** A tap on a card seen from far away flies to it, except when this is false. */
    var fliesOnTap: (Int) -> Boolean = { true }

    fun setCards(l: List<Card>, act: Int = active) { cards = l; active = act.coerceIn(0, l.size - 1); layoutCards() }

    /** Places the cards again (new data with another area, another screen size); the map keeps showing the same place. */
    fun layoutCards() {
        if (cards.isEmpty() || width == 0) return
        val w = width - density * 20; val h = (height - padTop - minOf(padBottom, height / 4) - density * (16 + BUTTONS)).coerceAtLeast(height / 4f)
        val b = Board.layout(cards, w.toDouble() / h)
        boardW = b[0]; boardH = b[1]
        minZ = min(log2(w / (tilePx * boardW)), log2(h / (tilePx * boardH))).coerceIn(4.0, 9.0)
        zoom = zoom.coerceIn(minZ, MAX_Z)
        clampCentre()
        changed()
    }

    /** From the active city's coordinates to card [i]'s: add this. */
    private fun dx(i: Int) = cards[active].ox - cards[i].ox
    private fun dy(i: Int) = cards[active].oy - cards[i].oy

    /** Makes [i] the active card; the view stays where it is. */
    fun activate(i: Int) {
        if (i == active || i !in cards.indices) return
        cx += dx(i); cy += dy(i)
        active = i
        front = null; frontVersion = -1; overlayVersion++
        onActive?.invoke(i)
    }

    /** The card at a point given in the active card's coordinates, or -1. */
    fun cardAt(x: Double, y: Double): Int {
        if (cards.isEmpty()) return -1
        if (cards[active].holds(x, y)) return active
        return cards.indices.firstOrNull { cards[it].holds(x + dx(it), y + dy(it)) } ?: -1
    }

    /** The card with this place, best the active one, then one with data (cities overlap: Kocaeli also covers eastern İstanbul). */
    fun cardOf(lat: Double, lon: Double): Int {
        val x = Geo.mx(lon); val y = Geo.my(lat)
        val l = cards.indices.filter { cards[it].holds(x, y) }
        return if (active in l) active else l.filter { cards[it].ready }.ifEmpty { l }
            .minByOrNull { val c = cards[it]; kotlin.math.hypot((c.rect[0] + c.rect[2]) / 2 - x, (c.rect[1] + c.rect[3]) / 2 - y) } ?: -1
    }

    /** Zoom and middle that show card [i] whole, in the active card's coordinates. */
    private fun whole(i: Int): DoubleArray {
        val c = cards[i]
        val w = width - density * 16; val h = (height - padTop - padBottom - density * 50).coerceAtLeast(height / 4f)
        val z = min(log2(w / (tilePx * c.w)), log2(h / (tilePx * c.h))).coerceIn(minZ, MAX_Z)
        val wd = tilePx * 2.0.pow(z)
        return doubleArrayOf((c.rect[0] + c.rect[2]) / 2 - dx(i), (c.rect[1] + c.rect[3]) / 2 - dy(i) + ((padBottom - padTop) / 2.0 - density * 12) / wd, z)
    }

    /** All cities, or one, in view. */
    fun showAll() = fly(boardW / 2 - cards[active].ox, boardH / 2 - cards[active].oy + ((padBottom + density * BUTTONS - padTop) / 2.0) / (tilePx * 2.0.pow(minZ)), minZ)
    fun showCard(i: Int) { val t = whole(i); fly(t[0], t[1], t[2]) }

    /** Is this card far smaller than the screen? */
    fun far(i: Int) = i in cards.indices && whole(i)[2] > zoom + 0.35

    private var flight: android.animation.ValueAnimator? = null

    private fun fly(x1: Double, y1: Double, z1: Double) {
        stopGlide(); flight?.cancel()
        follow = false
        val x0 = cx; val y0 = cy; val z0 = zoom
        flight = android.animation.ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 280
            val board = active
            val fx = cards[active].ox; val fy = cards[active].oy
            addUpdateListener {
                val t = (it.animatedValue as Float).toDouble()
                val dz = z1 - z0
                // moves so that the growing map seems to open around one point
                val k = if (abs(dz) < 0.01) t else (1 - 2.0.pow(-dz * t)) / (1 - 2.0.pow(-dz))
                zoom = z0 + dz * t
                // (the active card may change on the way)
                val sx = if (board == active) 0.0 else fx - cards[active].ox; val sy = if (board == active) 0.0 else fy - cards[active].oy
                cx = x0 + (x1 - x0) * k + sx; cy = y0 + (y1 - y0) * k + sy
                changed()
            }
            start()
        }
    }

    private fun clampCentre() {
        if (cards.isEmpty()) return
        val a = cards[active]
        cx = cx.coerceIn(-a.ox, boardW - a.ox); cy = cy.coerceIn(-a.oy, boardH - a.oy + padBottom / 2.0 / world())
    }

    /** The city in the middle of the screen becomes the active one, as long as nothing of the old one is open. */
    private fun follow() {
        if (cards.isEmpty()) return
        val y = cy - ((padBottom - padTop) / 2.0) / world()
        val i = cardAt(cx, y)
        if (i >= 0 && i != active && maySwitch()) activate(i)
    }

    var follow = false
    var onTap: ((Double, Double, Float, Float) -> Unit)? = null
    var onUserMove: (() -> Unit)? = null
    var onViewChanged: (() -> Unit)? = null
    var padTop = 0
    var padBottom = 0
        set(v) { field = v; invalidate() }

    private var meLat = Double.NaN
    private var meLon = Double.NaN
    private var meAcc = 0f
    /** When the shown position was measured; after a minute without news it is drawn grey. */
    private var meTime = 0L
    private val greyOut = Runnable { invalidate() }
    private var pendingFit: DoubleArray? = null

    private val tilePaint = Paint(Paint.FILTER_BITMAP_FLAG)
    private val linePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND }
    private val casePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND; color = 0xCC000000.toInt() }
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val circlePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE; strokeWidth = density * 1.5f; color = 0xCCFFFFFF.toInt()
        pathEffect = DashPathEffect(floatArrayOf(density * 6, density * 5), 0f)
    }
    private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFFFFFFF.toInt(); textSize = density * 11; setShadowLayer(density * 2, 0f, 0f, 0xFF000000.toInt())
    }
    private val labelPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xFFFFFFFF.toInt(); textSize = density * 11.5f; typeface = android.graphics.Typeface.create("sans-serif-medium", android.graphics.Typeface.NORMAL) }
    private val labelHalo = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFF000000.toInt(); textSize = density * 11.5f; typeface = android.graphics.Typeface.create("sans-serif-medium", android.graphics.Typeface.NORMAL)
        style = Paint.Style.STROKE; strokeWidth = density * 2.6f; strokeJoin = Paint.Join.ROUND
    }
    private val scalePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFFFFFFF.toInt(); strokeWidth = density * 2; style = Paint.Style.STROKE
        setShadowLayer(density * 2, 0f, 0f, 0xFF000000.toInt())
    }
    private val path = Path()
    private val dst = RectF()
    private val src = Rect()

    // ------------------------------------------------------------------ geometry
    fun world() = tilePx * 2.0.pow(zoom)
    fun xToM(sx: Float) = cx + (sx - width / 2.0) / world()
    fun yToM(sy: Float) = cy + (sy - height / 2.0) / world()
    fun sx(mx: Double) = ((mx - cx) * world() + width / 2.0).toFloat()
    fun sy(my: Double) = ((my - cy) * world() + height / 2.0).toFloat()

    /** The part of the map not covered by the bars: normalised x0, y0, x1, y1. */
    fun visibleNorm() = doubleArrayOf(xToM(0f), yToM(padTop.toFloat()), xToM(width.toFloat()), yToM((height - padBottom).toFloat()))

    /** Metres per screen pixel at the centre. */
    fun metersPerPx() = Geo.metersPerUnit(Geo.lat(cy)) / world()

    fun centerOn(lat: Double, lon: Double, z: Double? = null) {
        cx = Geo.mx(lon); cy = Geo.my(lat)
        if (z != null) zoom = z.coerceIn(minZ, MAX_Z)
        // keep the point in the visible part above the sheet
        cy += ((padBottom - padTop) / 2.0) / world()
        changed()
    }

    /** Fits a normalised box (x0, y0, x1, y1) into the visible area. */
    fun fit(b: DoubleArray, maxZoom: Double = 17.0) {
        if (width == 0 || height == 0) { pendingFit = b; return }
        val pad = density * 40
        val w = (width - 2 * pad).coerceAtLeast(width / 2f)
        val h = (height - padTop - padBottom - 2 * pad).coerceAtLeast(height / 4f)
        val dx = (b[2] - b[0]).coerceAtLeast(1e-9)
        val dy = (b[3] - b[1]).coerceAtLeast(1e-9)
        zoom = min(log2(w / (tilePx * dx)), log2(h / (tilePx * dy))).coerceIn(minZ, maxZoom)
        cx = (b[0] + b[2]) / 2
        cy = (b[1] + b[3]) / 2 + ((padBottom - padTop) / 2.0) / world()
        follow = false
        changed()
    }

    fun setMe(lat: Double, lon: Double, acc: Float, time: Long = System.currentTimeMillis()) {
        meLat = lat; meLon = lon; meAcc = acc; meTime = time
        removeCallbacks(greyOut)
        val left = 60_000 - (System.currentTimeMillis() - time)
        if (left > 0) postDelayed(greyOut, left + 50)
        if (follow) { cx = Geo.mx(lon); cy = Geo.my(lat) + ((padBottom - padTop) / 2.0) / world() }
        invalidate()
    }

    fun clearMe() { meLat = Double.NaN; invalidate() }

    /** The last position is known (shown live or grey). */
    fun hasMe() = !meLat.isNaN()
    fun meLat() = meLat
    fun meLon() = meLon

    private fun changed() {
        follow()
        invalidate()
        onViewChanged?.invoke()
    }

    private fun zoomAround(fx0: Float, fy0: Float, dz: Double) {
        val fx = if (follow) width / 2f else fx0
        val fy = if (follow) height / 2f else fy0
        val mx = xToM(fx); val my = yToM(fy)
        zoom = (zoom + dz).coerceIn(minZ, MAX_Z)
        val w = world()
        cx = mx - (fx - width / 2.0) / w
        cy = my - (fy - height / 2.0) / w
        clampCentre()
        changed()
    }

    override fun onSizeChanged(w: Int, h: Int, ow: Int, oh: Int) {
        super.onSizeChanged(w, h, ow, oh)
        layoutCards()
        pendingFit?.let { pendingFit = null; fit(it) }
    }

    // ------------------------------------------------------------------ gestures
    private var scaledSinceDown = false
    private var twoFingerT = 0L
    private var twoFingerMove = 0.0
    private var twoFingerScale = 0.0
    private val slop = android.view.ViewConfiguration.get(ctx).scaledTouchSlop

    private val scaler = ScaleGestureDetector(ctx, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
        override fun onScale(d: ScaleGestureDetector): Boolean {
            scaledSinceDown = true
            val dz = log2(d.scaleFactor.toDouble())
            twoFingerScale += abs(dz)
            zoomAround(d.focusX, d.focusY, dz)
            return true
        }
    }).apply { isQuickScaleEnabled = true }

    private val gestures = GestureDetector(ctx, object : GestureDetector.SimpleOnGestureListener() {
        override fun onDown(e: MotionEvent) = true

        override fun onScroll(e1: MotionEvent?, e2: MotionEvent, dx: Float, dy: Float): Boolean {
            if (scaler.isInProgress) return true
            if (e2.pointerCount > 1) twoFingerMove += kotlin.math.hypot(dx.toDouble(), dy.toDouble())
            panBy(dx.toDouble(), dy.toDouble())
            return true
        }

        override fun onFling(e1: MotionEvent?, e2: MotionEvent, vx: Float, vy: Float): Boolean {
            if (scaledSinceDown || e2.pointerCount > 1 || twoFingerT != 0L) return false
            startGlide(vx, vy)
            return true
        }

        override fun onDoubleTap(e: MotionEvent) = true

        override fun onDoubleTapEvent(e: MotionEvent): Boolean {
            if (e.actionMasked == MotionEvent.ACTION_UP && !scaledSinceDown) zoomAround(e.x, e.y, 1.0)
            return true
        }

        override fun onSingleTapConfirmed(e: MotionEvent): Boolean {
            val hit = shown.filter { kotlin.math.hypot(it.second - e.x, it.third - e.y) < density * 22 }.minByOrNull { kotlin.math.hypot(it.second - e.x, it.third - e.y) }
            if (hit != null) { onMark?.invoke(hit.first); return true }
            val i = cardAt(xToM(e.x), yToM(e.y))
            if (i < 0) return true // between the cards
            activate(i)
            if (far(i) && fliesOnTap(i)) showCard(i)
            else onTap?.invoke(Geo.lat(yToM(e.y)), Geo.lon(xToM(e.x)), e.x, e.y)
            return true
        }

        override fun onLongPress(e: MotionEvent) {
            if (onHold == null || scaledSinceDown || e.pointerCount > 1) return
            val i = cardAt(xToM(e.x), yToM(e.y))
            if (i < 0 || far(i)) return
            activate(i)
            holdX = xToM(e.x); holdY = yToM(e.y); holdT = System.nanoTime()
            holdR = HOLD_MIN_M
            performHapticFeedback(android.view.HapticFeedbackConstants.LONG_PRESS)
            removeCallbacks(grow); postOnAnimation(grow)
            invalidate()
        }
    })

    // ------------------------------------------------------------------ press and hold: a circle that grows while held
    /** A hold was released: lat, lon and the circle's radius in metres. */
    var onHold: ((Double, Double, Double) -> Unit)? = null
    private var holdX = 0.0
    private var holdY = 0.0
    private var holdT = 0L
    /** Radius of the growing circle in metres; 0 = no hold in progress. */
    private var holdR = 0.0
    private val grow = object : Runnable {
        override fun run() {
            if (holdR <= 0.0) return
            val f = ((System.nanoTime() - holdT) / 1e9 / HOLD_GROW_S).coerceIn(0.0, 1.0)
            val r = HOLD_MIN_M + (HOLD_MAX_M - HOLD_MIN_M) * f
            if (r >= HOLD_MAX_M && holdR < HOLD_MAX_M) performHapticFeedback(android.view.HapticFeedbackConstants.CLOCK_TICK)
            holdR = r
            invalidate()
            if (f < 1.0) postOnAnimation(this)
        }
    }

    private fun endHold(fire: Boolean) {
        if (holdR <= 0.0) return
        val r = holdR
        holdR = 0.0
        removeCallbacks(grow)
        invalidate()
        if (fire) onHold?.invoke(Geo.lat(holdY), Geo.lon(holdX), (r / 10).roundToInt() * 10.0)
    }

    private fun panBy(dx: Double, dy: Double) {
        val w = world()
        cx += dx / w
        cy += dy / w
        clampCentre()
        if (follow) { follow = false; onUserMove?.invoke() }
        changed()
    }

    private var glideVx = 0.0
    private var glideVy = 0.0
    private var glideT = 0L
    private val glide = object : Runnable {
        override fun run() {
            val now = System.nanoTime()
            val dt = ((now - glideT) / 1e9).coerceIn(0.0, 0.05)
            glideT = now
            val k = kotlin.math.exp(-dt / GLIDE_TAU)
            glideVx *= k; glideVy *= k
            if (kotlin.math.hypot(glideVx, glideVy) < 40 * density) { stopGlide(); return }
            panBy(-glideVx * dt, -glideVy * dt)
            postOnAnimation(this)
        }
    }

    private fun startGlide(vx: Float, vy: Float) {
        val max = 5000.0 * density / 2.75
        val v = kotlin.math.hypot(vx.toDouble(), vy.toDouble())
        val s = if (v > max) max / v else 1.0
        glideVx = vx * s; glideVy = vy * s
        if (kotlin.math.hypot(glideVx, glideVy) < 150 * density) return
        glideT = System.nanoTime()
        removeCallbacks(glide)
        postOnAnimation(glide)
    }

    private fun stopGlide() {
        glideVx = 0.0; glideVy = 0.0
        removeCallbacks(glide)
    }

    override fun onDetachedFromWindow() {
        stopGlide()
        endHold(false)
        super.onDetachedFromWindow()
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> { stopGlide(); flight?.cancel(); endHold(false); scaledSinceDown = false; twoFingerT = 0L }
            MotionEvent.ACTION_UP -> if (holdR > 0.0) {
                endHold(true)
                gestures.onTouchEvent(e) // lets the detector finish its long press
                return true
            } else sharpenAfterPinch()
            MotionEvent.ACTION_CANCEL -> endHold(false)
            MotionEvent.ACTION_POINTER_DOWN -> if (holdR > 0.0) endHold(false) else if (e.pointerCount == 2) {
                twoFingerT = e.eventTime; twoFingerMove = 0.0; twoFingerScale = 0.0
            } else twoFingerT = -1L
            MotionEvent.ACTION_POINTER_UP -> if (e.pointerCount == 2 && twoFingerT > 0L) {
                if (e.eventTime - twoFingerT < 300 && twoFingerMove < slop && twoFingerScale < 0.07) {
                    zoomAround((e.getX(0) + e.getX(1)) / 2, (e.getY(0) + e.getY(1)) / 2, -1.0)
                }
                twoFingerT = -1L
            }
        }
        scaler.onTouchEvent(e)
        gestures.onTouchEvent(e)
        return true
    }

    // ------------------------------------------------------------------ drawing
    override fun onDraw(c: Canvas) {
        c.drawColor(TileRenderer.NODATA)
        val w = width.toDouble()
        val h = height.toDouble()
        val world = world()
        val ox = cx * world - w / 2
        val oy = cy * world - h / 2
        shown.clear()
        tiles?.let { t ->
            t.beginFrame()
            for (i in cards.indices) drawCard(c, t, i, world, w, h)
            t.endFrame()
        }
        val dim = dimmed
        taken.clear()
        if (dim) {
            // search results: everything else steps back behind a dark veil
            for (i in cards.indices) if (place(i, world)) drawMarks(c, i, world)
            for (i in cards.indices) if (place(i, world)) drawLabels(c, i, world)
            c.drawColor(VEIL)
        }
        circle?.let { ci ->
            val r = (ci[2] / Geo.metersPerUnit(Geo.lat(ci[1])) * world).toFloat()
            // outline only: a filled disc would light every pixel inside it (OLED)
            c.drawCircle((ci[0] * world - ox).toFloat(), (ci[1] * world - oy).toFloat(), r, circlePaint)
        }
        if (holdR > 0.0) {
            val r = (holdR / Geo.metersPerUnit(Geo.lat(holdY)) * world).toFloat()
            val x = (holdX * world - ox).toFloat(); val y = (holdY * world - oy).toFloat()
            fill.color = 0x2826C6DA
            c.drawCircle(x, y, r, fill)
            c.drawCircle(x, y, r, circlePaint)
            val label = Fmt.dist(holdR)
            c.drawText(label, x - labelPaint.measureText(label) / 2, y - r - density * 6, labelHalo)
            c.drawText(label, x - labelPaint.measureText(label) / 2, y - r - density * 6, labelPaint)
        }
        drawOverlayCache(c, world, ox, oy, w, h)
        // the marks of every card first: names make room for them
        if (!dim) for (i in cards.indices) if (place(i, world)) drawMarks(c, i, world)
        for (i in cards.indices) if (place(i, world)) { if (!dim) drawLabels(c, i, world); drawMe(c, i, world) }
        if (zoom >= 9.3) { drawScale(c, world); if (Style.fishing && !dim) drawLegend(c) }
    }

    // ---- cards
    private val cardR = RectF()
    private val clip = Path()
    private val cardLine = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = density * 1.2f }
    private val medium = android.graphics.Typeface.create("sans-serif-medium", android.graphics.Typeface.NORMAL)
    private val titlePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xFFEDEDED.toInt(); textSize = density * 14; typeface = medium }
    private val smallPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xFF9AA0A6.toInt(); textSize = density * 11.5f }

    /** Card [i]'s place on the screen into [cardR]; false when it is out of sight. */
    private fun place(i: Int, world: Double): Boolean {
        val k = cards[i]; val x = dx(i); val y = dy(i)
        cardR.set(((k.rect[0] - x - cx) * world + width / 2.0).toFloat(), ((k.rect[1] - y - cy) * world + height / 2.0).toFloat(),
            ((k.rect[2] - x - cx) * world + width / 2.0).toFloat(), ((k.rect[3] - y - cy) * world + height / 2.0).toFloat())
        return cardR.right > 0 && cardR.bottom > 0 && cardR.left < width && cardR.top < height + density * 30
    }

    private fun drawCard(c: Canvas, t: Tiles, i: Int, world: Double, w: Double, h: Double) {
        if (!place(i, world)) return
        val k = cards[i]
        val r = density * 12
        // (a rounded clip only while an edge is in sight)
        val edge = cardR.left > 0 || cardR.top > 0 || cardR.right < width || cardR.bottom < height
        if (edge) {
            c.save()
            clip.rewind(); clip.addRoundRect(cardR, r, r, Path.Direction.CW)
            c.clipPath(clip)
        }
        if (k.ready) {
            val ox = (cx + dx(i)) * world - w / 2; val oy = (cy + dy(i)) * world - h / 2
            drawTiles(c, t, i, world, ox, oy, w, h)
        } else if (cardR.width() > density * 70) {
            val s = k.status.ifEmpty { app.plain.lang.tr("Tap to download", "İndirmek için dokunun") }
            var line = s
            while (line.length > 3 && smallPaint.measureText(line) > cardR.width() - density * 8) line = line.dropLast(2) + "…"
            c.drawText(line, cardR.centerX() - smallPaint.measureText(line) / 2, cardR.centerY() + density * 4, smallPaint)
        }
        if (!edge) return
        c.restore()
        cardLine.color = if (k.ready) 0xFF4A5560.toInt() else 0xFF2E3338.toInt()
        c.drawRoundRect(cardR, r, r, cardLine)
        // the name above it; it slides along while only a part of the card is in sight
        val x = maxOf(cardR.left + density * 4, density * 12)
        val y = cardR.top - density * 6
        if (y > padTop && x + titlePaint.measureText(k.title) < maxOf(cardR.right, x + 1) + density * 40) {
            c.drawText(k.title, x, y, titlePaint)
            if (k.ready && k.status.isNotEmpty()) c.drawText(k.status, x + titlePaint.measureText(k.title) + density * 8, y, smallPaint)
        }
    }

    // ---- names and icons, always at the same size
    /** Icons on the screen now, for taps. */
    private val shown = ArrayList<Triple<Mark, Float, Float>>()
    private val taken = ArrayList<RectF>()
    private val cells = HashSet<Long>()
    private val namePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { textSize = density * 11 }
    private val nameHalo = Paint(namePaint).apply { color = 0xE6000000.toInt(); style = Paint.Style.STROKE; strokeWidth = density * 2.4f; strokeJoin = Paint.Join.ROUND }
    private val glyphPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { textAlign = Paint.Align.CENTER; color = 0xFFFFFFFF.toInt() }

    private fun nameStyle(rank: Int) {
        val big = rank <= 2
        namePaint.typeface = if (big || rank == Label.STATION) medium else android.graphics.Typeface.DEFAULT
        namePaint.textSize = density * (if (big) 12f else 11f)
        namePaint.color = when { big -> 0xFFDADDE1.toInt(); rank == Label.STATION -> 0xFFF2F2F2.toInt(); rank == 3 -> 0xFFB4B9C0.toInt(); else -> 0xFF949AA2.toInt() }
        nameHalo.typeface = namePaint.typeface; nameHalo.textSize = namePaint.textSize
    }

    private fun drawLabels(c: Canvas, i: Int, world: Double) {
        val k = cards[i]
        if (k.labels.isEmpty() || !Style.names) return
        val step = floor(zoom * 2).toInt()
        val pick = k.chosen.getOrPut(step) { Label.choose(k.labels, step / 2.0, tilePx * 2.0.pow(step / 2.0), density) { l -> nameStyle(l.rank); namePaint.measureText(l.name) } }
        val x0 = cx + dx(i); val y0 = cy + dy(i)
        for (n in pick) {
            val l = k.labels[n]
            val x = ((l.x - x0) * world + width / 2.0).toFloat(); val y = ((l.y - y0) * world + height / 2.0).toFloat()
            if (x < -200 || y < padTop - 20 || x > width + 200 || y > height - padBottom + 20) continue
            nameStyle(l.rank)
            val w = namePaint.measureText(l.name)
            val left = if (l.rank == Label.STATION) x + density * 7 else x - w / 2
            if (left < cardR.left + 2 || left + w > cardR.right - 2) continue
            dst.set(left, y - density * 8, left + w, y + density * 5)
            if (taken.any { RectF.intersects(it, dst) }) continue
            c.drawText(l.name, left, y + density * 4, nameHalo)
            c.drawText(l.name, left, y + density * 4, namePaint)
        }
    }

    private fun drawMarks(c: Canvas, i: Int, world: Double) {
        val k = cards[i]
        if (k.marks.isEmpty()) return
        val x0 = cx + dx(i); val y0 = cy + dy(i)
        val first = shown.size
        cells.clear()
        for (m in k.marks) {
            val x = ((m.x - x0) * world + width / 2.0).toFloat(); val y = ((m.y - y0) * world + height / 2.0).toFloat()
            if (x < cardR.left - 1 || x > cardR.right + 1 || y < cardR.top - 1 || y > cardR.bottom + 1 || x < -40 || y < -40 || x > width + 40 || y > height + 40) continue
            val dot = m.kind == Mark.CAMERA && zoom < 14.0
            // seen from far away, cameras would cover the city: few and small dots, none on the board of all cities
            if (dot) {
                if (zoom < 9) continue
                val gap = density * 11 / world
                if (!cells.add((floor(m.x / gap).toLong() shl 32) or floor(m.y / gap).toLong())) continue
            }
            val r = density * (when { dot -> hitRadius(zoom); m.kind == Mark.PLACE -> if (zoom < 10) 11.5f else 14f; m.kind == Mark.CAMERA -> 10f; else -> if (zoom < 10) 9.5f else 12f })
            // the user's own places always show; of the others one wins where they would cover each other
            dst.set(x - r, y - r, x + r, y + r)
            if (m.kind != Mark.PLACE && !dot && taken.any { val o = RectF(it); o.intersect(dst) && o.width() * o.height() > r * r * 0.9f }) continue
            shown.add(Triple(m, x, y))
            if (m.kind == Mark.PLACE) {
                fill.color = (m.color and 0xFFFFFF) or 0x38000000; c.drawCircle(x, y, r * 1.75f, fill)
                fill.color = (m.color and 0xFFFFFF) or 0x60000000; c.drawCircle(x, y, r * 1.35f, fill)
            }
            fill.color = m.color; c.drawCircle(x, y, if (dot) r else r + density * 1.6f, fill)
            if (dot) continue
            fill.color = 0xFF101214.toInt(); c.drawCircle(x, y, r, fill)
            glyphPaint.textSize = r * 1.22f
            c.drawText(m.glyph, x, y + r * 0.44f, glyphPaint)
            taken.add(RectF(dst))
        }
        for (n in first until shown.size) {
            val (m, x, y) = shown[n]
            if (m.kind == Mark.CAMERA && zoom < 14.0) continue
            val r = density * (if (m.kind == Mark.PLACE) 14f else if (m.kind == Mark.CAMERA) 10f else 12f)
            val from = when (m.kind) { Mark.PLACE -> 10.0; Mark.FISH -> 9.3; else -> 15.0 }
            if (m.label == null || zoom < from) continue
            nameStyle(if (m.kind == Mark.PLACE) 1 else 3)
            if (m.kind == Mark.PLACE) namePaint.color = readable(m.color)
            val s = if (m.label.length > 26) m.label.take(25) + "…" else m.label
            val w = namePaint.measureText(s)
            val b = RectF(x - w / 2, y + r + density * 3, x + w / 2, y + r + density * 16)
            if (taken.any { RectF.intersects(it, b) }) continue
            taken.add(b)
            c.drawText(s, b.left, b.bottom - density * 3, nameHalo)
            c.drawText(s, b.left, b.bottom - density * 3, namePaint)
        }
    }

    private fun drawTiles(c: Canvas, p: Tiles, card: Int, world: Double, ox: Double, oy: Double, w: Double, h: Double) {
        val tz = zoom.roundToInt().coerceIn(0, MAX_TILE_Z)
        val n = 1 shl tz
        val ts = world / n
        // only what lies in the card
        val b = cards[card].rect
        val x0 = floor(maxOf(ox / ts, b[0] * n)).toInt().coerceAtLeast(0)
        val x1 = floor(min((ox + w) / ts, b[2] * n)).toInt().coerceAtMost(n - 1)
        val y0 = floor(maxOf(oy / ts, b[1] * n)).toInt().coerceAtLeast(0)
        val y1 = floor(min((oy + h) / ts, b[3] * n)).toInt().coerceAtMost(n - 1)
        if (x0 > x1 || y0 > y1) return
        val ccx = (ox + w / 2) / ts
        val ccy = (oy + h / 2) / ts
        val list = ArrayList<Long>((x1 - x0 + 1) * (y1 - y0 + 1))
        for (y in y0..y1) for (x in x0..x1) list.add((x.toLong() shl 32) or y.toLong())
        list.sortBy { val x = (it ushr 32).toInt(); val y = it.toInt(); (x + 0.5 - ccx).pow(2) + (y + 0.5 - ccy).pow(2) }
        for (t in list) {
            val x = (t ushr 32).toInt()
            val y = t.toInt()
            dst.set(floor(x * ts - ox).toFloat(), floor(y * ts - oy).toFloat(), floor((x + 1) * ts - ox).toFloat(), floor((y + 1) * ts - oy).toFloat())
            drawTile(c, p, card, tz, x, y)
        }
    }

    /** The tile, or the best cached ancestor scaled up while it renders. */
    private fun drawTile(c: Canvas, p: Tiles, card: Int, z: Int, x: Int, y: Int) {
        var requested = false
        for (d in 0..6) {
            val pz = z - d
            if (pz < 0) break
            val px = x shr d
            val py = y shr d
            val k = Tiles.key(card, pz, px, py)
            val bmp = p.get(k)
            if (bmp != null) {
                if (d == 0) c.drawBitmap(bmp, null, dst, tilePaint)
                else {
                    val sub = bmp.width.toFloat() / (1 shl d)
                    val sx = (x - (px shl d)) * sub
                    val sy = (y - (py shl d)) * sub
                    src.set(sx.toInt(), sy.toInt(), (sx + sub).roundToInt(), (sy + sub).roundToInt())
                    c.drawBitmap(bmp, src, dst, tilePaint)
                }
                return
            }
            if (!requested) { p.want(k); requested = true }
        }
    }

    // ------------------------------------------------------------------ overlay cache
    // Selected lines and dots are drawn once, on a worker thread, into a bitmap a bit larger than
    // the screen. Panning only moves that bitmap (pinching scales it until a sharp one is ready),
    // so a selection with two dozen long routes pans as smoothly as the bare map. Everything the
    // worker touches (the paints below and each Line's Path) is used by the worker only.
    private val overlayExec get() = OVERLAY
    private var overlayVersion = 0
    private var front: android.graphics.Bitmap? = null
    private var frontVersion = -1
    private var frontWorld = 1.0
    private var frontOx = 0.0
    private var frontOy = 0.0
    private var spare: android.graphics.Bitmap? = null
    private var overlayBusy = false
    private var overlayAgain = false
    private val bmpPaint = Paint(Paint.FILTER_BITMAP_FLAG)
    private val oFill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val oLabel = Paint(labelPaint)
    private val oHalo = Paint(labelHalo)

    private fun overlayChanged() {
        overlayVersion++
        requestOverlay()
        invalidate()
    }

    /** After a pinch the overlay is a scaled copy: redraw it sharp at the new zoom. */
    private fun sharpenAfterPinch() {
        if (front != null && abs(world() / frontWorld - 1.0) > 0.01) requestOverlay()
    }

    private fun marginX() = (width * 0.35).roundToInt()
    private fun marginY() = (height * 0.2).roundToInt()

    private fun requestOverlay() {
        if (lines.isEmpty() && dots.isEmpty()) { front = null; spare = null; return }
        if (width == 0 || height == 0) return
        if (overlayBusy) { overlayAgain = true; return }
        overlayBusy = true
        val world = world()
        val mx = marginX(); val my = marginY()
        val bw = width + 2 * mx; val bh = height + 2 * my
        val bOx = cx * world - width / 2.0 - mx
        val bOy = cy * world - height / 2.0 - my
        val ver = overlayVersion
        val ls = lines; val ds = dots
        val bmp = spare?.takeIf { it.width == bw && it.height == bh } ?: android.graphics.Bitmap.createBitmap(bw, bh, android.graphics.Bitmap.Config.ARGB_8888)
        spare = null
        overlayExec.execute {
            try {
                bmp.eraseColor(0)
                val c = Canvas(bmp)
                for (l in ls) drawOverlay(c, l, world, bOx, bOy)
                drawDots(c, ds, world, bOx, bOy, bw.toDouble(), bh.toDouble())
            } catch (_: Exception) {
            }
            post {
                overlayBusy = false
                if (ver == overlayVersion) {
                    val old = front
                    front = bmp; frontVersion = ver; frontWorld = world; frontOx = bOx; frontOy = bOy
                    spare = old
                } else spare = bmp
                invalidate()
                if (overlayAgain) { overlayAgain = false; requestOverlay() }
            }
        }
    }

    private fun drawOverlayCache(c: Canvas, world: Double, ox: Double, oy: Double, w: Double, h: Double) {
        if (lines.isEmpty() && dots.isEmpty()) return
        val f = front
        if (f == null || frontVersion != overlayVersion) { requestOverlay(); return }
        val ratio = world / frontWorld
        val left = (frontOx * ratio - ox).toFloat()
        val top = (frontOy * ratio - oy).toFloat()
        c.save()
        c.translate(left, top)
        c.scale(ratio.toFloat(), ratio.toFloat())
        c.drawBitmap(f, 0f, 0f, bmpPaint)
        c.restore()
        // start the next one before the screen edge reaches the end of this one
        val right = left + f.width * ratio; val bottom = top + f.height * ratio
        val mx = marginX() / 2f; val my = marginY() / 2f
        if (ratio < 0.8 || ratio > 1.25 || left > -mx || top > -my || right < w + mx || bottom < h + my) requestOverlay()
    }

    /** Search results are shown: they glow, the rest of the map is dimmed. */
    val dimmed get() = dots.firstOrNull()?.glow == true || lines.firstOrNull()?.glow == true

    /** Search results: small, and where two would touch only the better one, until zooming in parts them. */
    private fun drawHits(c: Canvas, ds: List<Dot>, world: Double, ox: Double, oy: Double, w: Double, h: Double) {
        val r = hitRadius(log2(world / tilePx))
        for (i in apart(ds, world, 2.0 * (r + 0.7) * density + density)) {
            val d = ds[i]
            val x = (d.x * world - ox).toFloat(); val y = (d.y * world - oy).toFloat()
            if (x < -50 || y < -50 || x > w + 50 || y > h + 50) continue
            oFill.color = d.ring; c.drawCircle(x, y, (r + 0.7f) * density, oFill)
            oFill.color = d.color; c.drawCircle(x, y, r * density, oFill)
        }
    }

    private fun drawDots(c: Canvas, ds: List<Dot>, world: Double, ox: Double, oy: Double, w: Double, h: Double) {
        if (ds.firstOrNull()?.glow == true) { drawHits(c, ds, world, ox, oy, w, h); return }
        for (d in ds) {
            val x = (d.x * world - ox).toFloat(); val y = (d.y * world - oy).toFloat()
            if (x < -50 || y < -50 || x > w + 50 || y > h + 50) continue
            oFill.color = d.ring; c.drawCircle(x, y, (d.rDp + 1.8f) * density, oFill)
            oFill.color = d.color; c.drawCircle(x, y, d.rDp * density, oFill)
        }
        for (d in ds) {
            val lbl = d.label ?: continue
            val x = (d.x * world - ox).toFloat() + (d.rDp + 5) * density
            val y = (d.y * world - oy).toFloat() + 4 * density
            c.drawText(lbl, x, y, oHalo)
            c.drawText(lbl, x, y, oLabel)
        }
    }

    private val glowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND }

    /** Builds the line's Path for this zoom (relative to its own corner, simplified to the pixel). */
    private fun build(l: Line, world: Double) {
        var x0 = Double.MAX_VALUE; var y0 = Double.MAX_VALUE
        for (p in l.parts) { var i = 0; while (i < p.size) { if (p[i] < x0) x0 = p[i]; if (p[i + 1] < y0) y0 = p[i + 1]; i += 2 } }
        val pa = Path()
        for (xy in l.parts) {
            val n = xy.size / 2
            if (n < 2) continue
            var lx = 0f; var ly = 0f
            for (i in 0 until n) {
                val x = ((xy[2 * i] - x0) * world).toFloat()
                val y = ((xy[2 * i + 1] - y0) * world).toFloat()
                if (i == 0) { pa.moveTo(x, y); lx = x; ly = y }
                else if (abs(x - lx) + abs(y - ly) >= 1.2f || i == n - 1) { pa.lineTo(x, y); lx = x; ly = y }
            }
        }
        l.path = pa; l.builtWorld = world; l.x0 = x0; l.y0 = y0
    }

    private fun drawOverlay(c: Canvas, l: Line, world: Double, ox: Double, oy: Double) {
        val ratio = if (l.path == null) 0.0 else world / l.builtWorld
        if (ratio < 0.8 || ratio > 1.25) build(l, world)
        val pa = l.path ?: return
        val s = (world / l.builtWorld).toFloat()
        val wpx = l.widthDp * density * Style.lineWidth / s
        c.save()
        c.translate((l.x0 * world - ox).toFloat(), (l.y0 * world - oy).toFloat())
        c.scale(s, s)
        if (l.glow) {
            glowPaint.color = (l.color and 0xFFFFFF) or 0x40000000
            glowPaint.strokeWidth = wpx * 2.6f
            c.drawPath(pa, glowPaint)
        }
        if (l.casing) { casePaint.strokeWidth = wpx + 2.5f * density / s; c.drawPath(pa, casePaint) }
        linePaint.color = l.color
        linePaint.strokeWidth = wpx
        // dashed: a walk (the canvas is scaled by s, so the dash lengths are divided by it)
        linePaint.pathEffect = if (l.dashed) android.graphics.DashPathEffect(floatArrayOf(2f * density / s, 7f * density / s), 0f) else null
        c.drawPath(pa, linePaint)
        linePaint.pathEffect = null
        c.restore()
    }

    private fun drawMe(c: Canvas, i: Int, world: Double) {
        if (meLat.isNaN()) return
        val mx = Geo.mx(meLon); val my = Geo.my(meLat)
        if (!cards[i].holds(mx, my)) return
        val x = ((mx - cx - dx(i)) * world + width / 2.0).toFloat(); val y = ((my - cy - dy(i)) * world + height / 2.0).toFloat()
        val accPx = (meAcc * world() / Geo.metersPerUnit(meLat)).toFloat()
        if (accPx > density * 8 && System.currentTimeMillis() - meTime <= 60_000) {
            fill.color = 0x3329B6F6
            c.drawCircle(x, y, accPx, fill)
        }
        val stale = System.currentTimeMillis() - meTime > 60_000
        fill.color = if (stale) 0xFFBDBDBD.toInt() else 0xFFFFFFFF.toInt(); c.drawCircle(x, y, density * 9, fill)
        fill.color = if (stale) 0xFF757575.toInt() else 0xFF1E88E5.toInt(); c.drawCircle(x, y, density * 6.5f, fill)
    }

    /** Which blue is how deep. */
    private fun drawLegend(c: Canvas) {
        val s = DepthGrid.STEPS; val w = min(density * 27, (width - density * 32) / s.size)
        val x0 = width - density * 18 - w * s.size; val y0 = height - padBottom - density * (BUTTONS + 12) // above the round buttons
        if (y0 < padTop + density * 60) return
        dst.set(x0 - density * 8, y0 - density * 20, width - density * 4, y0 + density * 4)
        fill.color = 0xC0000000.toInt(); c.drawRoundRect(dst, density * 6, density * 6, fill)
        for (i in s.indices) {
            fill.color = DepthGrid.COLORS[i]; c.drawRect(x0 + i * w, y0 - density * 5, x0 + (i + 1) * w, y0, fill)
            val t = if (i == s.size - 1) "${s[i].toInt()} m" else "${s[i].toInt()}"
            namePaint.typeface = android.graphics.Typeface.DEFAULT; namePaint.textSize = density * 9; namePaint.color = 0xFFB4B9C0.toInt()
            nameHalo.typeface = namePaint.typeface; nameHalo.textSize = namePaint.textSize
            val x = min(x0 + i * w - namePaint.measureText(t) / 2, width - density * 4 - namePaint.measureText(t))
            c.drawText(t, x, y0 - density * 8, nameHalo); c.drawText(t, x, y0 - density * 8, namePaint)
        }
    }

    /** The names are chosen anew: a kind was switched on or off. */
    fun namesChanged() { for (k in cards) k.chosen.clear(); invalidate() }

    private fun drawScale(c: Canvas, world: Double) {
        val mpp = Geo.metersPerUnit(Geo.lat(cy)) / world
        val target = density * 90 * mpp
        if (target <= 0 || target.isNaN()) return
        val p10 = 10.0.pow(floor(log10(target)))
        // (log10 can round a value just under a power of ten up to it: then 1 × p10 is still the fallback)
        val nice = listOf(5.0, 2.0, 1.0).map { it * p10 }.firstOrNull { it <= target } ?: (p10 / 10)
        val len = (nice / mpp).toFloat()
        val x0 = density * 12
        val y0 = height - padBottom - density * 14
        c.drawLine(x0, y0, x0 + len, y0, scalePaint)
        c.drawLine(x0, y0 - density * 5, x0, y0, scalePaint)
        c.drawLine(x0 + len, y0 - density * 5, x0 + len, y0, scalePaint)
        val label = if (nice >= 1000) "${(nice / 1000).let { if (it % 1.0 == 0.0) it.toInt().toString() else it.toString() }} km" else "${nice.toInt()} m"
        c.drawText(label, x0 + density * 4, y0 - density * 6, textPaint)
    }
}
