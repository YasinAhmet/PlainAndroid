package app.plain.notes

import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import app.plain.lang.PlainLang
import app.plain.lang.tr
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date

/**
 * A day of the year to be reminded of (a birthday, an anniversary, a deadline): [month] 1–12 and [day]. [yearly]: it
 * comes round every year; else only in [year].
 */
data class Day(
    val id: Long,
    val text: String,
    val month: Int,
    val day: Int,
    val year: Int,
    val yearly: Boolean = true,
    val created: Long = id,
) {
    val title: String get() = text.trim().lineSequence().firstOrNull { it.isNotBlank() }?.trim() ?: tr("Day", "Gün")

    fun json(): JSONObject = JSONObject().put("id", id).put("text", text).put("month", month).put("day", day)
        .put("year", year).put("yearly", yearly).put("created", created)

    companion object {
        fun of(o: JSONObject) = Day(
            id = o.getLong("id"),
            text = o.optString("text"),
            month = o.optInt("month", 1).coerceIn(1, 12),
            day = o.optInt("day", 1).coerceIn(1, 31),
            year = o.optInt("year"),
            yearly = o.optBoolean("yearly", true),
            created = o.optLong("created", o.getLong("id")),
        )
    }
}

/** The calendar maths, pure (DaysTest). Times are the phone's local time; a day is a calendar day. */
object CalMath {
    /** Which reminders a day gets (bits of the mask). */
    const val MONTH = 1
    const val WEEK = 2
    const val DAY = 4
    const val TODAY = 8
    const val ASKED = MONTH or WEEK or DAY
    const val ALL = MONTH or WEEK or DAY or TODAY
    val KINDS = listOf(MONTH, WEEK, DAY, TODAY)

    /** Midnight of [d]'s date in [year] (29 February is the 28th in a year without one). */
    fun date(d: Day, year: Int): Calendar = Calendar.getInstance().apply {
        clear()
        set(year, d.month - 1, 1)
        set(Calendar.DAY_OF_MONTH, d.day.coerceAtMost(getActualMaximum(Calendar.DAY_OF_MONTH)))
    }

    private fun midnight(t: Long) = Calendar.getInstance().apply {
        timeInMillis = t
        set(Calendar.HOUR_OF_DAY, 0); set(Calendar.MINUTE, 0); set(Calendar.SECOND, 0); set(Calendar.MILLISECOND, 0)
    }

    /** [d]'s dates that could matter around [t]: this year's and the next two (or its one year). */
    private fun dates(d: Day, t: Long): List<Calendar> {
        if (!d.yearly) return listOf(date(d, d.year))
        val y = Calendar.getInstance().apply { timeInMillis = t }.get(Calendar.YEAR)
        return (y..y + 2).map { date(d, it) }
    }

    /** The next time [d] comes (today counts): midnight of that date, or null when it won't again. */
    fun next(d: Day, now: Long): Long? {
        val today = midnight(now).timeInMillis
        return dates(d, now).map { it.timeInMillis }.firstOrNull { it >= today }
    }

    /** Whole calendar days from [now]'s day to the day starting at [date] (DST-safe). */
    fun daysLeft(date: Long, now: Long): Int = Math.round((date - midnight(now).timeInMillis) / 86_400_000.0).toInt()

    /** When the [kind] reminder for the date [date] (its midnight) is shown: at minute [atMin] of that earlier day. */
    fun remindAt(date: Calendar, kind: Int, atMin: Int): Long = (date.clone() as Calendar).apply {
        when (kind) {
            MONTH -> add(Calendar.MONTH, -1)
            WEEK -> add(Calendar.DAY_OF_YEAR, -7)
            DAY -> add(Calendar.DAY_OF_YEAR, -1)
        }
        set(Calendar.HOUR_OF_DAY, atMin / 60); set(Calendar.MINUTE, atMin % 60)
    }.timeInMillis

    /** A reminder: when, which kind, and the date (midnight) it is about. */
    data class Hit(val at: Long, val kind: Int, val date: Long)

    /** All of [d]'s reminders around [t], soonest first. */
    fun reminders(d: Day, t: Long, mask: Int, atMin: Int): List<Hit> =
        dates(d, t).flatMap { c -> KINDS.filter { (mask and it) != 0 }.map { Hit(remindAt(c, it, atMin), it, c.timeInMillis) } }.sortedBy { it.at }

    /** The first reminder strictly after [after]: when the alarm should go off. */
    fun nextReminder(d: Day, after: Long, mask: Int, atMin: Int): Hit? = reminders(d, after, mask, atMin).firstOrNull { it.at > after }

