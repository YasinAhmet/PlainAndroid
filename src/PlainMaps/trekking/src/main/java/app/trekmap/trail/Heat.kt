package app.trekmap.trail

import android.content.Context
import java.io.File
import java.io.FileOutputStream
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset
import java.util.Locale

/**
 * The heatmap's history: where the phone has been, kept forever, one plain CSV per day (files/heat/days/2026-12-24.csv).
 *
 * Two processes write here: the slow tracker ([HeatService], ":heat") and a running trail recording ([HeatRoute],
 * ":trail"). Files are only ever appended to, each batch in a single write, so the two never overwrite each other and a
 * crash costs at most the last row. Rows may be out of order; [read] sorts them.
 *
 * Row: time (s), UTC offset (min), lat, lon, accuracy (m), altitude (m), speed (m/s), source. Unknown values are empty.
 */
object Heat {
    /** Source of a fix: the slow tracker's own check, another app's fix picked up for free, a recorded trail. */
    const val SLOW = 's'
    const val PASSIVE = 'p'
    const val ROUTE = 'r'

    const val HEADER = "time_s,utc_offset_min,lat,lon,accuracy_m,altitude_m,speed_mps,source"

    class Fix(
        val t: Long, val lat: Double, val lon: Double, val acc: Float, val src: Char,
        val alt: Double = Double.NaN, val speed: Float = Float.NaN,
        val offsetMin: Int = ZoneId.systemDefault().rules.getOffset(Instant.ofEpochMilli(t)).totalSeconds / 60,
    ) {
        /** The day it belongs to: the local date where and when it was taken. */
        val day: LocalDate get() = Instant.ofEpochMilli(t).atOffset(ZoneOffset.ofTotalSeconds(offsetMin * 60)).toLocalDate()

        fun row(): String = String.format(Locale.US, "%d,%d,%.6f,%.6f,%s,%s,%s,%c", t / 1000, offsetMin, lat, lon,
            if (acc.isFinite()) acc.toInt().toString() else "",
            if (alt.isFinite()) alt.toInt().toString() else "",
            if (speed.isFinite()) String.format(Locale.US, "%.1f", speed) else "", src)
    }

    fun root(ctx: Context) = File(ctx.filesDir, "heat")
    private fun days(root: File) = File(root, "days")
    private fun file(root: File, d: LocalDate) = File(days(root), "$d.csv")

    // ------------------------------------------------------------------ switch (a file: both processes read it)
    fun isOn(root: File) = File(root, "on").exists()

    fun setOn(root: File, on: Boolean) {
        root.mkdirs()
        val f = File(root, "on")
        if (on) f.writeText("1") else f.delete()
    }

    // ------------------------------------------------------------------ route in progress
    /** Longer than the longest batch a recording uses (Long hike: 2 min), so a live one never looks stale. */
    private const val ROUTE_FRESH_MS = 6 * 60_000L

    /** A recording is getting good fixes now: the slow tracker leaves the location hardware alone. */
    fun markRoute(root: File, now: Long) { try { File(root, "route").writeText(now.toString()) } catch (_: Exception) {} }
    fun clearRoute(root: File) { File(root, "route").delete() }
    fun routeRunning(root: File, now: Long): Boolean {
        val t = try { File(root, "route").readText().trim().toLong() } catch (_: Exception) { return false }
        return now - t in -60_000L..ROUTE_FRESH_MS
    }

    // ------------------------------------------------------------------ rows
    fun parse(line: String): Fix? {
        val p = line.split(',')
        if (p.size != 8 || p[7].length != 1) return null
        val t = p[0].toLongOrNull() ?: return null
        val off = p[1].toIntOrNull()?.takeIf { it in -1080..1080 } ?: return null
        val lat = p[2].toDoubleOrNull() ?: return null
        val lon = p[3].toDoubleOrNull() ?: return null
        if (t !in 1..99_999_999_999L || lat !in -90.0..90.0 || lon !in -180.0..180.0) return null
        return Fix(t * 1000, lat, lon, p[4].toFloatOrNull() ?: Float.NaN, p[7][0],
            p[5].toDoubleOrNull() ?: Double.NaN, p[6].toFloatOrNull() ?: Float.NaN, off)
    }

    /** Adds fixes to their days' files. Throws when storage refuses. */
    fun append(root: File, fixes: List<Fix>) {
        for ((d, list) in fixes.groupBy { it.day }) {
            val f = file(root, d)
            f.parentFile?.mkdirs()
            val torn = f.exists() && Rec.endsTorn(f)
            val s = list.joinToString("", prefix = if (torn) "\n" else "") { it.row() + "\n" }
            FileOutputStream(f, true).use { it.write(s.toByteArray()) } // one write: safe next to the other process
        }
    }

    fun allDays(root: File): List<LocalDate> =
        (days(root).list() ?: emptyArray()).mapNotNull { n ->
            try { if (n.endsWith(".csv")) LocalDate.parse(n.removeSuffix(".csv")) else null } catch (_: Exception) { null }
        }.sorted()

    /** Every fix from [from] to [to] (both included), oldest first. */
    fun read(root: File, from: LocalDate, to: LocalDate): List<Fix> {
        val out = ArrayList<Fix>()
        for (d in allDays(root)) if (d in from..to) {
            try { file(root, d).forEachLine { l -> parse(l)?.let { out += it } } } catch (_: Exception) {}
        }
        out.sortBy { it.t }
        return out
    }

