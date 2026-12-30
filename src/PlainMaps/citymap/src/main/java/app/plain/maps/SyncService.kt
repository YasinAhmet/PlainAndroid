package app.plain.maps

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.wifi.WifiManager
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import app.plain.lang.PlainLang
import app.plain.lang.tr
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

/** What this process' sync is doing. It is written to a small file, which the map (another process) reads with [read]. */
object SyncState {
    @Volatile var running = false
    @Volatile var progress = 0f
    @Volatile var text = ""
    @Volatile var error: String? = null
    /** The running (or last) sync was the situational one. */
    @Volatile var situational = false

    /** A city's sync as seen from the map. */
    data class Of(val running: Boolean = false, val progress: Float = 0f, val text: String = "", val error: String? = null, val situational: Boolean = false)

    private fun file(ctx: Context, id: String) = java.io.File(ctx.filesDir, "syncstate-$id")
    private var written = 0L

    /** [soon]: a progress line, written a few times a second at most. */
    @Synchronized
    fun changed(ctx: Context, soon: Boolean = false) {
        val now = android.os.SystemClock.elapsedRealtime()
        if (soon && now - written < 400) return
        written = now
        try {
            val f = file(ctx, City.id); val t = java.io.File(f.path + ".tmp")
            t.writeText(org.json.JSONObject().put("pid", android.os.Process.myPid()).put("running", running).put("progress", progress.toDouble()).put("text", text)
                .put("error", error ?: "").put("situational", situational).toString())
            t.renameTo(f)
        } catch (_: Exception) {}
    }

    private val seen = HashMap<String, Triple<Long, Int, Of>>()

    /** City [id]'s state (main thread). A process that died mid-sync (killed, crashed) isn't running any more. */
    fun read(ctx: Context, id: String): Of {
        val f = file(ctx, id)
        val at = f.lastModified()
        if (at == 0L) return Of()
        val s = seen[id]?.takeIf { it.first == at } ?: try {
            val o = org.json.JSONObject(f.readText())
            Triple(at, o.getInt("pid"), Of(o.getBoolean("running"), o.getDouble("progress").toFloat(), o.getString("text"), o.getString("error").ifEmpty { null }, o.getBoolean("situational")))
                .also { seen[id] = it }
        } catch (_: Exception) { return Of() }
        if (!s.third.running || alive(s.second, id)) return s.third
        return s.third.copy(running = false, text = tr("The last sync was interrupted. The next one continues where it left off.", "Son eşitleme yarıda kesildi. Bir sonraki kaldığı yerden devam eder."))
    }

    private fun alive(pid: Int, id: String) = try { java.io.File("/proc/$pid/cmdline").readText().trimEnd('\u0000').endsWith(":$id") } catch (_: Exception) { false }
}

/**
 * Runs a sync as a foreground service, so it survives the screen turning off.
 * It holds a wake lock and a Wi-Fi lock only while the sync runs, then stops itself.
 * One subclass per city, each in its own process (CityServices.kt).
 */
open class SyncService : Service() {
    companion object {
        private const val CH = "sync"
        private const val ACTION_CANCEL = "cancel"
        private val cancel = AtomicBoolean(false)

        /** [situational] = only İETT announcements and today's planned times, not the whole map. */
        fun start(ctx: Context, situational: Boolean = false) {
            if (SyncState.read(ctx, City.id).running) return
            ctx.startForegroundService(Intent(ctx, City.syncService).putExtra("situational", situational))
        }

        fun stop(ctx: Context) {
            if (SyncState.read(ctx, City.id).running) try { ctx.startService(Intent(ctx, City.syncService).setAction(ACTION_CANCEL)) } catch (_: Exception) {}
        }
    }

    private var lastNote = 0L
    private var lastLogged = ""

    /** A plain-text log of every sync (Android/data/app.plain.maps/files/sync.log or sync-ankara.log), readable over adb. */
    private fun log(s: String) {
        try {
            val f = java.io.File(getExternalFilesDir(null), City.logName)
            if (f.length() > 512 * 1024) f.delete()
            f.appendText(java.text.SimpleDateFormat("yyyy-MM-dd HH:mm:ss", java.util.Locale.US).format(java.util.Date()) + "  " + s + "\n")
        } catch (_: Exception) {
        }
    }

