package app.plain.clock

import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioTrack
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.VibrationEffect
import android.os.Vibrator
import app.plain.lang.PlainLang
import app.plain.lang.tr
import kotlin.math.PI
import kotlin.math.sin

/**
 * A ringing alarm (runs only while one rings). A foreground service so Android can't end it: it plays the alarm's
 * sound on the alarm stream (heard in silent mode and Do not disturb), looped, with a looping vibration, until the
 * alarm is turned off on [RingActivity] with its gesture, or snoozed. Its notification opens the ring screen full
 * screen (over the lock screen, waking the screen).
 *
 * Sound fallbacks, so it never rings silently: the chosen song → the phone's alarm sound → its ringtone → any
 * alarm/ringtone on the phone → a beep made here.
 */
class AlarmService : Service() {
    private val main = Handler(Looper.getMainLooper())
    private var player: MediaPlayer? = null
    private var beep: AudioTrack? = null
    private var wake: PowerManager.WakeLock? = null
    private var focus: AudioFocusRequest? = null
    private var vib: Vibrator? = null
    private var id = 0L

    override fun onBind(i: Intent?): IBinder? = null

    override fun onStartCommand(i: Intent?, flags: Int, startId: Int): Int {
        PlainLang.init(this)
        val newId = i?.getLongExtra(EXTRA_ID, 0L) ?: 0L
        val test = i?.getBooleanExtra(EXTRA_TEST, false) ?: false
        // (restarted by Android with no intent: ring what the prefs say rings)
        val ringId = if (newId != 0L) newId else Engine.prefs(this).getLong("alarm_ringing", 0L)
        val a = Alarms.get(this, ringId) ?: if (test) null else Alarm(ringId, 0)
        if (ringId == 0L || a == null) { stopSelf(); return START_NOT_STICKY }
        val n = notification(a)
        try {
            if (Build.VERSION.SDK_INT >= 29) startForeground(Engine.N_ALARM, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
            else startForeground(Engine.N_ALARM, n)
        } catch (_: Exception) {
            // (Android refused a foreground service: still ring, as a notification)
            try { getSystemService(android.app.NotificationManager::class.java)?.notify(Engine.N_ALARM, n) } catch (_: Exception) {}
        }
        live = true
        if (ringId != id) {
            id = ringId
            Engine.prefs(this).edit().putLong("alarm_ringing", id).putBoolean("alarm_test", test).apply()
            start(a)
        }
        Engine.listener?.invoke()
        return START_STICKY
    }

    private fun start(a: Alarm) {
        stopSound()
        wake = wake ?: (getSystemService(Context.POWER_SERVICE) as PowerManager)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "PlainUtility:alarm").apply { setReferenceCounted(false); acquire(MAX_MS + 60_000L) }
        val am = getSystemService(AudioManager::class.java)
        focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT).setAudioAttributes(ATTR).build().also { am?.requestAudioFocus(it) }
        playFrom(candidates(a), 0)
        vibrate()
        // never for ever unless asked: "Ring for" (0 = until turned off)
        val max = Alarms.ringMinutes(this)
        main.removeCallbacks(timeout)
        if (max > 0) main.postDelayed(timeout, max * 60_000L)
    }

    private val timeout = Runnable { Alarms.stop(this, timedOut = true) }

    private fun candidates(a: Alarm): List<Uri> {
        val l = ArrayList<Uri>()
        if (a.sound.isNotBlank()) try { l += Uri.parse(a.sound) } catch (_: Exception) {}
        listOf(RingtoneManager.TYPE_ALARM, RingtoneManager.TYPE_RINGTONE, RingtoneManager.TYPE_NOTIFICATION).forEach { t ->
            try { RingtoneManager.getActualDefaultRingtoneUri(this, t)?.let { l += it } } catch (_: Exception) {}
        }
        for (t in listOf(RingtoneManager.TYPE_ALARM, RingtoneManager.TYPE_RINGTONE)) try {
            val rm = RingtoneManager(this).apply { setType(t) }
            val c = rm.cursor
            if (c.moveToFirst()) l += rm.getRingtoneUri(c.position)
        } catch (_: Exception) {}
        return l.distinct()
    }

    /** Plays [l][k], looped; when it can't be played, the next one; when none can, the beep. */
    private fun playFrom(l: List<Uri>, k: Int) {
        if (k >= l.size) { playBeep(); return }
        try {
            val mp = MediaPlayer()
            mp.setAudioAttributes(ATTR)
            mp.setWakeMode(this, PowerManager.PARTIAL_WAKE_LOCK)
            mp.setDataSource(this, l[k])
            mp.isLooping = true
            mp.setOnErrorListener { p, _, _ -> try { p.release() } catch (_: Exception) {}; if (player === p) { player = null; playFrom(l, k + 1) }; true }
            mp.prepare()
            mp.start()
            player = mp
        } catch (_: Exception) {
            playFrom(l, k + 1)
        }
    }

    /** A plain 880 Hz on/off beep, looped (the phone has no sound we can play). */
    private fun playBeep() {
        try {
            val rate = 22050
            val pcm = ShortArray(rate)   // 1 s: 4 × (0.125 s tone, 0.125 s quiet)
            for (s in pcm.indices) {
                val on = (s * 8 / rate) % 2 == 0
                pcm[s] = if (on) (sin(2 * PI * 880 * s / rate) * 26000).toInt().toShort() else 0
            }
            val t = AudioTrack.Builder().setAudioAttributes(ATTR)
                .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(rate).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                .setTransferMode(AudioTrack.MODE_STATIC).setBufferSizeInBytes(pcm.size * 2).build()
            t.write(pcm, 0, pcm.size)
            t.setLoopPoints(0, pcm.size, -1)
            t.play()
            beep = t
        } catch (_: Exception) {}
    }

    private fun vibrate() {
        vib = getSystemService(Vibrator::class.java)
        try {
            vib?.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 800, 600), 1), ATTR)
        } catch (_: Exception) {}
    }

    private fun stopSound() {
        try { player?.stop() } catch (_: Exception) {}
        try { player?.release() } catch (_: Exception) {}
        player = null
        try { beep?.stop(); beep?.release() } catch (_: Exception) {}
        beep = null
        try { vib?.cancel() } catch (_: Exception) {}
    }

    override fun onDestroy() {
        live = false
        main.removeCallbacks(timeout)
        stopSound()
        focus?.let { getSystemService(AudioManager::class.java)?.abandonAudioFocusRequest(it) }
        try { if (wake?.isHeld == true) wake?.release() } catch (_: Exception) {}
        super.onDestroy()
    }

    private fun notification(a: Alarm): Notification {
        Engine.channels(this)
        val ring = PendingIntent.getActivity(this, 30, RingActivity.intent(this),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val snooze = PendingIntent.getBroadcast(this, 22,
            Intent(this, ClockReceiver::class.java).setAction(ClockReceiver.A_SNOOZE).putExtra(ClockReceiver.WHICH, Alarms.WHICH),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        return Notification.Builder(this, Engine.CH_RING)
            .setSmallIcon(R.drawable.clk_ic_timer)
            .setColor(C.ACCENT)
            .setContentTitle(tr("Alarm · ", "Alarm · ") + AlarmMath.hhmm(a.min))
            .setContentText(a.label.ifBlank { tr("Open to turn it off", "Kapatmak için açın") })
            .setCategory(Notification.CATEGORY_ALARM)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setContentIntent(ring)
            .setFullScreenIntent(ring, true)
            .setOngoing(true)
            .setAutoCancel(false)
            .setShowWhen(false)
            // (no Stop here: turning it off takes the gesture, on the ring screen)
            .addAction(Notification.Action.Builder(null, tr("Snooze ${Alarms.snoozeMinutes(this)} min", "${Alarms.snoozeMinutes(this)} dk ertele"), snooze).build())
            .build()
    }

    companion object {
        /** This process has a ringing alarm (false after Android ended the process). */
        @Volatile var live = false
        const val EXTRA_ID = "id"
        const val EXTRA_TEST = "test"
        /** The longest "Ring for" (the wake lock's own limit). */
        const val MAX_MS = 120 * 60_000L
        val ATTR: AudioAttributes = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build()

        fun start(c: Context, id: Long, test: Boolean = false) {
            val i = Intent(c, AlarmService::class.java).putExtra(EXTRA_ID, id).putExtra(EXTRA_TEST, test)
            try { c.startForegroundService(i) } catch (_: Exception) { try { c.startService(i) } catch (_: Exception) {} }
        }

        fun stop(c: Context) { try { c.stopService(Intent(c, AlarmService::class.java)) } catch (_: Exception) {} }
    }
}
