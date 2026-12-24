package app.localmusic

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Bitmap
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaMetadata
import android.media.MediaPlayer
import android.media.PlaybackParams
import android.media.session.MediaSession
import android.media.session.PlaybackState
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.view.KeyEvent
import android.view.SurfaceHolder
import app.plain.lang.tr
import app.plain.media.KeyFrames

/**
 * The playback engine (one per process). It owns the MediaPlayer(s), the queue and the MediaSession.
 *
 * Power rules: nothing here polls. The session's PlaybackState carries position + timestamp, so the lock
 * screen, notification and Bluetooth headset extrapolate progress themselves. MediaPlayer holds its partial
 * wake lock only while audio is playing. The next song is pre-prepared for gapless playback.
 *
 * Videos (Plain Youtube) play through the same MediaPlayer/queue/session. A MediaPlayer gets a surface only while the
 * now-playing screen shows the picture of the current video ([showVideo]); without one the framework never starts a
 * video decoder, so a video plays as audio. Audio items never touch any of this.
 *
 * When playback is paused (not a transient focus loss) the service leaves the foreground and stops; when additionally no
 * screen of ours is visible, the MediaPlayers are released too. Nothing stays alive for a paused player.
 */
object Player {
    private lateinit var app: Context
    val queue = PlayQueue()
    private var mp: MediaPlayer? = null
    private var nextMp: MediaPlayer? = null
    private var nextPos = -1
    var playing = false
        private set
    private var restorePosition = 0L
    lateinit var session: MediaSession
        private set
    private val listeners = ArrayList<() -> Unit>()
    private val main = Handler(Looper.getMainLooper())
    private var resumeOnFocusGain = false
    /** A screen of ours is visible (MainActivity started). */
    var uiVisible = false
        private set
    private var hasFocus = false
    private var noisyRegistered = false
    private var metaFor = Long.MIN_VALUE
    var art: Bitmap? = null
        private set

    /** Sleep timer: elapsedRealtime when playback pauses (0 = off), or pause at the end of the current song. */
    var sleepAt = 0L
        private set
    var sleepEndOfSong = false
        private set

    /** Playback speed (0.5–2×, pitch kept), remembered. Not 1×: the next song isn't pre-started gaplessly (see prepareNext). */
    var speed = 1f
        private set

    private val attrs = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build()

    private val audio by lazy { app.getSystemService(AudioManager::class.java) }
    private val focusRequest by lazy {
        AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
            .setAudioAttributes(attrs)
            .setWillPauseWhenDucked(false)
            .setOnAudioFocusChangeListener(::onFocusChange, main)
            .build()
    }

    fun init(ctx: Context) {
        if (::app.isInitialized) return
        app = ctx.applicationContext
        Store.init(app)
        SongResume.init(app)
        session = MediaSession(app, "LocalMusic").apply {
            setCallback(callback, main)
            setSessionActivity(openAppIntent(app))
            if (Build.VERSION.SDK_INT >= 31) setMediaButtonBroadcastReceiver(ComponentName(app, MediaButtonReceiver::class.java))
            else @Suppress("DEPRECATION") setMediaButtonReceiver(
                PendingIntent.getBroadcast(app, 0, Intent(Intent.ACTION_MEDIA_BUTTON).setClass(app, MediaButtonReceiver::class.java), PendingIntent.FLAG_IMMUTABLE),
            )
        }
        val p = Store.prefs
        queue.restore(listOf("items", "order", "pos", "shuffle", "repeat").associateWith { p.getString("q_$it", null) })
        restorePosition = p.getLong("position", 0)
        speed = Speeds.valid(p.getFloat("speed", 1f))
    }

