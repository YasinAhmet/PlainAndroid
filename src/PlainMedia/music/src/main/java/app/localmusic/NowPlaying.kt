package app.localmusic

import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ActivityInfo
import android.content.res.ColorStateList
import android.media.AudioManager
import android.view.GestureDetector
import android.widget.SeekBar
import android.os.SystemClock
import android.view.Gravity
import android.view.MotionEvent
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.TextView
import app.plain.lang.tr
import app.plain.ui.Ic
import app.plain.ui.Sheet
import kotlin.math.min

/**
 * Now playing, 3.22: the same screen as the Youtube tab's player (layout 4), so every player in the app looks and
 * works alike.
 *  - Top bar: ⌄ · Video | Audio (eye / headphones, videos only) · PiP · ✕ (stop).
 *  - The picture (or the art); double-tap its sides = ∓10 s, hold = 2× while held, tap = full screen (or its
 *    overlay), fling down = close; in full screen, slide up/down on the left = brightness, on the right = volume.
 *  - Title with shuffle and repeat buttons (always there: grey = off, accent = on; tap = switch) and the sleep timer's
 *    icon while it runs (tap = its menu), ★, the artist line, one row with a big time slider and a
 *    small volume slider, and one row of buttons: Add to playlist · Share · ⏮ ▶ ⏭ · ⋮ · Full screen.
 *  - ⋮ is a sheet: queue, shuffle, repeat, speed, sleep timer, the song's own menu.
 */
