package app.plain.clock

import android.app.AlarmManager
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import app.plain.lang.PlainLang
import app.plain.lang.tr

/**
 * The alarms (prefs "clock", key "alarms") and their ringing. Nothing runs in the background: the soonest alarm is one
 * Android alarm-clock entry (so the status bar shows it and Doze can't delay it); when it goes off [AlarmService] rings
 * it (its sound looped on the alarm stream, full screen [RingActivity]) until it is turned off with its gesture or snoozed.
 */
object Alarms {
    const val WHICH = "alarm"
    const val MAX = 40

    fun all(c: Context): List<Alarm> = Alarm.decodeAll(Engine.prefs(c).getString("alarms", null)).sortedWith(compareBy({ it.min }, { it.id }))

    fun get(c: Context, id: Long) = all(c).firstOrNull { it.id == id }

    private fun save(c: Context, l: List<Alarm>) {
        Engine.prefs(c).edit().putString("alarms", Alarm.encodeAll(l)).apply()
    }

    /** Adds or replaces [a] (a changed alarm counts from now: nothing earlier rings), then sets the next ring. */
    fun put(c: Context, a: Alarm) {
        val n = a.copy(since = System.currentTimeMillis())
        val l = all(c)
        save(c, if (l.any { it.id == n.id }) l.map { if (it.id == n.id) n else it } else l + n)
        if (ringing(c) == n.id && !n.on) stop(c)
        schedule(c)
        Engine.listener?.invoke()
    }

    fun delete(c: Context, id: Long) {
        save(c, all(c).filter { it.id != id })
        if (ringing(c) == id) stop(c)
        if (snoozeId(c) == id) clearSnooze(c)
        schedule(c)
        Engine.listener?.invoke()
    }

    /** How it rings (sound, turning off): the alarm's times are untouched. */
    fun edit(c: Context, a: Alarm) {
        save(c, all(c).map { if (it.id == a.id) a.copy(since = it.since, on = it.on, min = it.min, days = it.days) else it })
        Engine.listener?.invoke()
    }

    /** Only the label: the alarm's times are untouched. */
    fun rename(c: Context, id: Long, label: String) {
        save(c, all(c).map { if (it.id == id) it.copy(label = label) else it })
        Engine.listener?.invoke()
    }

    fun cancelSnooze(c: Context) {
        clearSnooze(c)
        schedule(c)
        Engine.listener?.invoke()
    }

    fun newId(c: Context): Long {
        val used = all(c).map { it.id }.toSet()
        var id = System.currentTimeMillis()
        while (id in used) id++
        return id
    }

    // ------------------------------------------------------------------ snooze, ringing

    fun snoozeMinutes(c: Context) = Engine.prefs(c).getInt("alarm_snooze_min", 10).coerceIn(1, 60)
    fun snoozeAt(c: Context) = Engine.prefs(c).getLong("alarm_snooze_at", 0)
    private fun snoozeId(c: Context) = Engine.prefs(c).getLong("alarm_snooze_id", 0)
    private fun clearSnooze(c: Context) = Engine.prefs(c).edit().remove("alarm_snooze_at").remove("alarm_snooze_id").apply()

    /** The id of the alarm ringing now, or 0. */
    fun ringing(c: Context): Long {
        val id = Engine.prefs(c).getLong("alarm_ringing", 0)
        if (id == 0L) return 0
        // (its service is gone: the process was ended, or the phone restarted)
        if (!AlarmService.live) { Engine.prefs(c).edit().remove("alarm_ringing").remove("alarm_test").apply(); return 0 }
        return id
    }

    /** The ringing one is only a try ("Try it" in the alarm's menu): snooze just stops it. */
    fun testing(c: Context) = Engine.prefs(c).getBoolean("alarm_test", false)

    /** Turns the ringing alarm off. [timedOut]: it rang for "Ring for" minutes with nobody there (listed as missed). */
    fun stop(c: Context, timedOut: Boolean = false) {
        val p = Engine.prefs(c)
        val was = p.getLong("alarm_ringing", 0)
        AlarmService.stop(c)
        nm(c)?.cancel(Engine.N_ALARM)
        if (was == 0L) return
        p.edit().remove("alarm_ringing").remove("alarm_test").apply()
        if (timedOut) get(c, was)?.let { a ->
            Engine.notifyLate(c, Engine.N_ALARM_MISSED, tr("Alarm rang with nobody to stop it", "Alarm çaldı, kapatan olmadı"),
                AlarmMath.hhmm(a.min) + if (a.label.isBlank()) "" else " " + a.label)
        }
        RingActivity.close()
        Engine.listener?.invoke()
    }