    fun openAppIntent(ctx: Context): PendingIntent = PendingIntent.getActivity(
        ctx, 0, Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    // --- state for the UI --------------------------------------------------------------------

    /** Debug builds only. */
    fun dlog(msg: String) {
        if (::app.isInitialized && app.applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE != 0) android.util.Log.i("LocalMusic", msg)
    }

    fun addListener(l: () -> Unit) { listeners += l }
    fun removeListener(l: () -> Unit) { listeners -= l }

    val current: Song? get() = queue.current()?.let { songOf(it) }

    /** Files opened from other apps (File Manager, WhatsApp...): negative ids, never saved or put in the library. */
    private val external = HashMap<Long, Song>()
    private var nextExternalId = -2L
    private var resumeAfterExternal: Pair<Long, Long>? = null // (song id, position) to return to when it ends

    /** The playing file vanished from MediaStore (trashed or deleted, e.g. by Plain Youtube): it plays on while open, then is skipped. */
    private val vanished = HashMap<Long, Song>()
    private var lastSong: Song? = null

    private fun songOf(id: Long): Song? = Library.index.byId[id] ?: external[id] ?: vanished[id]
    private fun known(id: Long) = id in Library.index.byId || id in external || id in vanished

    /** The song behind a queue entry: library songs, but also an opened file or a vanished song still playing (the queue screen). */
    fun songFor(id: Long): Song? = songOf(id)

    /** Drop vanished entries other than the one playing now. */
    private fun dropVanished() {
        if (vanished.isEmpty()) return
        val cur = queue.current()
        val gone = vanished.keys.filter { it != cur }
        if (gone.isEmpty()) return
        gone.forEach { vanished.remove(it) }
        queue.retain { known(it) }
    }

    /** LocalMusic itself erased [ids]: if the current song is among them, go on to the next one (stop if nothing is left). */
    fun skipErased(ids: Set<Long>) {
        val cur = queue.current() ?: return
        if (cur !in ids) return
        queue.retain { it !in ids || it == cur }
        if (queue.size <= 1) { stop(); queue.retain { it != cur }; changed(saveQueue = true); return }
        next()
    }

    /**
     * Play a file handed to us by another app. It plays once, inserted after the current song; when it ends the
     * player goes back to the song that was playing before (paused), so the user's queue is untouched.
     */
    fun playExternal(song: Song): Boolean {
        // Unplayable or unreadable? Leave whatever is playing alone.
        try { createPlayer(song).release() } catch (e: Exception) { dlog("can't open ${song.externalUri}: $e"); return false }
        val s = if (song.id >= 0 && song.id in Library.index.byId) song else {
            val id = nextExternalId--
            Song(id, song.title, song.artist, song.album, "", -1, "", 0, 1, 0, song.durationMs, "", song.name, song.size, 0, song.externalUri)
                .also { external[id] = it }
        }
        queue.current()?.let { cur -> if (songOf(cur)?.externalUri == null) resumeAfterExternal = cur to position() }
        dlog("playExternal ${s.title} resumeAfter=$resumeAfterExternal playing=$playing")
        if (queue.isEmpty()) queue.set(listOf(s.id), 0, queue.shuffle)
        else { queue.playNext(s.id); queue.jump(queue.peekNext(auto = false) ?: queue.pos) }
        prepareCurrent(0, play = true)
        return true
    }

    /** While paused the remembered position is the truth (MediaPlayer reports 0 until a pending seek completes). */
    fun position(): Long =
        if (gliding) glideNow() else if (settleTo >= 0) settleTo else if (playing) mp?.let { runCatching { it.currentPosition.toLong() }.getOrNull() } ?: restorePosition else restorePosition

    fun duration(): Long = current?.durationMs?.takeIf { it > 0 } ?: mp?.let { runCatching { it.duration.toLong() }.getOrNull() } ?: 0

    /** Library (re)loaded: drop queue entries whose files are gone and refresh the session. */
    fun onLibraryChanged() {
        val lib = Library.index
        if (lib.byId.isEmpty()) return
        val before = queue.current()
        if (playing && before != null && before !in lib.byId && before !in external) lastSong?.takeIf { it.id == before }?.let { vanished[before] = it }
        queue.retain { known(it) }
        val moved = queue.current() != before
        if (moved && mp != null) prepareCurrent(0, playing)
        else {
            if (moved) { restorePosition = 0; savePosition(0) } // the remembered place belonged to the song that is gone
            prepareNext(); changed(saveQueue = true)
        }
    }

    /**
     * A notification / headset / Bluetooth button after Android reclaimed the process: the library is loaded first. Without
     * a library (no permission, storage not ready) nothing is dropped: an empty library says nothing about the queue.
     */
    private fun ensureLibrary() {
        if (Library.index.byId.isEmpty()) Library.load(app)
        if (queue.isEmpty() || Library.index.byId.isEmpty()) return
        val before = queue.current()
        queue.retain { known(it) }
        if (queue.current() != before && mp == null) restorePosition = 0 // that place belonged to a song that is gone
    }

    /** Songs that failed while playing (onError), one after the other: after a whole queue of them playback stops. */
    private var errorRun = 0

    // --- transport ---------------------------------------------------------------------------

    fun play() {
        // Already playing (e.g. play pressed during a short focus loss, then the focus came back): nothing to start.
        if (playing && mp?.let { runCatching { it.isPlaying }.getOrDefault(false) } == true) { resumeOnFocusGain = false; return }
        ensureLibrary()
        if (queue.isEmpty()) {
            val all = Library.index.songs.map { it.id }
            if (all.isEmpty()) return
            queue.setShuffled(all)
            restorePosition = 0
        }
        if (mp == null && !prepareCurrent(restorePosition, play = false)) return
        if (mp == null || !requestFocus()) return
        val p = startPlayer() ?: run { abandonFocus(); changed(); return }
        applySpeed(p) // after start(): setting PlaybackParams on a paused player would start it
        playing = true
        resumeOnFocusGain = false // playing again: nothing left to resume after a call
        listenStart()
        registerNoisy()
        session.isActive = true
        changed() // starts the foreground service
    }

    fun pause(keepFocus: Boolean = false) {
        if (playing) mp?.let { p -> runCatching { restorePosition = p.currentPosition.toLong() } }
        mp?.let { p -> runCatching { if (p.isPlaying) p.pause() } }
        val wasPlaying = playing
        playing = false
        listenStop()
        // Paused by a call (keepFocus): the noisy receiver stays, so headphones unplugged during the call cancel the
        // automatic resume instead of the music coming back on the speaker afterwards.
        if (!keepFocus) { unregisterNoisy(); abandonFocus(); resumeOnFocusGain = false } // a real pause: no auto-resume after a call
        if (wasPlaying) savePosition()
        releaseIfIdle()
        changed()
    }

    fun toggle() = if (playing) pause() else userPlay()

    /** Play pressed by the user (button, notification, lock screen, headset): a fresh start after a run of broken files. */
    private fun userPlay() { errorRun = 0; play() }

    /**
     * start() on the loaded player. A player that went bad (an error not reported yet) throws IllegalStateException:
     * the song is loaded again and started once more.
     */
    private fun startPlayer(): MediaPlayer? {
        mp?.let { p ->
            try { p.setVolume(fadeVol, fadeVol); p.start(); return p } catch (e: IllegalStateException) { dlog("start failed: $e") }
        }
        if (!prepareCurrent(restorePosition, play = false)) return null
        val q = mp ?: return null
        return try { q.setVolume(fadeVol, fadeVol); q.start(); q } catch (e: IllegalStateException) { dlog("start failed again: $e"); releasePlayers(); null }
    }

    /** Playing, or paused for a moment by a phone call / navigation prompt: the service stays in the foreground. */
    val holdsForeground: Boolean get() = playing || resumeOnFocusGain

    // --- play history: no timer. Listening time is summed from elapsedRealtime at play/pause/track change, and the
    // song is counted (once per time it is played) when it stops or changes, if it ran 30 s or half its length.
    private var listenId = Long.MIN_VALUE
    private var listenMs = 0L
    private var listenFrom = 0L // elapsedRealtime when the current stretch of playing began (0 = not playing)
    private var listenCounted = false

    private fun listenStart() {
        val id = queue.current() ?: return
        if (id != listenId) { listenId = id; listenMs = 0; listenCounted = false }
        listenFrom = SystemClock.elapsedRealtime()
    }

    private fun listenStop() {
        if (listenFrom > 0) { listenMs += SystemClock.elapsedRealtime() - listenFrom; listenFrom = 0 }
        if (listenCounted) return
        val s = songOf(listenId) ?: return
        if (PlayHistory.counts(listenMs, s.durationMs)) { listenCounted = true; Store.recordPlay(s) }
    }

    /** The same song starts over (repeat one, or played again): it can count again. */
    private fun listenRestart() { listenStop(); listenId = Long.MIN_VALUE }

    fun setUiVisible(visible: Boolean) {
        uiVisible = visible
        if (!visible) { if (nextPending) lateNext.run(); if (syncPending) lateSync.run() } // nothing waits in the background
        if (!visible) releaseIfIdle()
    }

    /** Paused with no screen of ours visible: free the decoders. play() prepares again at the remembered position. */
    private fun releaseIfIdle() {
        if (playing || resumeOnFocusGain || uiVisible || mp == null) return
        savePosition(restorePosition)
        releasePlayers()
    }

    fun next() {
        ensureLibrary() // a notification / Bluetooth "next" after the process was reclaimed: without the library every entry looked missing
        errorRun = 0
        val n = queue.peekNext(auto = false)
        if (n == null) { // end of the queue (repeat off): back to the first song, paused
            queue.jump(0); prepareCurrent(0, play = false); pause(); return
        }
        queue.jump(n)
        prepareCurrent(autoStart(), playing)
        releaseIfIdle()
    }

    fun prev() {
        ensureLibrary()
        errorRun = 0
        if (position() > 3000) { seekTo(0); return }
        queue.peekPrev()?.let { queue.jump(it) }
        prepareCurrent(autoStart(), playing)
        releaseIfIdle()
    }

    /** Long items (videos, podcasts: 10 min or more) the queue moves on to continue where they were left; songs start over. */
    private fun autoStart(id: Long? = queue.current()): Long {
        val s = id?.let { songOf(it) } ?: return 0
        return if (s.isVideo) SongResume.get(s) else 0 // 3.22: songs (even long ones) start over
    }
    private const val LONG_MS = 10 * 60_000L

    /** [exact]: that very frame (a glide's end); otherwise the key frame before it (quick). */
    fun seekTo(ms: Long, exact: Boolean = false) {
        stopGlide()
        val p = mp
        restorePosition = ms.coerceIn(0, duration().takeIf { it > 0 } ?: Int.MAX_VALUE.toLong())
        if (p != null) runCatching { p.seekTo(restorePosition, if (exact) MediaPlayer.SEEK_CLOSEST else MediaPlayer.SEEK_PREVIOUS_SYNC) }
        savePosition(restorePosition) // the clamped place (a Bluetooth seek past the end used to be saved as it came)
        changed()
    }

    /** ±10 s (buttons, double-tap, notification, lock screen, headset fast-forward/rewind). */
    fun seekBy(delta: Long) {
        if (current == null) ensureLibrary() // a notification button after the process was reclaimed
        if (current == null) return
        val p = mp
        // a video whose picture is on screen glides there; audio (and a hidden picture) jumps at once as before
        if (p == null || videoOn !== p || current?.isVideo != true || duration() <= 0) { seekTo(SeekStep.target(position(), delta, duration())); return }
        val from = position()
        val to = SeekStep.target(if (gliding) glideTo else from, delta, duration()) // taps during a glide add up
        if (to == from) { seekTo(to); return }
        // quiet blips from each spot the picture passes (3.21; it was muted)
        if (!gliding && settleTo < 0) runCatching { p.setVolume(GLIDE_VOL * duckF * fadeVol, GLIDE_VOL * duckF * fadeVol) }
        main.removeCallbacks(glideStep); main.removeCallbacks(settled); settleTo = -1
        val wasGliding = gliding
        gliding = true; glideMp = p
        glideFrom = from; glideTo = to
        glideT0 = SystemClock.uptimeMillis()
        // frames only ever move on: past the start, and past a frame already shown by this glide (taps add up)
        val dir = if (to >= from) 1 else -1
        lastFrame = if (wasGliding && (lastFrame - from) * dir > 0) lastFrame else from
        val id = ++glideId
        glideKeys = emptyList()
        val kf = keyIndex.takeIf { keyIndexId == current?.id }
        if (kf == null) current?.let { openKeyIndex(it) } // normally open already (when the picture appeared)
        else if (kf.table != null) glideKeys = kf.between(lastFrame, to) // from memory: taps in a row don't wait
        else {
            val a = lastFrame; val b = to
            Thread({
                val k = kf.between(a, b)
                main.post { if (id == glideId && gliding) { glideKeys = k; glideFrame(glideNow()) } }
            }, "keyframes").start()
        }
        glideStep.run()
    }

    // --- ±10 s glide ---------------------------------------------------------------------------
    // Over GLIDE_MS the position moves from where it was to the target and the sliders follow every display frame
    // ([onGlide]). 3.17 seeked to the closest key frame of points along the way, which can lie behind the start: the
    // picture jumped back and forth. 3.18: the key frames between start and target are read from the file's index
    // (KeyFrames, in the background) and shown as the slider passes them (a seek to exactly a key frame is instant
    // and only moves on), one at a time; the end lands on the exact target and the position holds it until it has.
    // Self-timed (not an animator), so it still glides with animations turned off in the developer options.

    private const val GLIDE_MS = 400L
    private const val GLIDE_VOL = 0.25f
    private var gliding = false
    private var glideMp: MediaPlayer? = null
    private var glideFrom = 0L
    private var glideTo = 0L
    private var glideT0 = 0L
    private var frameSeek = false
    private var frameAskedAt = 0L
    private var seekLatency = 60L
    private var lastFrame = 0L
    /** The key frames between the glide's start and target, in passing order (empty until read, or unreadable). */
    private var glideKeys: List<Long> = emptyList()
    private var glideId = 0
    /** The shown video's key-frame index (for [keyIndexId]), opened in the background when its picture appears. */
    private var keyIndex: KeyFrames? = null
    private var keyIndexId = Long.MIN_VALUE

    private fun openKeyIndex(s: Song) {
        if (keyIndexId == s.id) return
        keyIndex?.close(); keyIndex = null
        keyIndexId = s.id
        val u = s.externalUri?.let { Uri.parse(it) } ?: Library.uri(s)
        Thread({
            val k = KeyFrames.open(app, u)
            main.post { if (keyIndexId == s.id && keyIndex == null) keyIndex = k else k?.close() }
            k?.scanAll() // every key frame, once: glides then look up from memory
        }, "keyframes-open").start()
    }
    /** After a glide: the target, until the final seek has landed (-1 = none). */
    private var settleTo = -1L
    /** 0.25 while ducked for another app's short sound; a glide's end restores the volume to it. */
    private var duckF = 1f
    /** Each step of a glide (the visible screen moves its sliders); set only while a screen of ours is started. */
    var onGlide: (() -> Unit)? = null

    private fun glideNow(): Long {
        val f = ((SystemClock.uptimeMillis() - glideT0).toFloat() / GLIDE_MS).coerceIn(0f, 1f)
        return glideFrom + ((glideTo - glideFrom) * f).toLong()
    }

    private val glideStep = object : Runnable {
        override fun run() {
            if (!gliding) return
            if (mp !== glideMp) { stopGlide(); return } // another item started meanwhile
            if (SystemClock.uptimeMillis() - glideT0 >= GLIDE_MS) { endGlide(); return }
            glideFrame(glideNow())
            onGlide?.invoke()
            main.postDelayed(this, 16)
        }
    }

    private fun glideFrame(v: Long) {
        val p = glideMp ?: return
        if (frameSeek) return
        val dir = if (glideTo >= glideFrom) 1 else -1
        // the furthest key frame the slider has reached (aimed one seek's time ahead), past the last one shown and
        // before the target (the end's exact seek shows that)
        val reach = v + dir * (seekLatency * kotlin.math.abs(glideTo - glideFrom) / GLIDE_MS)
        val k = glideKeys.lastOrNull { (it - lastFrame) * dir > 0 && (reach - it) * dir >= 0 && (glideTo - it) * dir > 0 } ?: return
        frameSeek = true; frameAskedAt = SystemClock.uptimeMillis(); lastFrame = k
        runCatching { p.seekTo(k, MediaPlayer.SEEK_CLOSEST_SYNC) }.onFailure { frameSeek = false }
    }

    /** The end: exactly the target frame; the sound comes back once it has landed (1.5 s at the latest). */
    private fun endGlide() {
        gliding = false
        main.removeCallbacks(glideStep)
        val p = glideMp ?: return
        restorePosition = glideTo; settleTo = glideTo
        // in flight like a frame: the next tap's frames wait for it instead of piling up behind it (a freeze)
        frameSeek = true; finalSeek = true
        if (runCatching { p.seekTo(glideTo, MediaPlayer.SEEK_CLOSEST) }.isFailure) { frameSeek = false; finalSeek = false; settled.run(); return }
        savePosition(glideTo)
        main.postDelayed(settled, 1500)
        changed()
        onGlide?.invoke()
    }

    /** The seek in flight is a glide's exact landing (not counted in [seekLatency]). */
    private var finalSeek = false

    private val settled = Runnable {
        if (settleTo < 0) return@Runnable
        settleTo = -1
        frameSeek = false; finalSeek = false
        glideMp?.let { runCatching { it.setVolume(duckF * fadeVol, duckF * fadeVol) } }
        glideMp = null
        onGlide?.invoke()
    }

    /** A seek of [p] landed: time a frame seek, chase the glide, or finish its end. */
    private fun onSeekDone(p: MediaPlayer) {
        if (p !== glideMp) return
        if (frameSeek) {
            frameSeek = false
            if (finalSeek) finalSeek = false else seekLatency = (SystemClock.uptimeMillis() - frameAskedAt).coerceIn(30L, 400L)
        }
        if (gliding) glideFrame(glideNow())
        else if (settleTo >= 0) {
            val cp = runCatching { p.currentPosition.toLong() }.getOrDefault(settleTo)
            if (kotlin.math.abs(cp - settleTo) < 400) { main.removeCallbacks(settled); settled.run() }
        }
    }

    private fun stopGlide() {
        if (!gliding && settleTo < 0) return
        gliding = false; frameSeek = false
        main.removeCallbacks(glideStep); main.removeCallbacks(settled)
        settleTo = -1
        glideMp?.let { runCatching { it.setVolume(duckF * fadeVol, duckF * fadeVol) } }
        glideMp = null
    }

    fun setSpeed(s: Float) {
        speed = Speeds.valid(s)
        Store.prefs.edit().putFloat("speed", speed).apply()
        if (playing) mp?.let { applySpeed(it) } // a paused player gets it in play()
        prepareNextSoon(); changed()
    }

    private fun applySpeed(p: MediaPlayer) {
        runCatching { if (p.playbackParams.speed != speed) p.playbackParams = (p.playbackParams ?: PlaybackParams()).setSpeed(speed) }
    }

    fun stop() {
        pause()
        releasePlayers()
        session.isActive = false // sync() then removes the notification and stops the service
        changed()
    }

    /** Play [ids] starting at [index] (keeps the current shuffle mode). */
    /** Play [ids] from [index]; [startAt] = where that song was left ("Continue from last session?", 3.3). */
    fun playList(ids: List<Long>, index: Int, startAt: Long = 0) {
        if (ids.isEmpty()) return
        errorRun = 0
        queue.set(ids, index, queue.shuffle)
        source = ids
        prepareCurrent(startAt, play = true)
    }

    /** The list last started with Play or Shuffle: still "that list" after songs were added to or taken from the queue. */
    private var source: List<Long>? = null

    /** The queue came from [ids] and one of them is the current song: that list's play button is then play / pause. */
    fun isFrom(ids: List<Long>): Boolean = queue.isList(ids) || (source == ids && queue.current()?.let { it in ids } == true)

    /** A list's own play button: starts the list, or pauses / resumes it when it is what's playing. */
    fun toggleList(ids: List<Long>) = if (isFrom(ids)) toggle() else playList(ids, 0)

    fun shufflePlay(ids: List<Long>) {
        if (ids.isEmpty()) return
        errorRun = 0
        queue.setShuffled(ids)
        source = ids
        prepareCurrent(0, play = true)
    }

    /** A song tapped in the queue: continues where it was left. */
    fun jump(playPos: Int) {
        if (playPos !in 0 until queue.size) return
        errorRun = 0
        queue.jump(playPos)
        prepareCurrent(queue.current()?.let { songOf(it) }?.let { SongResume.get(it) } ?: 0, play = true)
    }

    fun toggleShuffle() {
        queue.setShuffle(!queue.shuffle)
        prepareNextSoon(); changed(saveQueue = true)
    }

    fun cycleRepeat() {
        queue.repeat = queue.repeat.next()
        prepareNextSoon(); changed(saveQueue = true)
    }

    fun playNext(songs: List<Song>) {
        if (songs.isEmpty()) return
        val wasEmpty = queue.isEmpty()
        // one insert (a 20k-song "Play next" was one O(n) insert per song); an empty queue now starts at the first song
        queue.playNext(songs.map { it.id })
        if (wasEmpty) prepareCurrent(0, play = false) else { prepareNext(); changed(saveQueue = true) }
    }

    fun addToQueue(songs: List<Song>) {
        val wasEmpty = queue.isEmpty()
        queue.addToEnd(songs.map { it.id })
        if (wasEmpty) prepareCurrent(0, play = false) else { prepareNext(); changed(saveQueue = true) }
    }

    fun moveInQueue(from: Int, to: Int) {
        queue.move(from, to)
        prepareNext(); changed(saveQueue = true)
    }

    fun removeFromQueue(playPos: Int) {
        if (playPos !in 0 until queue.size) return
        val wasCurrent = playPos == queue.pos
        val wasLast = playPos == queue.size - 1
        queue.removeAt(playPos)
        when {
            queue.isEmpty() -> { stop(); saveQueue() } // (stop() alone kept the removed song in the saved queue)
            // the playing song was the last one: the end of the queue, as with Next (repeat off: the first song, paused)
            wasCurrent && wasLast -> {
                queue.jump(0)
                if (queue.repeat == Repeat.OFF) { prepareCurrent(0, play = false); pause() } else prepareCurrent(0, playing)
            }
            wasCurrent -> prepareCurrent(0, playing)
            else -> { prepareNext(); changed(saveQueue = true) }
        }
    }

    fun clearUpcoming() {
        queue.clearAfterCurrent() // one pass (removing a 20k-song tail one by one froze the screen)
        prepareNext(); changed(saveQueue = true)
    }

    // --- sleep timer -------------------------------------------------------------------------

    /** Volume of the sleep timer's fade-out (1 = none); every start of a player uses it. */
    private var fadeVol = 1f

    private fun setFade(v: Float) {
        fadeVol = v
        for (p in listOfNotNull(mp, nextMp)) if (p !== glideMp) runCatching { p.setVolume(duckF * v, duckF * v) } // the gapless next one starts at it too
    }

    /**
     * Runs [SleepFade.MS] before the timer ends, then once a second until it does: the volume goes down to silence and
     * the music pauses (no step runs at any other time). The next play is at full volume again.
     */
    private val sleepRunnable = object : Runnable {
        override fun run() {
            if (sleepAt == 0L) return
            val left = sleepAt - SystemClock.elapsedRealtime()
            if (left <= 0) { sleepAt = 0; pause(); setFade(1f); return }
            setFade(SleepFade.volume(left))
            main.postDelayed(this, 1000)
        }
    }

    fun setSleepMinutes(min: Int) {
        main.removeCallbacks(sleepRunnable)
        if (fadeVol != 1f) setFade(1f)
        sleepEndOfSong = false
        sleepAt = if (min > 0) SystemClock.elapsedRealtime() + min * 60_000L else 0
        if (min > 0) main.postDelayed(sleepRunnable, (min * 60_000L - SleepFade.MS).coerceAtLeast(0))
        prepareNext(); changed()
    }

    fun setSleepEndOfSong() {
        main.removeCallbacks(sleepRunnable)
        if (fadeVol != 1f) setFade(1f)
        sleepAt = 0
        sleepEndOfSong = true
        prepareNext(); changed()
    }

    // --- MediaPlayer plumbing ----------------------------------------------------------------

    private fun createPlayer(s: Song): MediaPlayer {
        val p = MediaPlayer()
        try {
            p.setAudioAttributes(attrs)
            p.setWakeMode(app, PowerManager.PARTIAL_WAKE_LOCK)
            p.setDataSource(app, s.externalUri?.let { Uri.parse(it) } ?: Library.uri(s))
            p.prepare() // local file: a few ms
        } catch (e: Exception) {
            p.release(); throw e
        }
        p.setOnCompletionListener(::onCompletion)
        p.setOnErrorListener { which, _, _ -> onError(which); true }
        p.setOnSeekCompleteListener { onSeekDone(it) }
        return p
    }

    private fun releasePlayers() {
        stopGlide()
        videoOn = null // a released player lets go of its surface
        nextMp?.release(); nextMp = null; nextPos = -1
        mp?.release(); mp = null
    }

    /**
     * Load the queue's current song. Unplayable files are skipped (and dropped from the queue); [startAt] belongs to the
     * song asked for, so a song that follows a broken one starts from its beginning. Running off the end of the queue
     * that way (repeat off) ends like the queue does: the first song, paused.
     */
    private fun prepareCurrent(startAt: Long, play: Boolean): Boolean {
        if (startAt == 0L) listenRestart() else listenStop() // the previous song (or this one from the start again)
        rememberLoaded()
        dropVanished()
        releasePlayers()
        var at = startAt
        var playNow = play
        var tries = queue.size
        while (tries-- > 0) {
            val id = queue.current() ?: break
            val s = songOf(id)
            // No library (not loaded yet, no permission, storage not ready): unknown is not "missing", keep the queue.
            if (s == null && Library.index.byId.isEmpty()) break
            if (s != null) {
                val p = try { createPlayer(s) } catch (_: Exception) { null }
                if (p != null) {
                    // MediaStore may not know the length (0): the player does after prepare()
                    val len = s.durationMs.takeIf { it > 0 } ?: runCatching { p.duration.toLong() }.getOrDefault(0L)
                    at = SongResume.startAt(at, len)
                    if (at > 0 && runCatching { p.seekTo(at.toInt()) }.isFailure) at = 0
                    mp = p
                    loadedId = id
                    attachVideo(p)
                    restorePosition = at
                    break
                }
            }
            at = 0 // missing or broken file: dropped
            val wasLast = queue.pos == queue.size - 1
            queue.removeAt(queue.pos)
            if (wasLast && !queue.isEmpty()) { queue.jump(0); if (queue.repeat == Repeat.OFF) playNow = false }
        }
        if (mp == null) {
            playing = false; resumeOnFocusGain = false; unregisterNoisy(); abandonFocus()
            changed(saveQueue = true)
            return false
        }
        prepareNextSoon()
        savePosition(at)
        when {
            playNow -> { play(); saveQueue() }
            play -> { pause(); saveQueue() } // ran off the end of the queue
            else -> { if (playing) { playing = false; unregisterNoisy() }; changed(saveQueue = true) }
        }
        return true
    }

    // Opening the following song's file takes long enough to feel in a tap. While a screen of ours shows, the tap
    // (loop, shuffle, next, play…) answers first and the following song is opened once the taps have settled.
    private const val NEXT_DELAY = 250L
    private var nextPending = false
    private var retired: MediaPlayer? = null // no longer the next one, released with [lateNext]
    private val lateNext: Runnable = Runnable { prepareNext() }

    private fun prepareNextSoon() {
        if (!uiVisible) { prepareNext(); return }
        // The old "next" is unlinked at once: a song that ends in the meantime goes on by the queue as it is now.
        val p = mp
        if (nextMp != null && p != null) runCatching { p.setNextMediaPlayer(null) }
        if (nextMp != null) { retired?.release(); retired = nextMp; nextMp = null }
        nextPos = -1
        if (p != null) runCatching { p.isLooping = false }
        nextPending = true
        main.removeCallbacks(lateNext); main.postDelayed(lateNext, NEXT_DELAY)
    }

    /** Gapless: hand the following song to MediaPlayer.setNextMediaPlayer. */
    private fun prepareNext() {
        nextPending = false
        main.removeCallbacks(lateNext)
        retired?.release(); retired = null
        // Unlink before releasing: a released player left as "next" of the current one was started at its end.
        if (nextMp != null) mp?.let { runCatching { it.setNextMediaPlayer(null) } }
        nextMp?.release(); nextMp = null; nextPos = -1
        val p = mp ?: return
        val n = queue.peekNext(auto = true)
        val ext = current?.externalUri != null
        val loop = !ext && !sleepEndOfSong && n != null && n == queue.pos
        runCatching { p.isLooping = loop }
        // Not at 1×: a pre-started next player would begin at 1× (setting its speed would start it early), so the next
        // song is prepared when it starts and gets the speed in play().
        if (ext || loop || n == null || sleepEndOfSong || speed != 1f) { runCatching { p.setNextMediaPlayer(null) }; return }
        val s = songOf(queue.idAt(n)) ?: return
        // An item that continues where it was left is prepared when it starts (at that place), not gaplessly.
        if (autoStart(s.id) > 0) { runCatching { p.setNextMediaPlayer(null) }; return }
        // A video while its picture is on screen is prepared when it starts (with the surface), not gaplessly:
        // the prepared-next player never gets a surface.
        if (s.isVideo && videoHolder != null) { runCatching { p.setNextMediaPlayer(null) }; return }
        try {
            val np = createPlayer(s)
            if (fadeVol != 1f) runCatching { np.setVolume(fadeVol, fadeVol) }
            p.setNextMediaPlayer(np)
            nextMp = np; nextPos = n
        } catch (_: Exception) {
            runCatching { p.setNextMediaPlayer(null) }
        }
    }

    private fun onCompletion(done: MediaPlayer) {
        if (done !== mp) return
        errorRun = 0
        if (loadedId != Long.MIN_VALUE) SongResume.clear(loadedId) // played to the end: next time from the start
        loadedId = Long.MIN_VALUE
        listenRestart()
        val np = nextMp
        if (np != null && nextPos >= 0) { // the framework already started the next player
            queue.jump(nextPos)
            dropVanished()
            mp = np; nextMp = null; nextPos = -1
            loadedId = queue.current() ?: Long.MIN_VALUE
            if (videoOn === done) videoOn = null
            done.release()
            attachVideo(np)
            restorePosition = 0
            prepareNext()
            listenStart()
            changed(saveQueue = true)
            savePosition(0)
            return
        }
        if (current?.externalUri != null) { // an opened file ends: back to what was playing before, paused
            val back = resumeAfterExternal
            resumeAfterExternal = null
            dlog("external ended, back to $back")
            val endedId = queue.current()
            queue.removeAt(queue.pos)
            external.remove(endedId)
            if (back != null) queue.playOrder().indexOf(back.first).takeIf { it >= 0 }?.let { queue.jump(it) }
            if (queue.isEmpty()) { releasePlayers(); pause(); return }
            prepareCurrent(back?.second ?: 0, play = false); pause(); return
        }
        val n = queue.peekNext(auto = true)
        if (sleepEndOfSong) {
            sleepEndOfSong = false
            if (n != null) queue.jump(n)
            prepareCurrent(0, play = false); pause(); return
        }
        if (n == null) { queue.jump(0); prepareCurrent(0, play = false); pause(); return }
        queue.jump(n)
        prepareCurrent(autoStart(), play = true)
    }

    private fun onError(p: MediaPlayer) {
        if (p === nextMp) {
            mp?.let { runCatching { it.setNextMediaPlayer(null) } }
            nextMp?.release(); nextMp = null; nextPos = -1; return
        }
        if (p !== mp) return
        val wasPlaying = playing
        val n = queue.peekNext(auto = false)
        // A run of files that open but fail while playing (repeat all) skipped round and round for ever: stop after
        // every entry failed once in a row.
        errorRun++
        if (n == null || queue.size <= 1 || errorRun >= queue.size) { errorRun = 0; releasePlayers(); pause(); return }
        queue.jump(n)
        prepareCurrent(0, wasPlaying)
    }

    // --- video picture -----------------------------------------------------------------------
    // Only the now-playing screen calls showVideo(), and only for a video item with the Video toggle on while the
    // activity is visible. Audio playback reads videoHolder (null) and nothing else.

    private var videoHolder: SurfaceHolder? = null
    private var videoOn: MediaPlayer? = null // the player that has the surface

    /** Show the current video's picture on [holder], or stop drawing it (null): the video decoder is then shut down. */
    fun showVideo(holder: SurfaceHolder?) {
        if (holder === videoHolder) return
        videoHolder = holder
        videoOn?.let { runCatching { it.setDisplay(null) } }
        videoOn = null
        mp?.let { attachVideo(it) }
        // A following video is prepared gaplessly only while no picture is shown (see prepareNext).
        val n = queue.peekNext(auto = true)
        if (mp != null && n != null && songOf(queue.idAt(n))?.isVideo == true) prepareNext()
    }

    private fun attachVideo(p: MediaPlayer) {
        val h = videoHolder ?: return
        if (current?.isVideo != true) return
        runCatching {
            p.setDisplay(h)
            p.setScreenOnWhilePlaying(true) // the screen stays on only while the picture plays
            videoOn = p
            current?.let { openKeyIndex(it) } // for ±10 s glides
        }
    }

    // --- audio focus & noisy -----------------------------------------------------------------

    /** Focus taken for a moment (a call, a navigation prompt): our request is still Android's, but play must ask again. */
    private var focusLost = false

    private fun requestFocus(): Boolean {
        if (hasFocus && !focusLost) return true
        // During a call this is refused, so pressing play doesn't start music over the call; it resumes after it (GAIN).
        hasFocus = audio.requestAudioFocus(focusRequest) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED
        if (hasFocus) focusLost = false
        return hasFocus
    }

    private fun abandonFocus() {
        if (!hasFocus && !focusLost) return
        audio.abandonAudioFocusRequest(focusRequest)
        hasFocus = false; focusLost = false
    }

    private fun onFocusChange(change: Int) {
        when (change) {
            AudioManager.AUDIOFOCUS_LOSS -> { resumeOnFocusGain = false; hasFocus = false; focusLost = false; pause() }
            AudioManager.AUDIOFOCUS_LOSS_TRANSIENT -> { if (playing) { resumeOnFocusGain = true; focusLost = true; pause(keepFocus = true) } }
            AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK -> { duckF = 0.25f; if (glideMp == null) mp?.let { runCatching { it.setVolume(0.25f * fadeVol, 0.25f * fadeVol) } } }
            AudioManager.AUDIOFOCUS_GAIN -> {
                hasFocus = true; focusLost = false; duckF = 1f
                if (glideMp == null) mp?.let { runCatching { it.setVolume(fadeVol, fadeVol) } }
                if (resumeOnFocusGain) { resumeOnFocusGain = false; play() }
            }
        }
    }

    /**
     * Headphones unplugged / Bluetooth disconnected: pause. Registered while playing, and while paused by a call (then it
     * cancels the resume after the call, so the music doesn't come back on the speaker).
     */
    private val noisy = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) { if (playing || resumeOnFocusGain) pause() }
    }

    private fun registerNoisy() {
        if (noisyRegistered) return
        val f = IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY)
        if (Build.VERSION.SDK_INT >= 33) app.registerReceiver(noisy, f, Context.RECEIVER_NOT_EXPORTED) else app.registerReceiver(noisy, f)
        noisyRegistered = true
    }

    private fun unregisterNoisy() {
        if (!noisyRegistered) return
        runCatching { app.unregisterReceiver(noisy) }
        noisyRegistered = false
    }

    // --- persistence -------------------------------------------------------------------------

    fun savePosition(pos: Long = position()) {
        if (!::app.isInitialized) return
        Store.prefs.edit().putLong("position", pos).apply()
        current?.let { if (it.id == loadedId) SongResume.put(it, pos, lengthOf(it)) }
    }

    /** The song the player holds now ([mp]); its position is kept per song when another one is loaded (3.3). */
    private var loadedId = Long.MIN_VALUE

    /** Length of [s]: MediaStore's, else what the loaded player says (MediaStore leaves DURATION empty for some files). */
    private fun lengthOf(s: Song): Long = s.durationMs.takeIf { it > 0 }
        ?: mp?.takeIf { loadedId == s.id }?.let { runCatching { it.duration.toLong() }.getOrNull() }?.takeIf { it > 0 } ?: 0

    private fun rememberLoaded() {
        val id = loadedId
        if (id == Long.MIN_VALUE || mp == null) return
        val s = songOf(id) ?: return
        val pos = if (playing) mp?.let { runCatching { it.currentPosition.toLong() }.getOrNull() } ?: restorePosition else restorePosition
        SongResume.put(s, pos, lengthOf(s))
    }

    private fun saveQueue() {
        val e = Store.prefs.edit()
        val saved = PlayQueue().apply { restore(queue.save()); repeat = queue.repeat; retain { it >= 0 } } // opened files aren't kept
        for ((k, v) in saved.save()) e.putString("q_$k", v)
        e.apply()
    }

    // --- session / notification --------------------------------------------------------------

    private var syncPending = false
    private var queueDirty = false
    private val lateSync: Runnable = Runnable {
        syncPending = false
        main.removeCallbacks(lateSync)
        if (queueDirty) { queueDirty = false; saveQueue() }
        updateSession()
        PlaybackService.sync(app)
    }

    /** On screen the buttons change first; the saved queue, session and notification follow right after that frame. */
    private fun changed(saveQueue: Boolean = false) {
        lastSong = current
        if (saveQueue) queueDirty = true
        if (!uiVisible) { lateSync.run(); for (l in listeners.toList()) l(); return }
        for (l in listeners.toList()) l()
        syncPending = true
        main.removeCallbacks(lateSync); main.post(lateSync)
    }

    private fun updateSession() {
        val s = current
        val state = when {
            s == null -> PlaybackState.STATE_NONE
            playing -> PlaybackState.STATE_PLAYING
            else -> PlaybackState.STATE_PAUSED
        }
        session.setPlaybackState(
            PlaybackState.Builder()
                .setActions(
                    PlaybackState.ACTION_PLAY or PlaybackState.ACTION_PAUSE or PlaybackState.ACTION_PLAY_PAUSE or
                        PlaybackState.ACTION_SKIP_TO_NEXT or PlaybackState.ACTION_SKIP_TO_PREVIOUS or
                        PlaybackState.ACTION_SEEK_TO or PlaybackState.ACTION_STOP or
                        PlaybackState.ACTION_FAST_FORWARD or PlaybackState.ACTION_REWIND,
                )
                // Android 13+ media controls (lock screen, quick settings) show these next to prev/play/next
                .addCustomAction(PlaybackState.CustomAction.Builder(CUSTOM_BACK, tr("Back 10 s", "10 sn geri"), R.drawable.mus_ic_back10).build())
                .addCustomAction(PlaybackState.CustomAction.Builder(CUSTOM_FWD, tr("Forward 10 s", "10 sn ileri"), R.drawable.mus_ic_fwd10).build())
                .setState(state, position(), if (playing) speed else 0f, SystemClock.elapsedRealtime())
                .build(),
        )
        val id = s?.id ?: Long.MIN_VALUE + 1 // "no song" (external ids are negative)
        if (id != metaFor) {
            metaFor = id
            art = null
            setMetadata(s, null)
            if (s != null) Art.async(app, s.id, 512) { b ->
                if (metaFor == s.id && b != null) { art = b; setMetadata(s, b); PlaybackService.sync(app); for (l in listeners.toList()) l() }
            }
        }
    }

    /** Cover art of [ids] changed on disk: reload the notification / lock-screen art if the current song is one of them. */
    fun onArtChanged(ids: Set<Long>) {
        if (!::app.isInitialized) return
        val cur = queue.current() ?: return
        if (cur in ids) main.post { metaFor = Long.MIN_VALUE; updateSession(); PlaybackService.sync(app) }
    }

    private fun setMetadata(s: Song?, bmp: Bitmap?) {
        if (s == null) { session.setMetadata(null); return }
        val b = MediaMetadata.Builder()
            .putString(MediaMetadata.METADATA_KEY_TITLE, s.title)
            .putString(MediaMetadata.METADATA_KEY_ARTIST, s.shownArtist)
            .putString(MediaMetadata.METADATA_KEY_ALBUM, s.album)
            .putString(MediaMetadata.METADATA_KEY_ALBUM_ARTIST, s.mainArtist)
            .putString(MediaMetadata.METADATA_KEY_MEDIA_ID, s.id.toString())
            .putLong(MediaMetadata.METADATA_KEY_DURATION, s.durationMs)
            .putLong(MediaMetadata.METADATA_KEY_TRACK_NUMBER, queue.pos + 1L)
            .putLong(MediaMetadata.METADATA_KEY_NUM_TRACKS, queue.size.toLong())
        if (bmp != null) b.putBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART, bmp)
        session.setMetadata(b.build())
    }

    private val callback = object : MediaSession.Callback() {
        override fun onPlay() = userPlay()
        override fun onPause() = pause()
        override fun onSkipToNext() = next()
        override fun onSkipToPrevious() = prev()
        override fun onSeekTo(pos: Long) = seekTo(pos)
        override fun onFastForward() = seekBy(SeekStep.MS)
        override fun onRewind() = seekBy(-SeekStep.MS)
        override fun onCustomAction(action: String, extras: android.os.Bundle?) {
            when (action) { CUSTOM_BACK -> seekBy(-SeekStep.MS); CUSTOM_FWD -> seekBy(SeekStep.MS) }
        }
        override fun onStop() = stop()
        // the headset / Bluetooth button: 1× play/pause, 2× next, 3× previous, hold = stop after this song
        override fun onMediaButtonEvent(i: android.content.Intent): Boolean {
            @Suppress("DEPRECATION")
            val k = (if (android.os.Build.VERSION.SDK_INT >= 33) i.getParcelableExtra(android.content.Intent.EXTRA_KEY_EVENT, KeyEvent::class.java)
                else i.getParcelableExtra<KeyEvent>(android.content.Intent.EXTRA_KEY_EVENT)) ?: return super.onMediaButtonEvent(i)
            if (k.keyCode != KeyEvent.KEYCODE_HEADSETHOOK && k.keyCode != KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE) return super.onMediaButtonEvent(i)
            buttonKey(k)
            return true
        }
    }

    private var presses = 0
    private var held = false
    private val flushPresses = Runnable {
        val n = presses
        presses = 0
        when { n == 1 -> toggle(); n == 2 -> next(); n >= 3 -> prev() }
    }

    /** Counts presses of the one headset button (a short wait tells 1, 2 and 3 apart). */
    private fun buttonKey(k: KeyEvent) {
        when (k.action) {
            KeyEvent.ACTION_DOWN -> if (k.repeatCount == 0) held = false
                else if (!held) { held = true; main.removeCallbacks(flushPresses); presses = 0; toggleStopAfterSong() }
            KeyEvent.ACTION_UP -> if (!held) { presses++; main.removeCallbacks(flushPresses); main.postDelayed(flushPresses, 450) }
        }
    }

    /** Pause after the current song, or cancel that (hold play/pause, hold the headset button). */
    fun toggleStopAfterSong(): Boolean {
        if (sleepEndOfSong) setSleepMinutes(0) else setSleepEndOfSong()
        return sleepEndOfSong
    }
    private const val CUSTOM_BACK = "back10"
    private const val CUSTOM_FWD = "fwd10"


    /** Keys from MediaButtonReceiver (when no session was active). */
    fun handleKey(code: Int) {
        when (code) {
            KeyEvent.KEYCODE_MEDIA_PLAY -> userPlay()
            KeyEvent.KEYCODE_MEDIA_PAUSE -> pause()
            KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, KeyEvent.KEYCODE_HEADSETHOOK -> toggle()
            KeyEvent.KEYCODE_MEDIA_NEXT -> next()
            KeyEvent.KEYCODE_MEDIA_PREVIOUS -> prev()
            KeyEvent.KEYCODE_MEDIA_STOP -> stop()
            KeyEvent.KEYCODE_MEDIA_FAST_FORWARD -> seekBy(SeekStep.MS)
            KeyEvent.KEYCODE_MEDIA_REWIND -> seekBy(-SeekStep.MS)
        }
    }
}