@SuppressLint("ViewConstructor")
class NowPlayingView(private val act: MainActivity) : FrameLayout(act) {
    private val art = ArtView(act, act.dpf(10))
    private val title = act.text("", 16f, C.TEXT, bold = true, lines = 2)
    private val artist = act.text("", 13f, C.DIM)
    private val statusV = act.text("", 12f, C.ACCENT)
    private val seek: SeekBar
    private val posV = act.text("0:00", 12f, C.DIM).apply { fontFeatureSettings = "tnum" }
    private val durV = act.text("0:00", 12f, C.DIM).apply { fontFeatureSettings = "tnum" }
    private var dragging = false
    private val playBtn: ImageView
    private val shuffleIc: ImageView
    private val repeatIc: ImageView
    private val sleepIc: ImageView
    private var shownId = Long.MIN_VALUE
    private val col: LinearLayout
    private val stage: FrameLayout
    private val topBar: LinearLayout
    private val controls: LinearLayout
    private val modeSeg: LinearLayout
    private val videoChip: ImageView
    private val audioChip: ImageView
    private val pipBtn: ImageView
    private val fsBtn: ImageView
    private val seekHint: TextView
    private val volIcon: ImageView
    private val volBar: SeekBar
    private val audio = act.getSystemService(AudioManager::class.java)
    private val vol = VolumeModel(audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC))
    var inPip = false
        private set

    // Video: the picture only while Video is chosen and we are visible.
    private var picture: PictureView? = null
    var fullscreen = false
        private set

    // fullscreen overlay: pause / play in the middle and one row at the bottom (big time slider, small volume, leave)
    private val fsBar: LinearLayout
    private val fsPlay: ImageView
    private val fsSeek: SeekBar
    private val fsPos: TextView
    private val fsDur: TextView
    private val fsVol: SeekBar
    private val hideFs = Runnable { if (Player.playing) showFsControls(false) }

    // gestures shared with the Youtube player: hold = 2×, fullscreen slides = brightness / volume
    private var boosted = false
    private var boostFrom = 1f
    private var adjust = 0 // 0 none, 1 brightness, 2 volume
    private var volAcc = 0f

    private fun sq(res: Int, desc: String, onClick: (View) -> Unit) = ImageView(act).apply {
        setImageResource(res); imageTintList = ColorStateList.valueOf(C.TEXT)
        setPadding(act.dp(11), act.dp(11), act.dp(11), act.dp(11))
        background = ripple(act.outline(act.dpf(12), C.OUTLINE_BTN))
        contentDescription = desc
        setOnClickListener(onClick)
    }

    /** A small icon next to the title that is also its switch (18 dp drawn, 44 dp to touch). */
    private fun badge(res: Int, desc: String, onClick: () -> Unit) = ImageView(act).apply {
        setImageResource(res); imageTintList = ColorStateList.valueOf(C.ACCENT); contentDescription = desc
        setPadding(act.dp(13), act.dp(13), act.dp(13), act.dp(13))
        background = ripple(null)
        setOnClickListener { onClick() }
    }

    init {
        isClickable = true // swallow touches meant for the list below
        setBackgroundColor(C.BG)
        col = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        addView(col, LayoutParams(MATCH, MATCH))

        // --- top bar: ⌄ · Video | Audio · … · PiP · ✕
        topBar = LinearLayout(act).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(act.dp(4), act.dp(4), act.dp(8), act.dp(4)) }
        topBar.addView(act.icon(R.drawable.mus_ic_down, desc = tr("Minimise", "Küçült")) { act.closeNowPlaying() })
        modeSeg = LinearLayout(act).apply { background = act.outline(act.dpf(12)); visibility = View.GONE }
        fun seg(res: Int, desc: String, video: Boolean) = ImageView(act).apply {
            setImageResource(res); setPadding(act.dp(10), act.dp(8), act.dp(10), act.dp(8))
            background = ripple(null); contentDescription = desc
            setOnClickListener { Store.prefs.edit().putBoolean("video", video).apply(); Player.current?.let { syncVideo(it) } }
        }
        videoChip = seg(R.drawable.mus_ic_eye, tr("Watch", "İzle"), true)
        audioChip = seg(R.drawable.mus_ic_headphones, tr("Listen", "Dinle"), false)
        modeSeg.addView(videoChip, lpL(act.dp(44), act.dp(40)))
        modeSeg.addView(View(act).apply { setBackgroundColor(C.OUTLINE) }, lpL(act.dp(1), MATCH))
        modeSeg.addView(audioChip, lpL(act.dp(44), act.dp(40)))
        topBar.addView(modeSeg, lpL(WRAP, WRAP).apply { marginStart = act.dp(4) })
        topBar.addView(View(act), lpL(0, 1, 1f))
        pipBtn = act.icon(R.drawable.mus_ic_pip, desc = tr("Picture-in-picture", "Pencere içinde pencere")) { act.enterPip() }.apply { visibility = View.GONE }
        topBar.addView(pipBtn)
        topBar.addView(act.icon(R.drawable.mus_ic_close, desc = tr("Stop and close", "Durdur ve kapat")) { Player.stop(); act.closeNowPlaying() })
        col.addView(topBar, lpL(MATCH, WRAP))

        // --- the stage: art (square, as large as fits) or the picture
        stage = object : FrameLayout(act) {
            override fun onMeasure(w: Int, h: Int) {
                val size = min(MeasureSpec.getSize(w), MeasureSpec.getSize(h)) - act.dp(if (fullscreen || inPip) 0 else 40)
                super.onMeasure(w, h)
                art.measure(MeasureSpec.makeMeasureSpec(size.coerceAtLeast(0), MeasureSpec.EXACTLY), MeasureSpec.makeMeasureSpec(size.coerceAtLeast(0), MeasureSpec.EXACTLY))
            }
        }
        stage.addView(art, LayoutParams(WRAP, WRAP, Gravity.CENTER))
        seekHint = act.text("", 18f, C.TEXT, bold = true).apply {
            background = oval(0x66000000); gravity = Gravity.CENTER; visibility = View.GONE
            setPadding(act.dp(18), act.dp(18), act.dp(18), act.dp(18))
        }
        stage.addView(seekHint, LayoutParams(WRAP, WRAP, Gravity.CENTER_VERTICAL or Gravity.START).apply { setMargins(act.dp(32), 0, act.dp(32), 0) })
        val gd = GestureDetector(act, object : GestureDetector.SimpleOnGestureListener() {
            override fun onDown(e: MotionEvent) = true
            override fun onSingleTapConfirmed(e: MotionEvent): Boolean {
                if (picture != null) { if (fullscreen) showFsControls(fsBar.visibility != View.VISIBLE) else setFullscreen(true) }
                return true
            }
            override fun onDoubleTap(e: MotionEvent): Boolean {
                val left = e.x < stage.width / 2f
                Player.seekBy(if (left) -SeekStep.MS else SeekStep.MS)
                flash(if (left) tr("« 10 s", "« 10 sn") else tr("10 s »", "10 sn »"), left)
                kickFs()
                return true
            }
            override fun onFling(e1: MotionEvent?, e2: MotionEvent, vx: Float, vy: Float): Boolean {
                if (vy > 1500 && Math.abs(vy) > Math.abs(vx) * 1.5f && !fullscreen && !inPip && adjust == 0) { act.closeNowPlaying(); return true }
                return false
            }
            // hold: 2× while the finger stays down
            override fun onLongPress(e: MotionEvent) { if (adjust == 0) boost(true) }
            override fun onScroll(e1: MotionEvent?, e2: MotionEvent, dx: Float, dy: Float): Boolean {
                if (!fullscreen || e1 == null || e2.pointerCount > 1 || boosted) return false
                if (adjust == 0) {
                    val mx = Math.abs(e2.x - e1.x); val my = Math.abs(e2.y - e1.y)
                    if (my < act.dp(16) || my < mx * 1.5f) return false
                    adjust = if (e1.x < stage.width / 2f) 1 else 2
                    volAcc = 0f
                }
                val f = dy / stage.height.coerceAtLeast(1) // finger up = more
                if (adjust == 1) brightnessBy(f) else volumeBy(f)
                return true
            }
        })
        stage.setOnTouchListener { _, e ->
            if (inPip) return@setOnTouchListener false
            if (e.actionMasked == MotionEvent.ACTION_DOWN) adjust = 0
            if (e.actionMasked == MotionEvent.ACTION_UP || e.actionMasked == MotionEvent.ACTION_CANCEL) {
                boost(false)
                if (adjust != 0) { adjust = 0; removeCallbacks(hideHint); postDelayed(hideHint, 500) }
            }
            gd.onTouchEvent(e)
        }
        fsBar = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(0xCC000000.toInt()) // a darkening scrim over the picture
            setPadding(act.dp(16), act.dp(8), act.dp(16), act.dp(10))
            visibility = View.GONE
            isClickable = true // taps on the scrim keep it up instead of reaching the picture's gestures
            setOnClickListener { kickFs() }
        }
        fsPos = act.text("0:00", 12f, C.DIM).apply { fontFeatureSettings = "tnum" }
        fsDur = act.text("0:00", 12f, C.DIM).apply { fontFeatureSettings = "tnum" }
        fsSeek = bar(C.ACCENT).apply {
            minHeight = act.dp(6); maxHeight = act.dp(6)
            contentDescription = tr("Seek", "İlerleme çubuğu")
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(sb: SeekBar, p: Int, fromUser: Boolean) { if (fromUser) fsPos.text = Text.time(p.toLong()) }
                override fun onStartTrackingTouch(sb: SeekBar) { dragging = true; removeCallbacks(hideFs) }
                override fun onStopTrackingTouch(sb: SeekBar) { dragging = false; Player.seekTo(sb.progress.toLong()); kickFs() }
            })
        }
        fsBar.addView(fsPos)
        fsBar.addView(fsSeek, lpL(0, WRAP, 3f))
        fsBar.addView(fsDur)
        fsBar.addView(ImageView(act).apply {
            setImageResource(R.drawable.mus_ic_volume); tint(C.DIM); contentDescription = tr("Volume", "Ses düzeyi")
        }, lpL(act.dp(20), act.dp(20)).apply { leftMargin = act.dp(20); rightMargin = act.dp(2) })
        fsVol = bar(C.TEXT).apply {
            max = vol.max
            contentDescription = tr("Volume", "Ses düzeyi")
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(sb: SeekBar, p: Int, fromUser: Boolean) { if (fromUser) { setVolume(p); if (volBar.progress != p) volBar.progress = p } }
                override fun onStartTrackingTouch(sb: SeekBar) { removeCallbacks(hideFs) }
                override fun onStopTrackingTouch(sb: SeekBar) { kickFs() }
            })
        }
        fsBar.addView(fsVol, lpL(0, WRAP, 1f))
        fsBar.addView(act.icon(R.drawable.mus_ic_fullscreen_exit, 44, 11, desc = tr("Leave full screen", "Tam ekrandan çık")) { setFullscreen(false) },
            lpL(act.dp(44), act.dp(44)).apply { leftMargin = act.dp(6) })
        stage.addView(fsBar, LayoutParams(MATCH, WRAP, Gravity.BOTTOM))
        fsPlay = act.icon(R.drawable.mus_ic_fs_pause, 72, 18, desc = tr("Play/pause", "Oynat/duraklat")) { Player.toggle(); kickFs() }.apply {
            background = ripple(oval(0x66000000).apply { setStroke(act.dp(1), C.OUTLINE_BTN) })
            visibility = View.GONE
        }
        stage.addView(fsPlay, LayoutParams(act.dp(72), act.dp(72), Gravity.CENTER))
        col.addView(stage, lpL(MATCH, 0, 1f))

        // --- controls: title + status icons, artist line, slider row, button row
        controls = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL; setPadding(act.dp(14), act.dp(10), act.dp(14), act.dp(12)) }
        val titleRow = LinearLayout(act).apply { gravity = Gravity.CENTER_VERTICAL }
        // the song's names are links: title → album page, artist line → artist page; hold the title: ★ Favourites
        title.setOnClickListener { Player.current?.let { act.goToAlbum(it) } }
        title.setOnLongClickListener { Player.current?.let { act.toggleFavourite(it) }; true }
        titleRow.addView(title, lpL(0, WRAP, 1f))
        shuffleIc = badge(R.drawable.mus_ic_shuffle, "") { Player.toggleShuffle() }
        repeatIc = badge(R.drawable.mus_ic_repeat, "") { Player.cycleRepeat() } // off → all → this song
        sleepIc = badge(R.drawable.mus_ic_timer, tr("Sleep timer on", "Uyku zamanlayıcısı açık")) { act.sleepMenu() }.apply { visibility = View.GONE }
        for (b in listOf(sleepIc, shuffleIc, repeatIc)) titleRow.addView(b, lpL(act.dp(44), act.dp(44)))
        controls.addView(titleRow, lpL(MATCH, WRAP))
        artist.setPadding(0, act.dp(2), 0, act.dp(4))
        artist.setOnClickListener { Player.current?.let { act.goToArtist(it) } }
        controls.addView(artist, lpL(MATCH, WRAP))
        statusV.visibility = View.GONE
        statusV.setOnClickListener { act.sleepMenu() }
        controls.addView(statusV, lpL(MATCH, WRAP))

        val seekRow = LinearLayout(act).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(0, act.dp(4), 0, 0) }
        seek = bar(C.ACCENT).apply {
            minHeight = act.dp(6); maxHeight = act.dp(6)
            contentDescription = tr("Seek", "İlerleme çubuğu")
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(sb: SeekBar, p: Int, fromUser: Boolean) { if (fromUser) posV.text = Text.time(p.toLong()) }
                override fun onStartTrackingTouch(sb: SeekBar) { dragging = true; sb.parent?.requestDisallowInterceptTouchEvent(true) }
                override fun onStopTrackingTouch(sb: SeekBar) { dragging = false; Player.seekTo(sb.progress.toLong()) }
            })
        }
        seekRow.addView(posV); seekRow.addView(seek, lpL(0, WRAP, 3f)); seekRow.addView(durV)
        // volume: the media stream, like the hardware keys (no system panel); the speaker mutes / restores
        volIcon = act.icon(R.drawable.mus_ic_volume, 36, 9, C.DIM, tr("Mute", "Sesi kapat")) { setVolume(vol.toggleMute()); syncVolumeBar() }
        volBar = bar(C.TEXT).apply {
            max = vol.max
            contentDescription = tr("Volume", "Ses düzeyi")
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(sb: SeekBar, p: Int, fromUser: Boolean) { if (fromUser) setVolume(p) }
                override fun onStartTrackingTouch(sb: SeekBar) { sb.parent?.requestDisallowInterceptTouchEvent(true) }
                override fun onStopTrackingTouch(sb: SeekBar) {}
            })
        }
        seekRow.addView(volIcon, lpL(act.dp(36), act.dp(36)).apply { marginStart = act.dp(10) })
        seekRow.addView(volBar, lpL(0, WRAP, 1f))
        controls.addView(seekRow, lpL(MATCH, WRAP))

        // the one row of buttons: Add to playlist · Share   ⏮ ▶ ⏭   ⋮ · Full screen   (±10 s = double-tap the picture)
        val btnRow = LinearLayout(act).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(0, act.dp(10), 0, act.dp(2)) }
        fun gap(w: Int) = btnRow.addView(View(act), lpL(act.dp(w), 1))
        fun flex() = btnRow.addView(View(act), lpL(0, 1, 1f))
        btnRow.addView(sq(R.drawable.mus_ic_add_list, tr("Add to playlist", "Çalma listesine ekle")) { Player.current?.let { act.addToPlaylist(listOf(it)) } }, lpL(act.dp(46), act.dp(46))); gap(8)
        btnRow.addView(sq(R.drawable.mus_ic_share, tr("Share", "Paylaş")) { Player.current?.let { act.shareFile(it) } }, lpL(act.dp(46), act.dp(46)))
        flex()
        btnRow.addView(act.icon(R.drawable.mus_ic_prev, 44, 10, desc = tr("Previous", "Önceki")) { Player.prev() }); gap(4)
        playBtn = ImageView(act).apply {
            setImageResource(R.drawable.mus_ic_play); imageTintList = ColorStateList.valueOf(C.ACCENT)
            setPadding(act.dp(14), act.dp(12), act.dp(14), act.dp(12))
            background = ripple(act.outline(act.dpf(16), C.ACCENT))
            contentDescription = tr("Play/pause", "Oynat/duraklat")
            setOnClickListener { Player.toggle() }
            setOnLongClickListener { act.toggleStopAfterSong(); true } // hold: stop after this song
        }
        btnRow.addView(playBtn, lpL(act.dp(64), act.dp(54))); gap(4)
        btnRow.addView(act.icon(R.drawable.mus_ic_next, 44, 10, desc = tr("Next", "Sonraki")) { Player.next() })
        flex()
        btnRow.addView(sq(R.drawable.mus_ic_more_v, tr("More", "Diğer")) { moreSheet() }, lpL(act.dp(46), act.dp(46)))
        fsBtn = sq(R.drawable.mus_ic_fullscreen, tr("Full screen", "Tam ekran")) { setFullscreen(!fullscreen) }
        gap(8)
        btnRow.addView(fsBtn, lpL(act.dp(46), act.dp(46)))
        controls.addView(btnRow, lpL(MATCH, WRAP))
        col.addView(controls, lpL(MATCH, WRAP))
    }

    private fun bar(tint: Int) = SeekBar(act).apply {
        progressTintList = ColorStateList.valueOf(tint)
        thumbTintList = ColorStateList.valueOf(tint)
        progressBackgroundTintList = ColorStateList.valueOf(C.OUTLINE)
    }

    /** ⋮: what used to be buttons (queue, shuffle, repeat, speed, sleep) and the song's own menu. */
    private fun moreSheet() {
        val s = Player.current ?: return
        val q = Player.queue
        val sh = Sheet(act, C.ACCENT).header(s.title, s.shownArtist.ifBlank { null })
        sh.item(Ic.QUEUE, tr("Queue", "Sıra"), value = "${q.pos + 1} / ${q.size}", more = true) { act.openQueue() }
        sh.toggle(Ic.SHUFFLE, tr("Shuffle", "Karıştır"), q.shuffle) { Player.toggleShuffle() }
        sh.item(Ic.REFRESH, tr("Repeat", "Tekrarla"), value = when (q.repeat) {
            Repeat.OFF -> tr("Off", "Kapalı"); Repeat.ALL -> tr("All", "Tümü"); Repeat.ONE -> tr("This song", "Bu şarkı")
        }) { Player.cycleRepeat() }
        sh.item(Ic.SPEED, tr("Speed", "Hız"), value = Speeds.label(Player.speed), more = true) { act.speedMenu() }
        sh.item(Ic.SLEEP, tr("Sleep timer", "Uyku zamanlayıcısı"), value = if (Player.sleepAt > 0 || Player.sleepEndOfSong) sleepLine() else tr("Off", "Kapalı"), more = true) { act.sleepMenu() }
        sh.item(Ic.INFO, tr("Song options", "Şarkı seçenekleri"), sub = tr("Play next, playlists, go to album or artist, details, erase", "Sonra çal, listeler, albüme / sanatçıya git, ayrıntılar, sil"), more = true) { act.songMenu(s) }
        sh.show()
    }

    fun update() {
        val s = Player.current ?: return
        if (s.id != shownId) {
            shownId = s.id
            title.text = s.title
            art.bind(s.id, 720)
        }
        syncVideo(s)
        val q = Player.queue
        artist.text = listOf(s.shownArtist, s.album, "${q.pos + 1} / ${q.size}").filter { it.isNotBlank() }.joinToString("  ·  ")
        playBtn.setImageResource(if (Player.playing) R.drawable.mus_ic_pause else R.drawable.mus_ic_play)
        fsPlay.setImageResource(if (Player.playing) R.drawable.mus_ic_fs_pause else R.drawable.mus_ic_fs_play)
        if (fsBar.visibility == View.VISIBLE) kickFs() // paused: the overlay stays; playing again: hides in 3 s
        shuffleIc.tint(if (q.shuffle) C.ACCENT else C.LABEL)
        shuffleIc.contentDescription = if (q.shuffle) tr("Shuffle on", "Karıştırma açık") else tr("Shuffle off", "Karıştırma kapalı")
        repeatIc.tint(if (q.repeat != Repeat.OFF) C.ACCENT else C.LABEL)
        repeatIc.contentDescription = when (q.repeat) {
            Repeat.OFF -> tr("Repeat off", "Tekrar kapalı"); Repeat.ALL -> tr("Repeat all", "Tümünü tekrarla"); Repeat.ONE -> tr("Repeat this song", "Bu şarkıyı tekrarla")
        }
        repeatIc.setImageResource(if (q.repeat == Repeat.ONE) R.drawable.mus_ic_repeat_one else R.drawable.mus_ic_repeat)
        title.text = s.title + if (Favourites.contains(Store.playlists, s)) "  ★" else ""
        updateSleep()
    }

    private val hideHint = Runnable { seekHint.visibility = View.GONE }

    private fun flash(text: String, left: Boolean?) {
        seekHint.text = text
        (seekHint.layoutParams as LayoutParams).gravity = when (left) {
            true -> Gravity.CENTER_VERTICAL or Gravity.START; false -> Gravity.CENTER_VERTICAL or Gravity.END; null -> Gravity.CENTER
        }
        seekHint.requestLayout()
        seekHint.visibility = View.VISIBLE
        seekHint.bringToFront()
        removeCallbacks(hideHint); postDelayed(hideHint, 650)
    }

    private fun boost(on: Boolean) {
        if (on == boosted) return
        if (on) {
            if (!Player.playing) return
            boosted = true; boostFrom = Player.speed
            Player.setSpeed(2f)
            seekHint.text = "2×"; (seekHint.layoutParams as LayoutParams).gravity = Gravity.CENTER; seekHint.requestLayout()
            seekHint.visibility = View.VISIBLE; seekHint.bringToFront(); removeCallbacks(hideHint)
        } else {
            boosted = false
            Player.setSpeed(boostFrom)
            removeCallbacks(hideHint); post(hideHint)
        }
    }

    private fun brightnessBy(f: Float) {
        val w = act.window
        val lp = w.attributes
        val cur = if (lp.screenBrightness in 0f..1f) lp.screenBrightness else 0.5f
        lp.screenBrightness = (cur + f * 1.2f).coerceIn(0.01f, 1f)
        w.attributes = lp
        flash(tr("Brightness ", "Parlaklık ") + "${(lp.screenBrightness * 100).toInt()}%", null)
        removeCallbacks(hideHint)
    }

    private fun volumeBy(f: Float) {
        volAcc += f * vol.max * 1.2f
        val steps = volAcc.toInt()
        if (steps != 0) { volAcc -= steps; setVolume((vol.level + steps).coerceIn(0, vol.max)); syncVolumeBar() }
        flash(tr("Volume ", "Ses ") + "${vol.level}/${vol.max}", null)
        removeCallbacks(hideHint)
    }

    // --- volume (receiver only while this screen is shown and the app is in front) ---------------

    private var volReceiver: BroadcastReceiver? = null

    fun watchVolume(on: Boolean) {
        if (on && volReceiver == null) {
            val r = object : BroadcastReceiver() { override fun onReceive(c: Context, i: Intent) { syncVolume() } }
            val f = IntentFilter("android.media.VOLUME_CHANGED_ACTION")
            if (android.os.Build.VERSION.SDK_INT >= 33) act.registerReceiver(r, f, Context.RECEIVER_NOT_EXPORTED) else act.registerReceiver(r, f)
            volReceiver = r
            syncVolume()
        } else if (!on) volReceiver?.let { runCatching { act.unregisterReceiver(it) }; volReceiver = null }
    }

    private fun syncVolume() {
        vol.sync(audio.getStreamVolume(AudioManager.STREAM_MUSIC))
        syncVolumeBar()
    }

    private fun syncVolumeBar() {
        if (volBar.progress != vol.level) volBar.progress = vol.level
        if (fsVol.progress != vol.level) fsVol.progress = vol.level
        volIcon.setImageResource(if (vol.muted) R.drawable.mus_ic_volume_off else R.drawable.mus_ic_volume)
    }

    private fun setVolume(v: Int) {
        runCatching { audio.setStreamVolume(AudioManager.STREAM_MUSIC, vol.set(v), 0) } // no system volume panel
        volIcon.setImageResource(if (vol.muted) R.drawable.mus_ic_volume_off else R.drawable.mus_ic_volume)
    }

    // --- video ---------------------------------------------------------------------------------

    private fun videoWanted() = Store.prefs.getBoolean("video", true)

    private fun syncVideo(s: Song) {
        val on = videoWanted()
        modeSeg.visibility = if (s.isVideo) View.VISIBLE else View.GONE
        videoChip.tint(if (on) C.ACCENT else C.DIM)
        audioChip.tint(if (on) C.DIM else C.ACCENT)
        if (s.isVideo && on && act.started) {
            val pic = picture ?: PictureView(act).also {
                picture = it
                stage.addView(it, 0, lpF(MATCH, MATCH))
                art.visibility = View.INVISIBLE
            }
            pic.setVideoSize(s.videoW, s.videoH)
        } else dropVideo()
        pipBtn.visibility = if (picture != null && act.pipSupported) View.VISIBLE else View.GONE
        fsBtn.visibility = if (picture != null) View.VISIBLE else View.GONE
    }

    /** The picture is on screen (PiP and auto-enter need it). */
    val hasPicture get() = picture != null

    /** Where the picture is on screen (PiP's enter animation starts there). */
    fun pictureRect(): android.graphics.Rect? {
        val r = android.graphics.Rect()
        return picture?.takeIf { it.getGlobalVisibleRect(r) && !r.isEmpty }?.let { r }
    }

    /** In picture-in-picture only the picture is shown. */
    fun setPip(on: Boolean) {
        if (on == inPip) return
        inPip = on
        if (on) showFsControls(false)
        if (on || !fullscreen) layoutChrome(!on)
    }

    private fun layoutChrome(show: Boolean) {
        val v = if (show) View.VISIBLE else View.GONE
        topBar.visibility = v; controls.visibility = v
        stage.requestLayout()
    }

    /** Remove the picture: the surface goes away and the player keeps playing as audio (video decoder shut down). */
    fun dropVideo() {
        val pic = picture ?: return
        picture = null
        setFullscreen(false)
        Player.showVideo(null)
        stage.removeView(pic)
        art.visibility = View.VISIBLE
        fsBtn.visibility = View.GONE
    }

    /** Picture only, edge to edge, system bars hidden (swipe from the edge shows them). Its button or Back leaves it. */
    fun setFullscreen(on: Boolean) {
        if (on == fullscreen || (on && picture == null)) return
        fullscreen = on // (the Hub title and bar are already hidden while now playing is open)
        if (!on) showFsControls(false)
        if (!inPip) layoutChrome(!on)
        // a landscape video turns the screen to landscape (either way round, by the sensor) while fullscreen
        val s = Player.current
        val wide = s == null || s.videoW <= 0 || s.videoH <= 0 || s.videoW >= s.videoH
        act.requestedOrientation = if (on && wide) ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE else ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        act.window.insetsController?.let { c ->
            if (on) { c.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE; c.hide(WindowInsets.Type.systemBars()) }
            else c.show(WindowInsets.Type.systemBars())
        }
        if (!on) { val lp = act.window.attributes; if (lp.screenBrightness >= 0f) { lp.screenBrightness = -1f; act.window.attributes = lp } }
    }

    private fun sleepLine() = when {
        Player.sleepAt > 0 -> tr("Pausing in ", "Duraklatmaya kalan: ") + Text.time(Player.sleepAt - SystemClock.elapsedRealtime())
        Player.sleepEndOfSong -> tr("Pausing after this song", "Bu şarkıdan sonra duraklar")
        else -> ""
    }

    private fun updateSleep() {
        val line = sleepLine()
        sleepIc.visibility = if (line.isNotEmpty()) View.VISIBLE else View.GONE
        statusV.text = line
        statusV.visibility = if (line.isNotEmpty()) View.VISIBLE else View.GONE
    }

    /** The fullscreen overlay (only in fullscreen with a picture). */
    private fun showFsControls(show: Boolean) {
        val v = if (show && fullscreen && picture != null && !inPip) View.VISIBLE else View.GONE
        fsBar.visibility = v; fsPlay.visibility = v
        if (v == View.VISIBLE) {
            fsBar.bringToFront(); fsPlay.bringToFront()
            fsPlay.setImageResource(if (Player.playing) R.drawable.mus_ic_fs_pause else R.drawable.mus_ic_fs_play)
            syncVolume()
            tick(Player.position(), Player.duration())
            kickFs()
        } else removeCallbacks(hideFs)
    }

    /** The overlay hides 3 s after the last touch, only while playing (one delayed post). */
    private fun kickFs() {
        removeCallbacks(hideFs)
        if (fsBar.visibility == View.VISIBLE && Player.playing) postDelayed(hideFs, 3000)
    }

    fun tick(pos: Long, dur: Long) {
        val d = dur.coerceAtMost(Int.MAX_VALUE.toLong()).toInt().coerceAtLeast(0)
        if (seek.max != d) seek.max = d
        durV.text = Text.time(dur)
        if (!dragging) { seek.progress = pos.toInt(); posV.text = Text.time(pos) }
        if (fsBar.visibility == View.VISIBLE) {
            if (fsSeek.max != d) fsSeek.max = d
            fsDur.text = Text.time(dur)
            if (!dragging) { fsSeek.progress = pos.toInt(); fsPos.text = Text.time(pos) }
        }
        if (Player.sleepAt > 0) updateSleep()
    }
}

