package app.trekmap.trail

import android.Manifest
import android.annotation.SuppressLint
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.hardware.Sensor
import android.hardware.SensorManager
import android.hardware.TriggerEvent
import android.hardware.TriggerEventListener
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.location.LocationRequest
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import app.plain.lang.PlainLang
import app.plain.lang.tr
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId

/**
 * The heatmap's slow tracker, running only while the Heatmap switch is on.
 *
 * Power strategy:
 *  - one position check every 5 min while you move; nothing in between (no timer, no wake lock).
 *  - a check takes the cheapest answer: a position another app got in the last 2 min, else Wi-Fi/cell, else the GPS
 *    chip for at most 40 s.
 *  - still for 3 checks: no checks at all until the hardware motion sensor reports real movement.
 *  - while a trail is recording, the recording hands over its own fixes ([HeatRoute]) and this one checks nothing.
 *  - positions other apps ask for meanwhile (a navigation app) are noted for free.
 */
class HeatService : Service() {
    companion object {
        private const val CHANNEL = "heat"
        private const val NOTIF = 20
        const val STEP_MS = 5 * 60_000L
        private const val WAKE_DELAY_MS = 2 * 60_000L
        private const val NO_SENSOR_REST_MS = 20 * 60_000L

        fun hasPermission(ctx: Context) =
            ctx.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED

        fun hasBackground(ctx: Context) = Build.VERSION.SDK_INT < 29 ||
            ctx.checkSelfPermission(Manifest.permission.ACCESS_BACKGROUND_LOCATION) == PackageManager.PERMISSION_GRANTED

        /** Starts the tracker if the switch is on (again is harmless). [visible]: one of the app's screens is showing. */
        fun ensure(ctx: Context, visible: Boolean) {
            if (!Heat.isOn(Heat.root(ctx)) || !hasPermission(ctx)) return
            if (!visible && !hasBackground(ctx)) return // Android would refuse, and crash the service for it
            try { ctx.startForegroundService(Intent(ctx, HeatService::class.java)) } catch (_: Exception) {}
        }

        fun stop(ctx: Context) { ctx.stopService(Intent(ctx, HeatService::class.java)) }
    }

