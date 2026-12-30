package app.plain.maps

import android.annotation.SuppressLint
import android.app.Activity
import android.graphics.BitmapFactory
import android.graphics.SurfaceTexture
import android.media.MediaPlayer
import android.os.SystemClock
import android.view.Gravity
import android.view.Surface
import android.view.TextureView
import android.view.View
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.TextView
import app.plain.lang.tr
import kotlin.concurrent.thread

/** A camera's live picture, always without sound; its latest stills when it has no working stream. */
@SuppressLint("ViewConstructor")
class CamPlayer(private val a: Activity, private val cam: Cameras.Cam) : FrameLayout(a), TextureView.SurfaceTextureListener {
    private val video = TextureView(a)
    private val image = ImageView(a).apply { scaleType = ImageView.ScaleType.CENTER_CROP; visibility = View.GONE }
    private val words: TextView = a.text(tr("Connecting…", "Bağlanıyor…"), 13f, C.DIM).apply { gravity = Gravity.CENTER; setPadding(a.dp(16), 0, a.dp(16), 0) }
    private val tag: TextView = a.text("", 10.5f, 0xFFFFFFFF.toInt(), bold = true).apply { setPadding(a.dp(7), a.dp(2), a.dp(7), a.dp(2)); visibility = View.GONE }
    private var player: MediaPlayer? = null
    private var surface: Surface? = null
    private var at = 0
    private var round = 1
    private var since = 0L
    private var gone = false
    private var playing = false

    init {
        background = a.outline(a.dpf(10))
        clipToOutline = true
        addView(video, LayoutParams(MATCH, MATCH))
        addView(image, LayoutParams(MATCH, MATCH))
        addView(words, LayoutParams(MATCH, MATCH))
        addView(tag, LayoutParams(WRAP, WRAP, Gravity.TOP or Gravity.START).apply { setMargins(a.dp(8), a.dp(8), 0, 0) })
        video.surfaceTextureListener = this
    }

    override fun onMeasure(w: Int, h: Int) {
        val width = MeasureSpec.getSize(w)
        super.onMeasure(MeasureSpec.makeMeasureSpec(width, MeasureSpec.EXACTLY), MeasureSpec.makeMeasureSpec(width * 9 / 16, MeasureSpec.EXACTLY))
    }

    private val late = Runnable { if (!playing) broke() }
    private val again = Runnable { connect() }

    private fun connect() {
        halt()
        if (gone || image.visibility == View.VISIBLE) return
        val s = surface ?: return
        waiting()
        if (cam.streams.isEmpty()) { stills(); return }
        try {
            player = MediaPlayer().apply {
                setSurface(s)
                setVolume(0f, 0f)
                setOnPreparedListener { it.setVolume(0f, 0f); it.start() }
                setOnInfoListener { p, what, _ ->
                    if (what == MediaPlayer.MEDIA_INFO_VIDEO_RENDERING_START && p === player) { playing = true; since = SystemClock.elapsedRealtime(); words.visibility = View.GONE; mark(tr("LIVE", "CANLI"), 0xFFD3302F.toInt()) }
                    false
                }
                setOnErrorListener { p, _, _ -> post { if (p === player) broke() }; true }
                setOnCompletionListener { p -> post { if (p === player) broke() } }
                setDataSource(cam.streams[at])
                prepareAsync()
            }
            postDelayed(late, 14_000)
        } catch (_: Exception) { broke() }
    }

    /** This stream failed: the next one, all of them again after a moment, and at last the stills. */
    private fun broke() {
        val steady = playing && SystemClock.elapsedRealtime() - since >= 10_000
        halt()
        if (gone) return
        val next = if (steady) 0 to 1 else Cameras.following(at, round, cam.streams.size)
        if (next == null) { stills(); return }
        at = next.first; round = next.second
        if (at > 0) connect() else { waiting(); postDelayed(again, 2000) }
    }

    private fun waiting() {
        tag.visibility = View.GONE
        words.text = if (round == 1) tr("Connecting…", "Bağlanıyor…") else tr("Trying again…", "Tekrar deneniyor…") + " ($round/${Cameras.TRIES})"
        words.visibility = View.VISIBLE
        words.setOnClickListener(null); words.isClickable = false
    }

    private fun failed() {
        tag.visibility = View.GONE
        words.text = tr("The camera is not working. Try again later.\n\nTap to try now", "Kamera çalışmıyor. Sonra tekrar deneyin.\n\nŞimdi denemek için dokunun")
        words.visibility = View.VISIBLE
        words.setOnClickListener { at = 0; round = 1; connect() }
    }

    private fun halt() { removeCallbacks(late); removeCallbacks(again); playing = false; drop() }

    private fun mark(s: String, color: Int) { tag.text = s; tag.background = roundRect(color, a.dpf(5)); tag.visibility = View.VISIBLE }

    private fun stills() {
        thread(isDaemon = true, name = "cam-stills") {
            val l = Cameras.stills(cam).mapNotNull { BitmapFactory.decodeByteArray(it, 0, it.size) }
            a.runOnUiThread {
                if (gone) return@runOnUiThread
                if (l.isEmpty()) { failed(); return@runOnUiThread }
                words.visibility = View.GONE; image.visibility = View.VISIBLE
                mark(tr("PICTURES", "FOTOĞRAF"), 0xCC000000.toInt())
                var i = 0
                fun next() { if (gone) return; image.setImageBitmap(l[i++ % l.size]); postDelayed({ next() }, 900) }
                next()
            }
        }
    }

    private fun drop() {
        val p = player ?: return
        player = null
        // closing a connection may take a moment
        thread(isDaemon = true) { try { p.release() } catch (_: Exception) {} }
    }

    fun stop() { gone = true; halt(); surface?.release(); surface = null }

    override fun onDetachedFromWindow() { stop(); super.onDetachedFromWindow() }
    override fun onSurfaceTextureAvailable(t: SurfaceTexture, w: Int, h: Int) { surface = Surface(t); connect() }
    override fun onSurfaceTextureSizeChanged(t: SurfaceTexture, w: Int, h: Int) {}
    override fun onSurfaceTextureDestroyed(t: SurfaceTexture): Boolean { halt(); surface = null; return true }
    override fun onSurfaceTextureUpdated(t: SurfaceTexture) {}
}