/** The play queue in play order: tap to jump, drag ≡ to reorder, ✕ to remove. */
@SuppressLint("ViewConstructor")
class QueueView(private val act: MainActivity) : LinearLayout(act) {
    private val list = ListView(act)
    private lateinit var dragger: MainActivity.Dragger
    private val adapter = act.newRowAdapter { dragger }
    private val info: TextView = act.text("", 13f, C.DIM)
    /** Queue play position of each row. */
    private var positions: List<Int> = emptyList()

    init {
        orientation = VERTICAL
        isClickable = true
        setBackgroundColor(C.PANEL)
        val top = LinearLayout(act).apply { orientation = HORIZONTAL; gravity = Gravity.CENTER_VERTICAL; setPadding(act.dp(6), act.dp(6), act.dp(12), act.dp(6)) }
        top.addView(act.icon(R.drawable.mus_ic_down, desc = tr("Close", "Kapat")) { act.closeOverlay(this) })
        val t = LinearLayout(act).apply { orientation = VERTICAL }
        t.addView(act.text(tr("Queue", "Sıra"), 20f, C.TEXT, bold = true)); t.addView(info)
        top.addView(t, lpL(0, WRAP, 1f))
        top.addView(act.pill(tr("Clear upcoming", "Sıradakileri temizle"), C.CARD) { Player.clearUpcoming() })
        addView(top, lpL(MATCH, WRAP))
        list.divider = null
        list.selector = android.graphics.drawable.ColorDrawable(0)
        list.adapter = adapter
        list.setOnItemClickListener { _, _, pos, _ -> (adapter.rows.getOrNull(pos) as? SongRow)?.let { Player.jump(it.index) } }
        list.setOnItemLongClickListener { _, _, pos, _ -> (adapter.rows.getOrNull(pos) as? SongRow)?.let { act.songMenu(it.song) }; true }
        addView(list, lpL(MATCH, 0, 1f))
        dragger = act.Dragger(list, { adapter.rows as MutableList<Row> }, { adapter.notifyDataSetChanged() }) { from, to ->
            // rows → queue play positions (a row may stand for a later position when an entry has no song to show)
            val f = positions.getOrNull(from); val t = positions.getOrNull(to)
            if (f != null && t != null) Player.moveInQueue(f, t)
        }
        refresh()
        list.setSelection(positions.indexOfFirst { it >= Player.queue.pos - 1 }.coerceAtLeast(0))
    }