    private val main = Handler(Looper.getMainLooper())
    private lateinit var root: java.io.File
    private lateinit var lm: LocationManager
    private lateinit var am: AlarmManager
    private var sm: SensorManager? = null
    private var motion: Sensor? = null
    private var lock: PowerManager.WakeLock? = null
    private val pace = HeatPace()
    private var running = false
    private var resting = false
    private var passiveOn = false
    private var lastTick = 0L
    private var saved: Heat.Fix? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        PlainLang.init(this)
        root = Heat.root(this)
        try {
            startFg()
        } catch (e: Exception) { // restarted by Android without "Allow all the time": the app starts it again when opened
            stopSelf()
            return START_NOT_STICKY
        }
        if (!Heat.isOn(root) || !hasPermission(this)) { stopSelf(); return START_NOT_STICKY }
        if (!running) {
            running = true
            lm = getSystemService(LocationManager::class.java)
            am = getSystemService(AlarmManager::class.java)
            sm = getSystemService(SensorManager::class.java)
            motion = sm?.getDefaultSensor(Sensor.TYPE_SIGNIFICANT_MOTION)
            lock = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "PlainMaps:heat")
                .apply { setReferenceCounted(false) }
            tick()
        }
        return START_STICKY
    }

    private fun startFg() {
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, tr("Heatmap", "Isı haritası"), NotificationManager.IMPORTANCE_MIN).apply { setShowBadge(false) })
        val open = PendingIntent.getActivity(this, 1, Intent(this, HeatActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = Notification.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.trail_ic_notif)
            .setContentTitle(tr("Heatmap is on", "Isı haritası açık"))
            .setContentText(tr("Notes where you are every few minutes while you move", "Hareket ederken birkaç dakikada bir yerinizi not eder"))
            .setOngoing(true).setShowWhen(false).setContentIntent(open).build()
        if (Build.VERSION.SDK_INT >= 29) startForeground(NOTIF, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION) else startForeground(NOTIF, n)
    }

    override fun onDestroy() {
        if (running) {
            running = false
            endCheck()
            am.cancel(alarm)
            am.cancel(midnight)
            setPassive(false)
            motion?.let { sm?.cancelTriggerSensor(trigger, it) }
            if (resting && pace.hasAnchor) stayRow(System.currentTimeMillis())
        }
        super.onDestroy()
    }

    // ------------------------------------------------------------------ pace
    private val alarm = AlarmManager.OnAlarmListener { tick() }

    /** (Listener alarms need no exact-alarm permission; an inexact one could slip by 10 min on Android 12+.) */
    private fun next(delay: Long) {
        am.cancel(alarm)
        am.setExact(AlarmManager.ELAPSED_REALTIME_WAKEUP, SystemClock.elapsedRealtime() + delay, "heat", alarm, main)
    }

    private fun tick() {
        if (!running) return
        if (!Heat.isOn(root)) { stopSelf(); return }
        lastTick = SystemClock.elapsedRealtime()
        if (Heat.routeRunning(root, System.currentTimeMillis())) { // the recording does the work
            if (resting) endRest()
            setPassive(false)
            next(STEP_MS)
            return
        }
        setPassive(true)
        check()
    }

    private fun afterCheck(l: Location?) {
        if (!running) return
        if (l == null) pace.missed() else accept(l, Heat.SLOW)
        if (!pace.shouldRest) { if (resting) endRest(); next(STEP_MS); return }
        if (!resting) {
            resting = true
            if (pace.hasAnchor) stayRow(System.currentTimeMillis())
        }
        val s = motion
        if (s != null && sm?.requestTriggerSensor(trigger, s) == true) am.cancel(alarm) else next(NO_SENSOR_REST_MS)
        armMidnight()
    }

    private val trigger = object : TriggerEventListener() {
        override fun onTrigger(event: TriggerEvent?) {
            if (!running || !resting) return
            pace.wake()
            // look once you had time to get somewhere, and never more often than the usual pace
            next(maxOf(WAKE_DELAY_MS, lastTick + STEP_MS - SystemClock.elapsedRealtime()))
        }
    }

    private fun endRest() {
        resting = false
        am.cancel(midnight)
        motion?.let { sm?.cancelTriggerSensor(trigger, it) }
    }

    // ------------------------------------------------------------------ rows
    private fun accept(l: Location, src: Char) {
        val acc = if (l.hasAccuracy()) l.accuracy else Float.NaN
        val wasResting = resting
        val hadAnchor = pace.hasAnchor
        val la = pace.lat; val lo = pace.lon
        if (!pace.moved(l.latitude, l.longitude, acc)) return
        // leaving a place: its last row says until when you were there
        if (wasResting && hadAnchor) save(Heat.Fix(System.currentTimeMillis() - 1000, la, lo, Float.NaN, Heat.SLOW))
        save(Heat.Fix(System.currentTimeMillis(), l.latitude, l.longitude, acc, src,
            if (l.hasAltitude()) l.altitude else Double.NaN, if (l.hasSpeed()) l.speed else Float.NaN))
    }

    /** "Still here": the resting spot again, with a new time. */
    private fun stayRow(t: Long) = save(Heat.Fix(t, pace.lat, pace.lon, Float.NaN, Heat.SLOW))

    private fun save(f: Heat.Fix) {
        try { Heat.append(root, listOf(f)); saved = f } catch (_: Exception) {}
    }

    /**
     * A whole day at home leaves no movement, but the day should still show home. A non-waking alarm: it runs when the
     * phone is next awake anyway, and fills every day passed meanwhile.
     */
    private val midnight = AlarmManager.OnAlarmListener {
        val last = saved
        if (running && resting && last != null) {
            val zone = ZoneId.systemDefault()
            var d = last.day.plusDays(1)
            while (d <= LocalDate.now()) { stayRow(d.atTime(LocalTime.of(0, 1)).atZone(zone).toInstant().toEpochMilli()); d = d.plusDays(1) }
            armMidnight()
        }
    }

    private fun armMidnight() {
        am.cancel(midnight)
        val at = LocalDate.now().plusDays(1).atTime(0, 2).atZone(ZoneId.systemDefault()).toInstant().toEpochMilli()
        am.setWindow(AlarmManager.RTC, at, 15 * 60_000L, "heat-day", midnight, main)
    }

    // ------------------------------------------------------------------ one check
    private var best: Location? = null
    private var checking = false
    private var goodAcc = 0f
    private var onStage: (() -> Unit)? = null

    private fun ageMs(l: Location) = (SystemClock.elapsedRealtimeNanos() - l.elapsedRealtimeNanos) / 1_000_000

    @SuppressLint("MissingPermission")
    private fun check() {
        if (checking) return
        val known = try {
            lm.getProviders(true).mapNotNull { try { lm.getLastKnownLocation(it) } catch (_: Exception) { null } }
                .filter { ageMs(it) in 0..120_000 && it.hasAccuracy() && it.accuracy <= 100f }.minByOrNull { ageMs(it) }
        } catch (_: Exception) { null }
        if (known != null) { afterCheck(known); return }
        checking = true
        best = null
        try { lock?.acquire(75_000L) } catch (_: Exception) {}
        stage(cheapProvider(), 10_000L, 150f, balanced = true) {
            // a coarse cell position is worth less than a short GPS look, but better than nothing
            stage(LocationManager.GPS_PROVIDER, 40_000L, 50f, balanced = false) { finishCheck() }
        }
    }

    private fun cheapProvider(): String? {
        val on = try { lm.getProviders(true) } catch (_: Exception) { emptyList() }
        return when {
            LocationManager.NETWORK_PROVIDER in on -> LocationManager.NETWORK_PROVIDER
            Build.VERSION.SDK_INT >= 31 && LocationManager.FUSED_PROVIDER in on -> LocationManager.FUSED_PROVIDER
            else -> null
        }
    }

    /** Listens to one provider until a fix of [good] accuracy (ends the check) or [ms] have passed ([then]). */
    @SuppressLint("MissingPermission")
    private fun stage(provider: String?, ms: Long, good: Float, balanced: Boolean, then: () -> Unit) {
        try { lm.removeUpdates(once) } catch (_: Exception) {}
        val on = provider != null && try { lm.isProviderEnabled(provider) } catch (_: Exception) { false }
        if (!on) { then(); return }
        goodAcc = good
        onStage = then
        try {
            if (Build.VERSION.SDK_INT >= 31) lm.requestLocationUpdates(provider!!, LocationRequest.Builder(1000L)
                .setQuality(if (balanced) LocationRequest.QUALITY_BALANCED_POWER_ACCURACY else LocationRequest.QUALITY_HIGH_ACCURACY)
                .setDurationMillis(ms).build(), mainExecutor, once)
            else lm.requestLocationUpdates(provider!!, 1000L, 0f, once, Looper.getMainLooper())
            main.postDelayed(timeout, ms)
        } catch (_: Exception) { onStage = null; then() }
    }

    private val timeout = Runnable { val f = onStage; onStage = null; if (checking) f?.invoke() }

    private val once = object : LocationListener {
        override fun onLocationChanged(l: Location) {
            if (!checking || !l.hasAccuracy() || ageMs(l) > 120_000) return
            val b = best
            if (b == null || l.accuracy <= b.accuracy) best = l
            if (l.accuracy <= goodAcc) finishCheck()
        }
        override fun onProviderDisabled(provider: String) {}
        override fun onProviderEnabled(provider: String) {}
        @Deprecated("Deprecated in Java")
        override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) {}
    }

    private fun endCheck() {
        checking = false
        onStage = null
        main.removeCallbacks(timeout)
        try { lm.removeUpdates(once) } catch (_: Exception) {}
        try { if (lock?.isHeld == true) lock?.release() } catch (_: Exception) {}
    }

    private fun finishCheck() {
        if (!checking) return
        val l = best?.takeIf { it.accuracy <= 300f } // a cell a kilometre wide would uncover places you never were
        // the next alarm is set before the wake lock goes
        checking = false
        afterCheck(l)
        endCheck()
    }

    // ------------------------------------------------------------------ other apps' fixes
    private val passive = object : LocationListener {
        override fun onLocationChanged(l: Location) {
            if (!running || checking || !l.hasAccuracy() || l.accuracy > 100f || ageMs(l) > 120_000) return
            if (Heat.routeRunning(root, System.currentTimeMillis())) return
            val was = pace.lat to pace.lon
            accept(l, Heat.PASSIVE)
            if (was != pace.lat to pace.lon && resting) { endRest(); next(STEP_MS) }
        }
        override fun onProviderDisabled(provider: String) {}
        override fun onProviderEnabled(provider: String) {}
        @Deprecated("Deprecated in Java")
        override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) {}
    }

    @SuppressLint("MissingPermission")
    private fun setPassive(on: Boolean) {
        if (on == passiveOn) return
        passiveOn = on
        try {
            if (on) lm.requestLocationUpdates(LocationManager.PASSIVE_PROVIDER, 60_000L, 50f, passive, Looper.getMainLooper())
            else lm.removeUpdates(passive)
        } catch (_: Exception) { passiveOn = false }
    }
}

/** After a restart of the phone or an app update: the tracker goes on, if the switch is on and Android allows it. */
class HeatBoot : BroadcastReceiver() {
    override fun onReceive(ctx: Context, i: Intent) {
        if (i.action == Intent.ACTION_BOOT_COMPLETED || i.action == Intent.ACTION_MY_PACKAGE_REPLACED) HeatService.ensure(ctx, visible = false)
    }
}