    /**
     * The reminder to show at [now], the last look having been at [after]: the latest one whose time came in between
     * (so a phone that was off shows it late, once), unless its date has already gone by.
     */
    fun due(d: Day, after: Long, now: Long, mask: Int, atMin: Int): Hit? =
        reminders(d, after, mask, atMin).lastOrNull { it.at > after && it.at <= now && daysLeft(it.date, now) >= 0 }

    /** "Today", "Tomorrow", "In a week", "In a month", "In 12 days". */
    fun leftLabel(date: Long, now: Long, kind: Int = 0): String {
        val n = daysLeft(date, now)
        return when {
            n < 0 -> tr("Passed", "Geçti")
            n == 0 -> tr("Today", "Bugün")
            n == 1 -> tr("Tomorrow", "Yarın")
            n == 7 -> tr("In a week", "Bir hafta sonra")
            kind == MONTH && n in 28..31 -> tr("In a month", "Bir ay sonra")
            else -> tr("In $n days", "$n gün sonra")
        }
    }

    fun kindLabel(kind: Int): String = when (kind) {
        MONTH -> tr("A month before", "Bir ay önce")
        WEEK -> tr("A week before", "Bir hafta önce")
        DAY -> tr("A day before", "Bir gün önce")
        else -> tr("On the day", "O gün")
    }
}

/**
 * The Calendar section of the Routines tab on disk (files/calendar.json: {"version":1,"days":[…]}, written whole and
 * atomically) and its reminders: a month, a week and a day before each day (and on it), at one time of day. One exact
 * alarm for the soonest reminder of them all, set again each time it goes off; nothing else runs in the background.
 */
object Days {
    const val VERSION = 1
    const val CHANNEL = "calendar_days"
    private val lock = Any()

    /** The open Routines screen (main thread). */
    var listener: (() -> Unit)? = null

    private fun file(c: Context) = File(c.filesDir, "calendar.json")
    private fun prefs(c: Context) = c.getSharedPreferences("notes", Context.MODE_PRIVATE)

    /** The time of day the reminders come (minutes), and which ones. */
    fun atMin(c: Context) = prefs(c).getInt("cal_at", 9 * 60).coerceIn(0, 1439)
    fun mask(c: Context) = prefs(c).getInt("cal_mask", CalMath.ALL) and CalMath.ALL
    fun setAtMin(c: Context, m: Int) { prefs(c).edit().putInt("cal_at", m).apply(); schedule(c) }
    fun setMask(c: Context, m: Int) { prefs(c).edit().putInt("cal_mask", m and CalMath.ALL).apply(); schedule(c) }

    fun parse(text: String): List<Day>? = try {
        val a = JSONObject(text.trim()).getJSONArray("days")
        (0 until a.length()).mapNotNull { i -> try { a.optJSONObject(i)?.let { Day.of(it) } } catch (_: Exception) { null } }
    } catch (_: Exception) { null }

    fun encode(list: List<Day>): String =
        JSONObject().put("version", VERSION).put("days", JSONArray().apply { list.forEach { put(it.json()) } }).toString()

    private fun load(c: Context): List<Day>? {
        val f = file(c)
        if (!f.exists()) return emptyList()
        return try { parse(f.readText()) } catch (_: Exception) { null }
    }

    fun all(c: Context): List<Day> = synchronized(lock) { load(c) ?: emptyList() }

    fun get(c: Context, id: Long) = all(c).firstOrNull { it.id == id }

    /** Read, change, write; an unreadable file is moved aside (calendar.json.bad-<time>), never overwritten. */
    private fun change(c: Context, fn: (List<Day>) -> List<Day>): Boolean = synchronized(lock) {
        val cur = load(c) ?: run {
            file(c).renameTo(File(c.filesDir, "calendar.json.bad-${System.currentTimeMillis()}"))
            emptyList()
        }
        try {
            val text = encode(fn(cur))
            val tmp = File(c.filesDir, "calendar.json.tmp")
            tmp.writeText(text)
            if (tmp.length() == 0L) throw java.io.IOException("nothing written")
            if (!tmp.renameTo(file(c))) { file(c).writeText(text); tmp.delete() }
            true
        } catch (_: Exception) { false }
    }

    fun newId(c: Context): Long {
        val used = all(c).map { it.id }.toSet()
        var id = System.currentTimeMillis()
        while (id in used) id++
        return id
    }

    /** Adds or replaces [d] and sets the next alarm. False when it couldn't be saved. */
    fun put(c: Context, d: Day): Boolean {
        if (!change(c) { l -> if (l.any { it.id == d.id }) l.map { if (it.id == d.id) d else it } else l + d }) return false
        schedule(c)
        listener?.invoke()
        return true
    }