    fun refresh() {
        val q = Player.queue
        // SongRow.index is the play position (jump / ✕ / the current-row mark use it). Opened files and a vanished song
        // still playing are in the queue too: they get their rows, so the rows after them don't point one place off.
        val pos = ArrayList<Int>(q.size)
        val songs = ArrayList<Song>(q.size)
        q.playOrder().forEachIndexed { i, id -> Player.songFor(id)?.let { songs += it; pos += i } }
        positions = pos
        val rows = songs.mapIndexed { i, s -> SongRow(s, songs, pos[i], SongRow.Mode.QUEUE) }
        adapter.rows = rows
        adapter.notifyDataSetChanged()
        val left = songs.filterIndexed { i, _ -> pos[i] > q.pos }.sumOf { it.durationMs }
        info.text = tr("${songs.size} songs · ${Text.time(left)} after this one", "${songs.size} şarkı · bundan sonra ${Text.time(left)}") +
            (if (q.shuffle) tr(" · shuffle", " · karışık") else "") +
            when (q.repeat) { Repeat.OFF -> ""; Repeat.ALL -> tr(" · repeat all", " · tümünü tekrarla"); Repeat.ONE -> tr(" · repeat one", " · birini tekrarla") }
    }
}

/** The video picture: a SurfaceView fitted to the video's aspect ratio. Exists only while it is on screen. */
@SuppressLint("ViewConstructor")
private class PictureView(act: MainActivity) : FrameLayout(act), SurfaceHolder.Callback {
    private val surface = SurfaceView(act)
    private var vw = 16
    private var vh = 9