    /** Rings [id] now, to hear its sound and try its gesture. */
    fun test(c: Context, id: Long) {
        if (get(c, id) == null) return
        AlarmService.start(c, id, test = true)
    }

    /** How long an alarm rings with nobody there, in minutes; 0 = until it is turned off. */
    fun ringMinutes(c: Context) = Engine.prefs(c).getInt("alarm_ring_min", 0).coerceIn(0, 120)

    /** The ringing alarm again in [snoozeMinutes]. */
    fun snooze(c: Context) {
        val id = ringing(c)
        if (id == 0L || testing(c)) { stop(c); return }
        Engine.prefs(c).edit().putLong("alarm_snooze_at", System.currentTimeMillis() + snoozeMinutes(c) * 60_000L).putLong("alarm_snooze_id", id).apply()
        stop(c)
        schedule(c)
        Engine.listener?.invoke()
    }

    // ------------------------------------------------------------------ the next ring

    /** When something rings next (an alarm or the snooze); 0 = nothing set. */
    fun nextAt(c: Context, now: Long = System.currentTimeMillis()): Long =
        (all(c).map { AlarmMath.next(it, now) } + snoozeAt(c)).filter { it > now }.minOrNull() ?: 0L

    private fun pi(c: Context) = PendingIntent.getBroadcast(c, 102,
        Intent(c, ClockReceiver::class.java).setAction(ClockReceiver.ALARM).putExtra(ClockReceiver.WHICH, WHICH),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    private fun openPi(c: Context) = PendingIntent.getActivity(c, 1,
        Intent(ClockActivity.ACTION_ALARMS).setClassName(c.packageName, "app.plain.hub.OpenClock").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    fun schedule(c: Context) {
        val am = c.getSystemService(AlarmManager::class.java) ?: return
        val at = nextAt(c)
        if (at <= 0) { am.cancel(pi(c)); return }
        try {
            am.setAlarmClock(AlarmManager.AlarmClockInfo(at, openPi(c)), pi(c))
        } catch (_: SecurityException) {
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi(c))
        }
    }

    /**
     * Looks at what is due: called when the Android alarm goes off, and after a restart, an update or a clock change.
     * Due alarms ring (one sound for all of them); ones found late are listed as missed, silently.
     */
    fun check(c: Context) {
        val p = Engine.prefs(c)
        val now = System.currentTimeMillis()
        val last = p.getLong("alarm_last", now).coerceAtMost(now)
        var ring: Alarm? = null
        val missed = ArrayList<Alarm>()
        var seen = now
        val list = all(c).map { a ->
            val k = AlarmMath.check(a, last, now)
            if (k.ring) ring = ring ?: a
            if (k.missed) missed += a
            if (k.due > seen) seen = k.due
            k.alarm
        }
        val sn = snoozeAt(c)
        if (sn in 1..now + 1500) {
            val a = list.firstOrNull { it.id == snoozeId(c) }
            clearSnooze(c)
            if (a != null) { if (now - sn > AlarmMath.LATE_MS) missed += a else ring = ring ?: a }
            if (sn > seen) seen = sn
        }
        save(c, list)
        p.edit().putLong("alarm_last", seen).apply()
        if (missed.isNotEmpty()) Engine.notifyLate(c, Engine.N_ALARM_MISSED, tr("Missed alarm", "Kaçırılan alarm"),
            missed.joinToString(" · ") { AlarmMath.hhmm(it.min) + if (it.label.isBlank()) "" else " " + it.label })
        ring?.let { ring(c, it) }
        schedule(c)
        Engine.listener?.invoke()
    }

    // ------------------------------------------------------------------ ringing

    private fun nm(c: Context) = c.getSystemService(NotificationManager::class.java)

    private fun ring(c: Context, a: Alarm) {
        PlainLang.init(c)
        Engine.channels(c)
        Engine.prefs(c).edit().putLong("alarm_ringing", a.id).putBoolean("alarm_test", false).apply()
        AlarmService.start(c, a.id)
    }
}
