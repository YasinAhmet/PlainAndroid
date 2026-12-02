package app.plain.media

import android.content.Context
import android.media.MediaExtractor
import android.media.MediaFormat
import android.net.Uri

/**
 * A video's key-frame index, read with MediaExtractor (no decoding). A ±10 s glide shows the key frames it passes:
 * a seek to exactly a key frame is instant, and one between the start and the target never lands behind the start
 * (a "closest key frame" seek to an arbitrary time can, and the picture jumps back and forth).
 *
 * Opening reads the file's header (the slow part, a few hundred ms on a slow phone), so a player opens one per video
 * in the background when it starts playing, and each glide's lookup is then a few index reads.
 */
class KeyFrames private constructor(private val ex: MediaExtractor) {
    @Volatile private var closed = false

    /**
     * Every key frame (ms, ascending) once [scanAll] has read them: then [between] answers from memory, at once and
     * on any thread, so taps in a row don't wait for a lookup. Null until then.
     */
    @Volatile var table: LongArray? = null
        private set

    /** Reads every key frame of the video (off the main thread, once, right after [open]). */
    fun scanAll(max: Int = 100_000) {
        val out = synchronized(this) {
            if (closed) return
            val l = ArrayList<Long>()
            try {
                var t = 0L
                while (l.size < max && !closed) {
                    ex.seekTo(t * 1000, MediaExtractor.SEEK_TO_NEXT_SYNC)
                    val us = ex.sampleTime
                    if (us < 0) break
                    val ms = us / 1000
                    if (l.isEmpty() || ms > l.last()) l += ms
                    t = if (ms >= t) ms + 1 else t + 250
                }
            } catch (_: Exception) { return }
            l
        }
        table = out.toLongArray()
    }

    /**
     * The key frames strictly between [from] and [to] (ms), in the order a glide passes them (descending when going
     * back). Empty when the index can't be read. Blocking: call it off the main thread.
     */
    fun between(from: Long, to: Long, max: Int = 60): List<Long> {
        val lo = minOf(from, to); val hi = maxOf(from, to)
        table?.let { tb ->
            val l = tb.filter { it > lo && it < hi }.take(max)
            return if (to < from) l.reversed() else l
        }
        return synchronized(this) { scan(from, to, lo, hi, max) }
    }

    private fun scan(from: Long, to: Long, lo: Long, hi: Long, max: Int): List<Long> {
        if (closed) return emptyList()
        val out = ArrayList<Long>()
        try {
            var t = lo + 1
            while (out.size < max && t < hi && !closed) {
                ex.seekTo(t * 1000, MediaExtractor.SEEK_TO_NEXT_SYNC)
                val us = ex.sampleTime
                if (us < 0) break
                val ms = us / 1000
                if (ms >= hi) break
                if (ms > lo && (out.isEmpty() || ms > out.last())) out += ms
                // some extractors answer NEXT_SYNC with the previous one: step on instead of asking again
                t = if (ms >= t) ms + 1 else t + 250
            }
        } catch (_: Exception) {
            return emptyList()
        }
        return if (to < from) out.reversed() else out
    }

    /** Done with this video. Released on a background thread: a lookup may still be waiting for data. */
    fun close() {
        closed = true
        Thread({ synchronized(this) { runCatching { ex.release() } } }, "keyframes-close").start()
    }

    companion object {
        /** The video track's index of [uri], or null (no video track, or unreadable). Blocking: off the main thread. */
        fun open(ctx: Context, uri: Uri): KeyFrames? {
            val ex = MediaExtractor()
            return try {
                ex.setDataSource(ctx, uri, null)
                val track = (0 until ex.trackCount).firstOrNull {
                    ex.getTrackFormat(it).getString(MediaFormat.KEY_MIME)?.startsWith("video/") == true
                }
                if (track == null) { ex.release(); null } else { ex.selectTrack(track); KeyFrames(ex) }
            } catch (_: Exception) {
                runCatching { ex.release() }; null
            }
        }
    }
}