    init {
        setBackgroundColor(C.BG)
        addView(surface)
        surface.holder.addCallback(this) // taps go to the art box (single = fullscreen, double = ∓10 s)
    }

    fun setVideoSize(w: Int, h: Int) {
        if (w <= 0 || h <= 0 || (w == vw && h == vh)) return
        vw = w; vh = h
        requestLayout()
    }

    override fun onMeasure(widthSpec: Int, heightSpec: Int) {
        val w = MeasureSpec.getSize(widthSpec)
        val h = MeasureSpec.getSize(heightSpec)
        setMeasuredDimension(w, h)
        var cw = w
        var ch = (w.toLong() * vh / vw).toInt()
        if (ch > h) { ch = h; cw = (h.toLong() * vw / vh).toInt() }
        surface.measure(MeasureSpec.makeMeasureSpec(cw, MeasureSpec.EXACTLY), MeasureSpec.makeMeasureSpec(ch, MeasureSpec.EXACTLY))
    }

    override fun onLayout(changed: Boolean, l: Int, t: Int, r: Int, b: Int) {
        val x = (width - surface.measuredWidth) / 2
        val y = (height - surface.measuredHeight) / 2
        surface.layout(x, y, x + surface.measuredWidth, y + surface.measuredHeight)
    }

    override fun surfaceCreated(holder: SurfaceHolder) = Player.showVideo(holder)
    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {}
    // Must detach before returning: the screen went off, the app left the screen or the picture was removed.
    override fun surfaceDestroyed(holder: SurfaceHolder) = Player.showVideo(null)
}