    // ------------------------------------------------------------------ backup
    fun export(root: File, out: java.io.OutputStream) {
        val w = out.bufferedWriter()
        w.write(HEADER + "\n")
        for (d in allDays(root)) file(root, d).forEachLine { l -> if (parse(l) != null) w.write(l + "\n") }
        w.flush()
    }

    /** Adds the rows of an exported file that aren't here yet; returns how many were new, or -1 if it's not such a file. */
    fun import(root: File, input: java.io.InputStream): Int {
        val rows = input.bufferedReader().useLines { ls -> ls.mapNotNull { parse(it.trim()) }.toList() }
        if (rows.isEmpty()) return -1
        var added = 0
        for ((d, list) in rows.groupBy { it.day }) {
            val have = HashSet<String>()
            val f = file(root, d)
            if (f.exists()) f.forEachLine { have += it }
            val new = list.filter { have.add(it.row()) }
            append(root, new)
            added += new.size
        }
        return added
    }
}

/** The view's time span: a day, a Monday–Sunday week, a month, or everything. */
enum class Span {
    DAY, WEEK, MONTH, ALL;

    fun start(d: LocalDate): LocalDate = when (this) {
        DAY -> d
        WEEK -> d.minusDays((d.dayOfWeek.value - 1).toLong())
        MONTH -> d.withDayOfMonth(1)
        ALL -> LocalDate.of(1970, 1, 1)
    }

    fun end(d: LocalDate): LocalDate = when (this) {
        DAY -> d
        WEEK -> start(d).plusDays(6)
        MONTH -> start(d).plusMonths(1).minusDays(1)
        ALL -> LocalDate.of(9999, 12, 31)
    }

    fun step(d: LocalDate, n: Long): LocalDate = when (this) {
        DAY -> d.plusDays(n)
        WEEK -> d.plusWeeks(n)
        MONTH -> start(d).plusMonths(n)
        ALL -> d
    }
}

/**
 * Decides when the slow tracker may stop looking: after a few checks at the same spot (or with no position at all, e.g.
 * deep indoors) it rests until the phone's motion sensor reports real movement. After such a wake-up one check at the
 * same spot is enough to rest again, so walking around the house costs next to nothing.
 */
class HeatPace {
    var lat = Double.NaN
        private set
    var lon = Double.NaN
        private set
    private var still = 0
    private var need = NEED
    private var misses = 0

    val hasAnchor get() = !lat.isNaN()

    fun wake() { need = 1; still = 0; misses = NEED - 1 }

    /** True when this fix is a new place (to be saved); false when it's still the same spot. */
    fun moved(la: Double, lo: Double, acc: Float): Boolean {
        misses = 0
        val slack = SPOT_M + (if (acc.isFinite()) acc.coerceIn(0f, 200f) else 200f)
        if (hasAnchor && Geo.dist(lat, lon, la, lo) <= slack) { still++; return false }
        lat = la; lon = lo; still = 0; need = NEED
        return true
    }

    fun missed() { misses++ }

    val shouldRest get() = still >= need || misses >= NEED

    companion object {
        const val NEED = 3
        const val SPOT_M = 80.0
    }
}

/** Thins a recording's track points for the heatmap: one about every 25 m, or every 5 min on the same spot. */
class RouteThinner {
    private var lat = Double.NaN
    private var lon = Double.NaN
    private var t = 0L

    fun keep(la: Double, lo: Double, time: Long): Boolean {
        if (!lat.isNaN() && time - t < 5 * 60_000L && Geo.dist(lat, lon, la, lo) < 25.0) return false
        lat = la; lon = lo; t = time
        return true
    }
}

/**
 * The recording side: [Trail] passes its stored points here, so the heatmap gets the route in detail without a single
 * extra position check. Writes happen when a GPS batch arrives anyway: no wake-ups of its own. Never throws: the
 * heatmap must not be able to disturb a recording.
 */
object HeatRoute {
    private var thin = RouteThinner()
    private val buf = ArrayList<Heat.Fix>()
    private var marked = 0L

    fun point(t: Long, lat: Double, lon: Double, acc: Float, alt: Double, speed: Float) {
        if (thin.keep(lat, lon, t)) buf += Heat.Fix(t, lat, lon, acc, Heat.ROUTE, alt, speed)
    }

    /** After each batch; [good]: the GPS has a proper position right now. */
    fun flush(ctx: Context, good: Boolean) {
        val now = System.currentTimeMillis()
        val due = good && now - marked !in 0..60_000L
        if (buf.isEmpty() && !due) return
        try {
            val root = Heat.root(ctx)
            if (!Heat.isOn(root)) { buf.clear(); marked = now; return }
            if (due) { Heat.markRoute(root, now); marked = now }
            if (buf.isNotEmpty()) Heat.append(root, buf)
            buf.clear()
        } catch (_: Exception) {
            if (buf.size > 5000) buf.clear() // storage full: retried with the next batch, within reason
        }
    }

    /** Paused or stopped: the slow tracker takes over again. */
    fun end(ctx: Context) {
        flush(ctx, false)
        thin = RouteThinner()
        marked = 0L
        try { Heat.clearRoute(Heat.root(ctx)) } catch (_: Exception) {}
    }
}
