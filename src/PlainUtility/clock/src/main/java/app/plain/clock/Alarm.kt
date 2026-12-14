package app.plain.clock

import app.plain.lang.PlainLang
import app.plain.lang.tr
import java.text.DateFormatSymbols
import java.util.Calendar

/**
 * An alarm: rings at [min] (minute of the day) on the weekdays in [days] (bit Calendar.DAY_OF_WEEK - 1, so 1 = Sunday,
 * 2 = Monday… 127 = every day). [days] 0 = once: the first time [min] comes round after [since], then it turns itself
 * off. [since]: when it was last switched on or changed; nothing before that moment rings.
 */
data class Alarm(
    val id: Long,
    val min: Int,
    val days: Int = 0,
    val on: Boolean = true,
    val since: Long = id,
    val label: String = "",
) {
    val once: Boolean get() = (days and AlarmMath.ALL) == 0

    /** One line: "id,min,days,on,since,label" (the label last: it may hold commas). */
    fun encode() = "$id,$min,$days,${if (on) 1 else 0},$since," + label.replace('\n', ' ')

    companion object {
        fun decode(s: String): Alarm? {
            val p = s.split(",", limit = 6)
            if (p.size < 5) return null
            return try {
                Alarm(p[0].toLong(), Math.floorMod(p[1].toInt(), 1440), p[2].toInt() and AlarmMath.ALL, p[3] == "1", p[4].toLong(), p.getOrElse(5) { "" })
            } catch (_: Exception) { null }
        }

        fun decodeAll(s: String?): List<Alarm> = s.orEmpty().lines().mapNotNull { if (it.isBlank()) null else decode(it) }
        fun encodeAll(l: List<Alarm>) = l.joinToString("\n") { it.encode() }
    }
}

/** The alarm maths, pure (AlarmTest). Times are the phone's local time. */
object AlarmMath {
    const val ALL = 127
    const val WEEKDAYS = 0b0111110
    const val WEEKENDS = 0b1000001

    /** An alarm found this long after its time (the phone was off) no longer rings: it is shown as missed. */
    const val LATE_MS = 3 * 60_000L

    /** The first moment strictly after [after] that is minute [min] of a day in [days] (0 = any day). */
    fun nextTime(min: Int, days: Int, after: Long): Long {
        for (d in 0..8) {
            val c = Calendar.getInstance().apply {
                timeInMillis = after
                add(Calendar.DAY_OF_YEAR, d)
                set(Calendar.HOUR_OF_DAY, min / 60); set(Calendar.MINUTE, min % 60); set(Calendar.SECOND, 0); set(Calendar.MILLISECOND, 0)
            }
            if ((days and ALL) != 0 && (days and (1 shl (c.get(Calendar.DAY_OF_WEEK) - 1))) == 0) continue
            if (c.timeInMillis > after) return c.timeInMillis
        }
        return 0
    }

    /** When [a] rings next, strictly after [after]; 0 = never (off, or a once alarm whose time has gone). */
    fun next(a: Alarm, after: Long): Long {
        if (!a.on) return 0
        if (a.once) return nextTime(a.min, 0, a.since).takeIf { it > after } ?: 0
        return nextTime(a.min, a.days, maxOf(after, a.since))
    }

    /** What a look at [now] finds for [a], the look before having been at [last]. */
    class Check(val alarm: Alarm, val due: Long, val ring: Boolean, val missed: Boolean)

    /**
     * Is [a] due? Its first time after the last look ([last], or its own [Alarm.since]) that has come by [now] (give
     * or take a second): it rings, or counts as missed when found more than [LATE_MS] late. A once alarm that came due
     * is returned switched off.
     */
    fun check(a: Alarm, last: Long, now: Long): Check {
        val due = next(a, maxOf(last, a.since))
        if (due <= 0 || due > now + 1500) return Check(a, 0, false, false)
        val late = now - due > LATE_MS
        return Check(if (a.once) a.copy(on = false) else a, due, !late, late)
    }

    /** "Once", "Every day", "Weekdays", "Weekends", "Mon Wed Fri". */
    fun daysLabel(days: Int): String {
        val d = days and ALL
        return when (d) {
            0 -> tr("Once", "Bir kez")
            ALL -> tr("Every day", "Her gün")
            WEEKDAYS -> tr("Weekdays", "Hafta içi")
            WEEKENDS -> tr("Weekends", "Hafta sonu")
            else -> ORDER.filter { (d and (1 shl (it - 1))) != 0 }.joinToString(" ") { dayName(it, short = true) }
        }
    }

    /** Monday first. */
    val ORDER = listOf(Calendar.MONDAY, Calendar.TUESDAY, Calendar.WEDNESDAY, Calendar.THURSDAY, Calendar.FRIDAY, Calendar.SATURDAY, Calendar.SUNDAY)

    fun dayName(dow: Int, short: Boolean): String = DateFormatSymbols(PlainLang.locale).let { if (short) it.shortWeekdays[dow] else it.weekdays[dow] }

    fun hhmm(min: Int): String { val m = Math.floorMod(min, 1440); return "%02d:%02d".format(java.util.Locale.ROOT, m / 60, m % 60) }

    /** "in 7 h 12 min", "in 2 d 3 h", "in 1 min" (rounded up, so it never says 0). */
    fun left(at: Long, now: Long): String {
        val m = ((at - now).coerceAtLeast(0) + 59_999) / 60_000
        val d = m / 1440
        val h = m % 1440 / 60
        val mm = m % 60
        val parts = ArrayList<String>()
        if (d > 0) parts += tr("$d d", "$d g")
        if (h > 0) parts += tr("$h h", "$h sa")
        if ((mm > 0 && d == 0L) || parts.isEmpty()) parts += tr("$mm min", "$mm dk")
        return tr("in ", "") + parts.joinToString(" ") + tr("", " sonra")
    }
}
