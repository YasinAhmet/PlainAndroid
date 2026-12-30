package app.plain.maps

import android.content.Context
import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.Inflater
import kotlin.math.floor

/** Sea depth from the bundled depth.bin (EMODnet; the format is described in shared/maps/tools/build_depth.py). */
class DepthGrid(input: InputStream) {
    private class Tile(val res: Int, val off: Int, val len: Int)

    private val file = input.use { it.readBytes() }
    private val tiles = HashMap<Int, Tile>()
    /** Unpacked degrees; about 0.9 MB each near the cities, 60 KB elsewhere. */
    private val open = LinkedHashMap<Int, ByteArray>(16, 0.75f, true)

    init {
        val b = ByteBuffer.wrap(file).order(ByteOrder.LITTLE_ENDIAN)
        require(file.size > 6 && String(file, 0, 4, Charsets.US_ASCII) == "PMD1")
        b.position(4)
        repeat(b.short.toInt()) { val x = b.short.toInt(); val y = b.short.toInt(); val r = b.short.toInt(); tiles[key(x, y)] = Tile(r, b.int, b.int) }
    }

    private fun key(x: Int, y: Int) = x * 1000 + y

    private fun cells(k: Int, t: Tile): ByteArray {
        synchronized(open) { open[k] }?.let { return it }
        val out = ByteArray(t.res * t.res)
        val inf = Inflater(true)
        // (raw deflate wants one spare byte after the data)
        inf.setInput(file.copyOfRange(t.off, t.off + t.len) + 0)
        var n = 0
        while (n < out.size) { val c = inf.inflate(out, n, out.size - n); if (c <= 0) break; n += c }
        inf.end()
        for (y in 0 until t.res) for (x in 1 until t.res) { val i = y * t.res + x; out[i] = (out[i] + out[i - 1]).toByte() }
        synchronized(open) {
            open[k] = out
            val old = open.entries.iterator()
            var sum = open.values.sumOf { it.size }
            while (sum > 12 shl 20 && old.hasNext()) { sum -= old.next().value.size; old.remove() }
        }
        return out
    }

    /** Metres of water at a place; 0 on land and where nothing is known. */
    fun at(lat: Double, lon: Double): Float {
        val x = floor(lon).toInt(); val y = floor(lat).toInt()
        val t = tiles[key(x, y)] ?: return 0f
        val c = cells(key(x, y), t)
        // between the four cells around the point; land cells don't count
        val fx = (lon - x) * t.res - 0.5; val fy = (y + 1 - lat) * t.res - 0.5
        val ix = floor(fx).toInt(); val iy = floor(fy).toInt()
        val wx = (fx - ix).toFloat(); val wy = (fy - iy).toFloat()
        var sum = 0f; var w = 0f
        for (k in 0..3) {
            val cx = (ix + (k and 1)).coerceIn(0, t.res - 1); val cy = (iy + (k shr 1)).coerceIn(0, t.res - 1)
            val v = c[cy * t.res + cx].toInt() and 255
            if (v == 0) continue
            val q = (if (k and 1 == 0) 1 - wx else wx) * (if (k shr 1 == 0) 1 - wy else wy)
            sum += q * v; w += q
        }
        if (w < 0.3f) return 0f
        val v = sum / w
        return v * v / 20f
    }

    companion object {
        @Volatile private var it: DepthGrid? = null

        /** The bundled grid, read once; null when the file is missing. */
        fun get(ctx: Context): DepthGrid? = it ?: synchronized(this) {
            it ?: try { DepthGrid(ctx.applicationContext.assets.open("depth.bin")).also { g -> it = g } } catch (_: Exception) { null }
        }

        /** The depth lines (metres) and the colour from each to the next: shallow is light, deep nearly black. */
        val STEPS = floatArrayOf(0f, 5f, 10f, 20f, 50f, 100f, 200f, 500f, 1000f)
        val COLORS = intArrayOf(0xFF2F9DB0.toInt(), 0xFF22849F.toInt(), 0xFF1B6C8C.toInt(), 0xFF165778.toInt(), 0xFF124563.toInt(),
            0xFF0E3450.toInt(), 0xFF0A263D.toInt(), 0xFF071A2C.toInt(), 0xFF04101D.toInt())

        fun band(m: Float): Int { var i = STEPS.size - 1; while (i > 0 && m < STEPS[i]) i--; return i }

        fun text(m: Float) = if (m < 10) String.format(java.util.Locale.US, "%.0f m", m.coerceAtLeast(1f)) else if (m < 100) "${m.toInt()} m" else "${(m / 10).toInt() * 10} m"
    }
}