    override fun onCreate() {
        PlainLang.init(this)
        super.onCreate()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_CANCEL) {
            cancel.set(true)
            // "Stop" on a notification left from a sync that already ended: don't leave a bare service running
            if (!SyncState.running) stopSelf(startId)
            return START_NOT_STICKY
        }
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH, tr("Sync", "Eşitleme"), NotificationManager.IMPORTANCE_LOW))
        val n = note(tr("Starting…", "Başlıyor…"), 0f)
        if (Build.VERSION.SDK_INT >= 29) startForeground(City.notifId, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        else startForeground(City.notifId, n)
        if (SyncState.running) return START_NOT_STICKY
        SyncState.running = true
        SyncState.error = null
        SyncState.progress = 0f
        SyncState.text = tr("Starting…", "Başlıyor…")
        SyncState.situational = intent?.getBooleanExtra("situational", false) == true
        SyncState.changed(this)
        log(if (intent?.getBooleanExtra("situational", false) == true) "situational sync started" else "sync started")
        cancel.set(false)

        val pm = getSystemService(PowerManager::class.java)
        val wake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "PlainMaps:sync").apply { acquire(3 * 3600_000L) }
        @Suppress("DEPRECATION")
        val wifiLock = (applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager)
            .createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "PlainMaps:sync").apply { acquire() }

        val situational = intent?.getBooleanExtra("situational", false) == true
        thread(name = "sync") {
            try {
                val report: (Float, String) -> Unit = { f, s ->
                    SyncState.progress = f
                    SyncState.text = s
                    SyncState.changed(this, soon = true)
                    val key = s.replace(Regex("\\(\\d+ MB\\)"), "")
                    if (key != lastLogged) { lastLogged = key; log("${(f * 100).toInt()}%  $s") }
                    val now = System.currentTimeMillis()
                    // not once stopping: a late progress line must not post a fresh ongoing notification after the end
                    if (now - lastNote > 1500 && !cancel.get()) { lastNote = now; nm.notify(City.notifId, note(s, f)) }
                }
                if (situational) Situational(applicationContext, cancel, report).run()
                else Sync(applicationContext, cancel, report).run()
                SyncState.progress = 1f
                log("done")
            } catch (_: InterruptedException) {
                SyncState.text = tr("Stopped. Progress is kept for the next sync.", "Durduruldu. İlerleme bir sonraki eşitleme için saklanır.")
                log("stopped")
            } catch (t: Throwable) {
                SyncState.error = t.message ?: t.javaClass.simpleName
                SyncState.text = tr("Sync failed", "Eşitleme başarısız")
                log("FAILED: " + android.util.Log.getStackTraceString(t))
                try {
                    java.io.File(City.files(this), "sync/last-error.txt").writeText(android.util.Log.getStackTraceString(t))
                } catch (_: Exception) {
                }
            } finally {
                SyncState.running = false
                SyncState.changed(this)
                try { if (wake.isHeld) wake.release() } catch (_: Exception) {}
                try { if (wifiLock.isHeld) wifiLock.release() } catch (_: Exception) {}
                stopForeground(STOP_FOREGROUND_REMOVE)
                // after onTimeout the service is no longer in the foreground, so stopForeground alone wouldn't clear it
                try { nm.cancel(City.notifId) } catch (_: Exception) {}
                stopSelf()
            }
        }
        return START_NOT_STICKY
    }

    /**
     * Android 15+ gives a data-sync service about 6 hours a day, then calls this and expects it to stop within seconds
     * (else the app is killed). The sync stops as with "Stop"; finished steps are kept for the next sync.
     */
    override fun onTimeout(startId: Int, fgsType: Int) {
        cancel.set(true)
        SyncState.error = tr("Android's daily time limit for syncs was reached. Progress is kept; sync again later to continue.",
            "Android'in eşitlemeler için günlük süre sınırı doldu. İlerleme saklandı; devam etmek için daha sonra yeniden eşitleyin.")
        SyncState.changed(this)
        log("stopped: Android's foreground-service time limit")
        try { stopForeground(STOP_FOREGROUND_REMOVE) } catch (_: Exception) {}
        stopSelf()
    }

    private fun note(text: String, f: Float): Notification {
        val open = PendingIntent.getActivity(this, City.notifId, Intent(this, MainActivity::class.java).putExtra("city", City.id).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val stop = PendingIntent.getService(this, 1, Intent(this, javaClass).setAction(ACTION_CANCEL), PendingIntent.FLAG_IMMUTABLE)
        return Notification.Builder(this, CH)
            .setSmallIcon(R.drawable.map_ic_notif)
            .setContentTitle(tr("Plain Maps: ${City.localName} sync", "Plain Maps: ${City.localName} eşitlemesi"))
            .setContentText(text)
            .setProgress(1000, (f * 1000).toInt(), false)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, tr("Stop", "Durdur"), stop).build())
            .build()
    }
}
