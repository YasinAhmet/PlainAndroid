package app.plain.maps

import android.annotation.SuppressLint
import android.app.Activity
import android.graphics.BitmapFactory
import android.graphics.SurfaceTexture
import android.media.MediaPlayer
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

    private val late = Runnable { if (!playing && !gone) { at++; connect() } }

    private fun connect() {
        removeCallbacks(late)
        drop()
        if (gone) return
        val s = surface ?: return
        if (at >= cam.streams.size) { stills(); return }
        try {
            player = MediaPlayer().apply {
                setSurface(s)
                setVolume(0f, 0f)
                setOnPreparedListener { it.setVolume(0f, 0f); it.start() }
                setOnInfoListener { p, what, _ ->
                    if (what == MediaPlayer.MEDIA_INFO_VIDEO_RENDERING_START && p === player) { playing = true; words.visibility = View.GONE; mark(tr("LIVE", "CANLI"), 0xFFD3302F.toInt()) }
                    false
                }
                setOnErrorListener { p, _, _ -> if (p === player) { playing = false; at++; post { connect() } }; true }
                setOnCompletionListener { p -> if (p === player) { playing = false; at++; post { connect() } } }
                setDataSource(cam.streams[at])
                prepareAsync()
            }
            postDelayed(late, 14_000)
        } catch (_: Exception) { at++; post { connect() } }
    }

    private fun mark(s: String, color: Int) { tag.text = s; tag.background = roundRect(color, a.dpf(5)); tag.visibility = View.VISIBLE }

    private fun stills() {
        thread(isDaemon = true, name = "cam-stills") {
            val l = Cameras.stills(cam).mapNotNull { BitmapFactory.decodeByteArray(it, 0, it.size) }
            a.runOnUiThread {
                if (gone) return@runOnUiThread
                if (l.isEmpty()) { words.text = tr("İBB is not sending a picture from this camera right now.", "İBB şu anda bu kameradan görüntü vermiyor."); words.visibility = View.VISIBLE; return@runOnUiThread }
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

    fun stop() { gone = true; removeCallbacks(late); drop(); surface?.release(); surface = null }

    override fun onDetachedFromWindow() { stop(); super.onDetachedFromWindow() }
    override fun onSurfaceTextureAvailable(t: SurfaceTexture, w: Int, h: Int) { surface = Surface(t); connect() }
    override fun onSurfaceTextureSizeChanged(t: SurfaceTexture, w: Int, h: Int) {}
    override fun onSurfaceTextureDestroyed(t: SurfaceTexture): Boolean { drop(); return true }
    override fun onSurfaceTextureUpdated(t: SurfaceTexture) {}
}