    fun delete(c: Context, d: Day): Boolean {
        if (!change(c) { l -> l.filter { it.id != d.id } }) return false
        nm(c)?.cancel(nid(d))
        schedule(c)
        listener?.invoke()
        return true
    }

    // ------------------------------------------------------------------ alarm

    private fun alarmPi(c: Context) = PendingIntent.getBroadcast(c, 0,
        Intent(c, NotesReceiver::class.java).setAction(NotesReceiver.C_REMIND).setData(Uri.parse("plaincalendar://0")),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    /** The one alarm: at the soonest reminder of any day (none: no alarm). */
    fun schedule(c: Context, after: Long = System.currentTimeMillis()) {
        val am = c.getSystemService(AlarmManager::class.java) ?: return
        val pi = alarmPi(c)
        val mask = mask(c)
        val min = atMin(c)
        val at = all(c).mapNotNull { CalMath.nextReminder(it, after, mask, min)?.at }.minOrNull()
        if (at == null) { am.cancel(pi); return }
        try {
            if (Build.VERSION.SDK_INT >= 31 && !am.canScheduleExactAlarms()) am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
            else am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
        } catch (_: SecurityException) {
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
        }
    }

    /**
     * Shows what came due since the last look, then sets the next alarm. Called when the alarm goes off, and after a
     * restart, an update or a clock change (so a reminder whose time passed with the phone off still shows, once).
     */
    fun check(c: Context) {
        val p = prefs(c)
        val now = System.currentTimeMillis()
        val last = p.getLong("cal_last", now).coerceAtMost(now)
        val mask = mask(c)
        val min = atMin(c)
        val soon = now + 1500
        for (d in all(c)) CalMath.due(d, maxOf(last, d.created), soon, mask, min)?.let { notify(c, d, it, now) }
        p.edit().putLong("cal_last", soon).apply()
        schedule(c, soon)
        listener?.invoke()
    }

    // ------------------------------------------------------------------ notifications

    private fun nm(c: Context) = c.getSystemService(NotificationManager::class.java)
    private fun nid(d: Day) = (d.id xor (d.id ushr 32)).toInt() xor 0x4341_0000

    fun canNotify(c: Context) = nm(c)?.let { it.areNotificationsEnabled() && it.getNotificationChannel(CHANNEL)?.importance != NotificationManager.IMPORTANCE_NONE } != false

    fun channel(c: Context) {
        nm(c)?.createNotificationChannel(NotificationChannel(CHANNEL, tr("Calendar days", "Takvim günleri"), NotificationManager.IMPORTANCE_HIGH).apply {
            enableVibration(true)
            vibrationPattern = longArrayOf(0, 300, 200, 300)
        })
    }

    /** "Saturday 6 March" (with the year when it isn't this one). */
    fun dateLabel(date: Long, now: Long): String {
        val same = Calendar.getInstance().apply { timeInMillis = date }.get(Calendar.YEAR) == Calendar.getInstance().apply { timeInMillis = now }.get(Calendar.YEAR)
        return SimpleDateFormat(if (same) "EEEE d MMMM" else "EEEE d MMMM yyyy", PlainLang.locale).format(Date(date))
    }

    private fun notify(c: Context, d: Day, h: CalMath.Hit, now: Long) {
        PlainLang.init(c)
        channel(c)
        val rest = d.text.trim().lines().drop(1).joinToString("\n").trim()
        val body = CalMath.leftLabel(h.date, now, h.kind) + " · " + dateLabel(h.date, now) + if (rest.isNotEmpty()) "\n$rest" else ""
        val open = PendingIntent.getActivity(c, nid(d),
            Intent(RoutinesActivity.ACTION_CAL).setClassName(c.packageName, "app.plain.hub.OpenRoutines")
                .setData(Uri.parse("plaincalendar://${d.id}")).putExtra(RoutinesActivity.EXTRA_ID, d.id)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val b = Notification.Builder(c, CHANNEL)
            .setSmallIcon(R.drawable.nts_ic_event)
            .setColor(C.ACCENT)
            .setContentTitle(d.title)
            .setContentText(body)
            .setStyle(Notification.BigTextStyle().bigText(body))
            .setShowWhen(true)
            .setCategory(Notification.CATEGORY_EVENT)
            .setAutoCancel(true)
            .setContentIntent(open)
        try { nm(c)?.notify(nid(d), b.build()) } catch (_: Exception) {}
    }
}
