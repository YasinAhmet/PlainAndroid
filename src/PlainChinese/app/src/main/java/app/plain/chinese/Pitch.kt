package app.plain.chinese

import kotlin.math.exp
import kotlin.math.ln
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/**
 * The voice's pitch, measured straight from the sound: this is what tells a tone, and unlike a speech recogniser it
 * cannot "correct" what was said. Same maths as tools/eval/pitch.py (which trained [ToneNet]); keep them in step.
 */
object Pitch {
    const val SR = 16000
    private const val HOP = 160          // 10 ms
    private const val WIN = 640          // 40 ms
    private const val FMIN = 70f
    private const val FMAX = 480f
    const val POINTS = 5

    /** Pitch in Hz for every 10 ms of [x] (16 kHz); 0 where there is no voice. */
    fun track(x: FloatArray): FloatArray {
        val n = max(0, (x.size - WIN) / HOP + 1)
        val lo = (SR / FMAX).toInt(); val hi = (SR / FMIN).toInt()
        val f0 = FloatArray(n)
        var sq = 0.0
        for (v in x) sq += v * v
        val rms = if (x.isNotEmpty()) sqrt(sq / x.size).toFloat() else 0f
        val w = FloatArray(WIN)
        val r = FloatArray(hi + 2)
        // running sums of squares let each lag's two energies be read off instead of summed again
        val cum = DoubleArray(WIN + 1)
        for (i in 0 until n) {
            var mean = 0f
            for (k in 0 until WIN) mean += x[i * HOP + k]
            mean /= WIN
            var e = 0.0
            for (k in 0 until WIN) { w[k] = x[i * HOP + k] - mean; e += w[k] * w[k]; cum[k + 1] = e }
            if (e / WIN < (0.1f * rms) * (0.1f * rms) || e <= 1e-9) continue
            for (lag in lo - 1..hi + 1) {
                var dot = 0.0
                for (k in 0 until WIN - lag) dot += w[k] * w[k + lag]
                val d = cum[WIN - lag] * (cum[WIN] - cum[lag])
                r[lag] = if (d > 0) (dot / sqrt(d)).toFloat() else 0f
            }
            var best = 0f; var bl = 0
            for (lag in lo..hi) {
                if (r[lag] > r[lag - 1] && r[lag] >= r[lag + 1] && r[lag] > best + 0.03f) {      // prefer the shortest strong lag
                    best = r[lag]; bl = lag
                    if (best > 0.9f) break
                }
            }
            if (best < 0.5f || bl == 0) continue
            val a = r[bl - 1]; val b = r[bl]; val c = r[bl + 1]
            val den = a - 2 * b + c
            val off = if (kotlin.math.abs(den) > 1e-9f) 0.5f * (a - c) / den else 0f
            f0[i] = SR / (bl + off)
        }
        return smooth(f0)
    }

    private fun smooth(f0: FloatArray): FloatArray {
        val f = f0.copyOf()
        val v = f.filter { it > 0 }.sorted()
        if (v.size < 3) return f
        val med = median(v)
        for (i in f.indices) {
            if (f[i] <= 0) continue
            while (f[i] > med * 1.9f) f[i] /= 2
            while (f[i] < med / 1.9f) f[i] *= 2
        }
        for (i in f.indices)
            if (f[i] > 0 && (i == 0 || f[i - 1] == 0f) && (i == f.size - 1 || f[i + 1] == 0f)) f[i] = 0f
        val g = f.copyOf()
        for (i in 1 until f.size - 1)
            if (f[i - 1] > 0 && f[i] > 0 && f[i + 1] > 0) g[i] = median(listOf(f[i - 1], f[i], f[i + 1]).sorted())
        return g
    }

    /** numpy-style median of a sorted list. */
    private fun median(s: List<Float>): Float = if (s.size % 2 == 1) s[s.size / 2] else (s[s.size / 2 - 1] + s[s.size / 2]) / 2

    /** Hz -> semitones above 100 Hz: equal steps sound like equal rises to the ear. */
    fun semis(f: Float): Float = (12.0 * ln(f / 100.0) / ln(2.0)).toFloat()

    class Contour(val pts: FloatArray, val frames: Int)

    /** The pitch line of one syllable: [POINTS] semitone values across the voiced part of [t0, t1) seconds; null = too little voice. */
    fun contour(f0: FloatArray, t0: Float, t1: Float): Contour? {
        val a = max(0, (t0 * 100).toInt()); val b = min(f0.size, (t1 * 100).toInt())
        if (b - a < 4) return null
        val idx = (a until b).filter { f0[it] > 0 }
        if (idx.size < 4) return null
        var bestS = idx[0]; var bestE = idx[0]
        var s = idx[0]; var p = idx[0]
        for (k in idx.drop(1)) {
            if (k - p > 3) { if (p - s > bestE - bestS) { bestS = s; bestE = p }; s = k }
            p = k
        }
        if (p - s > bestE - bestS) { bestS = s; bestE = p }
        var vals = (bestS..bestE).filter { f0[it] > 0 }.map { semis(f0[it]) }
        if (vals.size < 4) return null
        vals = vals.drop((vals.size * 0.15f).toInt())       // the first 15 % still belongs to the consonant / the tone before
        val out = FloatArray(POINTS)
        for (i in 0 until POINTS) {
            val pos = i * (vals.size - 1) / (POINTS - 1f)
            val k = pos.toInt().coerceAtMost(vals.size - 1); val k2 = min(k + 1, vals.size - 1)
            out[i] = vals[k] + (vals[k2] - vals[k]) * (pos - k)
        }
        return Contour(out, vals.size)
    }

    /** A speaker's pitch range in semitones: middle, low (5 %) and high (95 %). */
    class Range(val med: Float, val lo: Float, val hi: Float)

    fun range(f0: FloatArray): Range? {
        val v = f0.filter { it > 0 }.map { semis(it) }.sorted()
        if (v.size < 8) return null
        fun pct(q: Float): Float { val pos = q * (v.size - 1); val k = pos.toInt(); val k2 = min(k + 1, v.size - 1); return v[k] + (v[k2] - v[k]) * (pos - k) }
        return Range(median(v), pct(0.05f), pct(0.95f))
    }

    /**
     * The inputs of the tone network for one syllable: its pitch line relative to the speaker's range, its length, and
     * where the neighbours' pitch ends / starts (tones lean on each other).
     */
    fun features(c: Contour, r: Range, prevEnd: Float?, nextStart: Float?, last: Boolean): FloatArray {
        val span = max(r.hi - r.lo, 5f)
        val f = FloatArray(ToneNet.IN)
        for (i in 0 until POINTS) f[i] = (c.pts[i] - r.med) / span
        f[5] = (c.pts[POINTS - 1] - c.pts[0]) / span
        f[6] = min(c.frames, 60) / 30f
        f[7] = if (prevEnd != null) 1f else 0f
        f[8] = if (prevEnd != null) (prevEnd - r.med) / span else 0f
        f[9] = if (nextStart != null) 1f else 0f
        f[10] = if (nextStart != null) (nextStart - r.med) / span else 0f
        f[11] = if (last) 1f else 0f
        return f
    }

    /** Chances of tones 1-4 (index 0-3) for [features]. */
    fun tones(features: FloatArray): FloatArray {
        val h = FloatArray(ToneNet.HID)
        for (j in 0 until ToneNet.HID) {
            var s = ToneNet.B1[j]
            for (i in 0 until ToneNet.IN) s += features[i] * ToneNet.W1[i * ToneNet.HID + j]
            h[j] = if (s > 0) s else 0f
        }
        val o = FloatArray(4)
        var mx = -1e9f
        for (k in 0 until 4) {
            var s = ToneNet.B2[k]
            for (j in 0 until ToneNet.HID) s += h[j] * ToneNet.W2[j * 4 + k]
            o[k] = s; if (s > mx) mx = s
        }
        var sum = 0f
        for (k in 0 until 4) { o[k] = exp(o[k] - mx); sum += o[k] }
        for (k in 0 until 4) o[k] /= sum
        return o
    }
}
