package app.plain.download

import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.io.OutputStream
import java.io.RandomAccessFile
import java.nio.ByteBuffer
import java.nio.channels.FileChannel

/**
 * 3.22: YouTube's DASH parts (fragmented MP4: moov with empty tables, then sidx + moof/mdat pairs) -> one regular MP4,
 * at the speed of a file copy.
 *
 * [Mux] (MediaExtractor -> MediaMuxer) hands every sample through the platform one at a time, then the result is
 * copied once more into MediaStore: a long video took minutes ("Converting 37 % · about 1:10 left") before it could
 * be played. Here only the boxes are read: each part's `moof`/`trun` give the samples' sizes, durations, key frames
 * and composition offsets, which become the regular tables (stts, ctts, stss, stsz, stsc, co64) of a new `moov`
 * placed first (fast start); the sample data itself is copied as-is, in ≈1 s chunks interleaved by time, straight
 * into the output stream in one sequential pass (no seeks: fine for a MediaStore descriptor). The codec setup
 * (`stsd`: avcC / av1C / esds), handler, language and rotation matrix are copied from the parts unchanged.
 *
 * Anything it doesn't expect (no fragments, several sample descriptions, encrypted or unknown layouts) throws
 * [Unsupported] before a byte is written: the caller falls back to [Mux].
 */
object FastMux {
    class Unsupported(msg: String) : IOException(msg)

    /** [handler]: "vide" or "soun", the track taken from [file]. */
    class Input(val file: File, val handler: String)

    fun merge(video: File, audio: File, out: OutputStream, cancelled: () -> Boolean = { false }, progress: (Float) -> Unit = {}) =
        write(listOf(Input(video, "vide"), Input(audio, "soun")), out, cancelled, progress)

    fun audio(src: File, out: OutputStream, cancelled: () -> Boolean = { false }, progress: (Float) -> Unit = {}) =
        write(listOf(Input(src, "soun")), out, cancelled, progress)

    /** Parse first (throws [Unsupported] with nothing written), then write. Returns the bytes written. */
    fun write(inputs: List<Input>, out: OutputStream, cancelled: () -> Boolean = { false }, progress: (Float) -> Unit = {}): Long {
        val tracks = inputs.map { parse(it) }
        val chs = ArrayList<RandomAccessFile>()
        try {
            for (t in tracks) chs += RandomAccessFile(t.file, "r")
            return emit(tracks, chs.map { it.channel }, out, cancelled, progress)
        } finally {
            chs.forEach { try { it.close() } catch (_: Exception) {} }
        }
    }

    // -----------------------------------------------------------------------------------------------------------
    // growable primitive lists (a 2-hour video has ~200k video and ~300k audio samples)

    internal class Ints { var a = IntArray(1024); var n = 0
        fun add(v: Int) { if (n == a.size) a = a.copyOf(n * 2); a[n++] = v }
        operator fun get(i: Int) = a[i]
        operator fun set(i: Int, v: Int) { a[i] = v }
    }
    internal class Longs { var a = LongArray(256); var n = 0
        fun add(v: Long) { if (n == a.size) a = a.copyOf(n * 2); a[n++] = v }
        operator fun get(i: Int) = a[i]
    }

    internal class Edit(val segDur: Long, val mediaTime: Long, val rate: Int)

    internal class Track(val file: File, val handler: String) {
        var trackId = 0
        var movieTs = 1000L
        var ts = 0L
        var language = 0x55C4 // "und"
        var matrix: ByteArray? = null
        var width = 0
        var height = 0
        var hdlr: ByteArray? = null
        var mhd: ByteArray? = null
        var stsd: ByteArray? = null
        var edits: List<Edit>? = null
        // trex defaults
        var dDur = 0; var dSize = 0; var dFlags = 0
        // samples
        val sizes = Ints(); val durs = Ints(); val cts = Ints(); val nonSync = Ints() // 1-based numbers of non-key samples
        var anyCts = false; var negCts = false
        var dts = 0L // running decode time
        // chunks: input offset, byte length, first sample, sample count, start decode time
        val cOff = Longs(); val cLen = Longs(); val cFirst = Ints(); val cCount = Ints(); val cTime = Longs()
        val sampleCount get() = sizes.n
        val video get() = handler == "vide"
    }

    // -----------------------------------------------------------------------------------------------------------
    // reading

    private fun u32(b: ByteArray, o: Int) = ((b[o].toInt() and 0xFF) shl 24) or ((b[o + 1].toInt() and 0xFF) shl 16) or ((b[o + 2].toInt() and 0xFF) shl 8) or (b[o + 3].toInt() and 0xFF)
    private fun u32L(b: ByteArray, o: Int) = u32(b, o).toLong() and 0xFFFFFFFFL
    private fun u64(b: ByteArray, o: Int) = (u32L(b, o) shl 32) or u32L(b, o + 4)
    private fun u16(b: ByteArray, o: Int) = ((b[o].toInt() and 0xFF) shl 8) or (b[o + 1].toInt() and 0xFF)

    private fun readAt(ch: FileChannel, pos: Long, n: Int): ByteArray {
        val buf = ByteBuffer.allocate(n)
        var p = pos
        while (buf.hasRemaining()) { val r = ch.read(buf, p); if (r < 0) throw IOException("Unexpected end of file"); p += r }
        return buf.array()
    }

    /** Child boxes of b[from, to): (type, start of box, start of payload, end). */
    private fun children(b: ByteArray, from: Int, to: Int): List<Triple<String, Int, Int>> {
        val out = ArrayList<Triple<String, Int, Int>>()
        var p = from
        while (p + 8 <= to) {
            var size = u32L(b, p)
            val type = String(b, p + 4, 4, Charsets.ISO_8859_1)
            var head = 8
            if (size == 1L) { if (p + 16 > to) break; size = u64(b, p + 8); head = 16 }
            if (size == 0L) size = (to - p).toLong()
            if (size < head || p + size > to) throw Unsupported("Bad box $type")
            out += Triple(type, p + head, (p + size).toInt())
            p += size.toInt()
        }
        return out
    }

    private fun child(b: ByteArray, from: Int, to: Int, type: String) = children(b, from, to).firstOrNull { it.first == type }

    private fun raw(b: ByteArray, payload: Int, end: Int): ByteArray {
        // the whole box (header + payload); headers here are always 8 bytes (small boxes)
        return b.copyOfRange(payload - 8, end)
    }

    internal fun parse(inp: Input): Track {
        val t = Track(inp.file, inp.handler)
        RandomAccessFile(inp.file, "r").use { raf ->
            val ch = raf.channel
            val end = ch.size()
            if (end < 8) throw Unsupported("Empty file")
            var haveMoov = false
            var p = 0L
            while (p + 8 <= end) {
                val h = readAt(ch, p, 16.coerceAtMost((end - p).toInt()))
                var size = u32L(h, 0)
                val type = String(h, 4, 4, Charsets.ISO_8859_1)
                var head = 8
                if (size == 1L) { if (h.size < 16) throw Unsupported("Bad box"); size = u64(h, 8); head = 16 }
                if (size == 0L) size = end - p
                if (size < head || p + size > end) {
                    // a box cut short at the very end (an mdat with a wrong size): not ours to guess
                    throw Unsupported("Truncated $type box")
                }
                when (type) {
                    "moov" -> {
                        if (size > (64 shl 20)) throw Unsupported("moov too big")
                        val b = readAt(ch, p + head, (size - head).toInt())
                        readMoov(t, b)
                        haveMoov = true
                    }
                    "moof" -> {
                        if (!haveMoov) throw Unsupported("moof before moov")
                        if (size > (64 shl 20)) throw Unsupported("moof too big")
                        val b = readAt(ch, p + head, (size - head).toInt())
                        readMoof(t, b, p, end)
                    }
                    "ftyp", "styp", "sidx", "ssix", "mdat", "free", "skip", "emsg", "prft", "uuid", "mfra", "meta", "udta", "pdin" -> {}
                    else -> {}
                }
                p += size
            }
            if (!haveMoov) throw Unsupported("No moov")
        }
        if (t.sampleCount == 0) throw Unsupported("No fragments")
        return t
    }

    private fun readMoov(t: Track, b: ByteArray) {
        val top = children(b, 0, b.size)
        top.firstOrNull { it.first == "mvhd" }?.let { (_, s, _) -> t.movieTs = if (b[s].toInt() == 1) u32L(b, s + 20) else u32L(b, s + 12) }
        var found = false
        for ((type, s, e) in top) {
            if (type != "trak") continue
            val mdia = child(b, s, e, "mdia") ?: continue
            val hd = child(b, mdia.second, mdia.third, "hdlr") ?: continue
            if (String(b, hd.second + 8, 4, Charsets.ISO_8859_1) != t.handler) continue
            if (found) throw Unsupported("Two ${t.handler} tracks")
            found = true
            t.hdlr = raw(b, hd.second, hd.third)
            val tkhd = child(b, s, e, "tkhd") ?: throw Unsupported("No tkhd")
            val v1 = b[tkhd.second].toInt() == 1
            t.trackId = u32(b, tkhd.second + if (v1) 20 else 12)
            // after version/flags, times, id, reserved, duration, reserved[2], layer, group, volume, reserved: matrix, w, h
            val m = tkhd.second + (if (v1) 4 + 8 + 8 + 4 + 4 + 8 else 4 + 4 + 4 + 4 + 4 + 4) + 8 + 2 + 2 + 2 + 2
            if (m + 36 + 8 <= tkhd.third) {
                t.matrix = b.copyOfRange(m, m + 36)
                t.width = u32(b, m + 36); t.height = u32(b, m + 40)
            }
            child(b, s, e, "edts")?.let { ed -> child(b, ed.second, ed.third, "elst")?.let { el -> t.edits = readElst(b, el.second) } }
            val mdhd = child(b, mdia.second, mdia.third, "mdhd") ?: throw Unsupported("No mdhd")
            val mv1 = b[mdhd.second].toInt() == 1
            t.ts = if (mv1) u32L(b, mdhd.second + 20) else u32L(b, mdhd.second + 12)
            t.language = u16(b, mdhd.second + if (mv1) 32 else 20)
            if (t.ts <= 0) throw Unsupported("No timescale")
            val minf = child(b, mdia.second, mdia.third, "minf") ?: throw Unsupported("No minf")
            (child(b, minf.second, minf.third, "vmhd") ?: child(b, minf.second, minf.third, "smhd"))?.let { t.mhd = raw(b, it.second, it.third) }
            val stbl = child(b, minf.second, minf.third, "stbl") ?: throw Unsupported("No stbl")
            val stsd = child(b, stbl.second, stbl.third, "stsd") ?: throw Unsupported("No stsd")
            if (u32(b, stsd.second + 4) != 1) throw Unsupported("Several sample descriptions")
            val entry = String(b, stsd.second + 12, 4, Charsets.ISO_8859_1)
            if (entry == "encv" || entry == "enca") throw Unsupported("Encrypted")
            t.stsd = raw(b, stsd.second, stsd.third)
            // a regular (non-fragmented) file has its samples here: not this path
            child(b, stbl.second, stbl.third, "stsz")?.let { if (u32(b, it.second + 8) != 0) throw Unsupported("Not fragmented") }
            child(b, stbl.second, stbl.third, "stz2")?.let { if (u32(b, it.second + 8) != 0) throw Unsupported("Not fragmented") }
        }
        if (!found) throw Unsupported("No ${t.handler} track")
        val mvex = top.firstOrNull { it.first == "mvex" } ?: throw Unsupported("No mvex")
        for ((type, s, _) in children(b, mvex.second, mvex.third)) {
            if (type != "trex" || u32(b, s + 4) != t.trackId) continue
            t.dDur = u32(b, s + 12); t.dSize = u32(b, s + 16); t.dFlags = u32(b, s + 20)
        }
    }

    private fun readElst(b: ByteArray, s: Int): List<Edit> {
        val v1 = b[s].toInt() == 1
        val n = u32(b, s + 4)
        val out = ArrayList<Edit>()
        var p = s + 8
        repeat(n.coerceAtMost(16)) {
            if (v1) { out += Edit(u64(b, p), u64(b, p + 8), u32(b, p + 16)); p += 20 }
            else { out += Edit(u32L(b, p), u32(b, p + 4).toLong(), u32(b, p + 8)); p += 12 }
        }
        return out
    }

    private const val CHUNK_SEC = 1L // output chunks of about a second each, interleaved by time

    private fun readMoof(t: Track, b: ByteArray, moofStart: Long, fileEnd: Long) {
        var trafs = 0
        for ((type, s, e) in children(b, 0, b.size)) {
            if (type != "traf") continue
            trafs++
            val tfhd = child(b, s, e, "tfhd") ?: throw Unsupported("No tfhd")
            val fl = u32(b, tfhd.second) and 0xFFFFFF
            if (u32(b, tfhd.second + 4) != t.trackId) continue
            var q = tfhd.second + 8
            var base = moofStart
            if (fl and 0x01 != 0) { base = u64(b, q); q += 8 }
            else if (fl and 0x020000 == 0 && trafs > 1) throw Unsupported("Implicit traf base")
            if (fl and 0x02 != 0) { if (u32(b, q) != 1) throw Unsupported("Sample description ${u32(b, q)}"); q += 4 }
            var dDur = t.dDur; var dSize = t.dSize; var dFlags = t.dFlags
            if (fl and 0x08 != 0) { dDur = u32(b, q); q += 4 }
            if (fl and 0x10 != 0) { dSize = u32(b, q); q += 4 }
            if (fl and 0x20 != 0) { dFlags = u32(b, q); q += 4 }
            val kids = children(b, s, e)
            kids.firstOrNull { it.first == "tfdt" }?.let { (_, d, _) ->
                val bmdt = if (b[d].toInt() == 1) u64(b, d + 4) else u32L(b, d + 4)
                // a gap before this fragment: the last sample lasts until it (keeps the tracks in sync)
                if (bmdt > t.dts && t.sampleCount > 0) {
                    val gap = bmdt - t.dts
                    val last = t.sampleCount - 1
                    if (gap + t.durs[last] < Int.MAX_VALUE) { t.durs[last] = (t.durs[last] + gap).toInt(); t.dts = bmdt }
                }
            }
            var dataPos = base
            for ((kt, r, _) in kids) {
                if (kt != "trun") continue
                val ver = b[r].toInt() and 0xFF
                val tf = u32(b, r) and 0xFFFFFF
                val n = u32(b, r + 4)
                var o = r + 8
                if (tf and 0x01 != 0) { dataPos = base + u32(b, o); o += 4 }
                var first = -1
                if (tf and 0x04 != 0) { first = u32(b, o); o += 4 }
                var chunkStart = dataPos
                var chunkLen = 0L
                var chunkFirst = t.sampleCount
                var chunkTime = t.dts
                for (i in 0 until n) {
                    val dur = if (tf and 0x100 != 0) u32(b, o).also { o += 4 } else dDur
                    val size = if (tf and 0x200 != 0) u32(b, o).also { o += 4 } else dSize
                    val flags = if (tf and 0x400 != 0) u32(b, o).also { o += 4 } else if (i == 0 && first >= 0) first else dFlags
                    val c = if (tf and 0x800 != 0) u32(b, o).also { o += 4 } else 0
                    if (size < 0 || dur < 0) throw Unsupported("Bad sample")
                    // a new output chunk every ~second of media
                    if (chunkLen > 0 && t.dts - chunkTime >= CHUNK_SEC * t.ts) {
                        addChunk(t, chunkStart, chunkLen, chunkFirst, t.sampleCount - chunkFirst, chunkTime)
                        chunkStart = dataPos; chunkLen = 0; chunkFirst = t.sampleCount; chunkTime = t.dts
                    }
                    t.sizes.add(size); t.durs.add(dur)
                    val cv = if (ver == 0) c.toLong().and(0xFFFFFFFFL).coerceAtMost(Int.MAX_VALUE.toLong()).toInt() else c
                    t.cts.add(cv)
                    if (cv != 0) t.anyCts = true
                    if (cv < 0) t.negCts = true
                    if (t.video && flags and 0x00010000 != 0) t.nonSync.add(t.sampleCount)
                    dataPos += size; chunkLen += size; t.dts += dur
                }
                if (o > b.size) throw Unsupported("Short trun")
                if (chunkLen > 0) addChunk(t, chunkStart, chunkLen, chunkFirst, t.sampleCount - chunkFirst, chunkTime)
                if (dataPos > fileEnd) throw Unsupported("Sample data past the end of the file")
            }
        }
    }

    private fun addChunk(t: Track, off: Long, len: Long, first: Int, count: Int, time: Long) {
        if (count <= 0) return
        t.cOff.add(off); t.cLen.add(len); t.cFirst.add(first); t.cCount.add(count); t.cTime.add(time)
    }

    // -----------------------------------------------------------------------------------------------------------
    // writing

    private class W : ByteArrayOutputStream() {
        fun u8(v: Int) = write(v)
        fun u16(v: Int) { write(v ushr 8); write(v) }
        fun u32(v: Int) { write(v ushr 24); write(v ushr 16); write(v ushr 8); write(v) }
        fun u32(v: Long) = u32(v.toInt())
        fun u64(v: Long) { u32((v ushr 32).toInt()); u32(v.toInt()) }
        fun str(s: String) = write(s.toByteArray(Charsets.ISO_8859_1))
        fun bytes(b: ByteArray) = write(b, 0, b.size)
        fun zeros(n: Int) = repeat(n) { write(0) }
        fun box(type: String, body: W.() -> Unit) {
            val inner = W().apply(body)
            u32(inner.size() + 8); str(type); inner.writeTo(this)
        }
        fun full(type: String, version: Int, flags: Int, body: W.() -> Unit) = box(type) { u32((version shl 24) or flags); body() }
    }

    private const val MOVIE_TS = 1000L

    private val IDENTITY = W().apply { u32(0x00010000); u32(0); u32(0); u32(0); u32(0x00010000); u32(0); u32(0); u32(0); u32(0x40000000) }.toByteArray()

    /** Output order: every track's chunks merged by start time (seconds). Returns (track index, chunk index) pairs. */
    private fun order(tracks: List<Track>): List<IntArray> {
        val idx = IntArray(tracks.size)
        val out = ArrayList<IntArray>()
        while (true) {
            var best = -1
            var bestT = 0.0
            for ((i, t) in tracks.withIndex()) {
                if (idx[i] >= t.cOff.n) continue
                val time = t.cTime[idx[i]].toDouble() / t.ts
                if (best < 0 || time < bestT) { best = i; bestT = time }
            }
            if (best < 0) break
            out += intArrayOf(best, idx[best]++)
        }
        return out
    }

    private fun emit(tracks: List<Track>, chs: List<FileChannel>, out: OutputStream, cancelled: () -> Boolean, progress: (Float) -> Unit): Long {
        val ord = order(tracks)
        // offsets inside mdat's payload, per track per chunk
        val rel = tracks.map { LongArray(it.cOff.n) }
        var payload = 0L
        for ((ti, ci) in ord.map { it[0] to it[1] }) { rel[ti][ci] = payload; payload += tracks[ti].cLen[ci] }

        val ftyp = W().apply {
            box("ftyp") {
                str("isom"); u32(0x200)
                str("isom"); str("iso2"); str("mp41")
                if (tracks.any { it.video }) str(if (tracks.first { it.video }.stsd!!.let { String(it, 20, 4, Charsets.ISO_8859_1) } == "av01") "av01" else "avc1")
            }
        }.toByteArray()
        // moov's size doesn't depend on the offsets (co64 entries are 8 bytes each): build once to measure, then for real
        val probe = moov(tracks, rel, 0L)
        val dataStart = ftyp.size + probe.size + 16L
        val moov = moov(tracks, rel, dataStart)
        if (moov.size != probe.size) throw IOException("moov size changed")

        out.write(ftyp)
        out.write(moov)
        val mh = W().apply { u32(1); str("mdat"); u64(payload + 16) }.toByteArray()
        out.write(mh)
        val buf = ByteBuffer.allocate(1 shl 20)
        var done = 0L
        var lastP = 0L
        for (o in ord) {
            val t = tracks[o[0]]
            val ch = chs[o[0]]
            var p = t.cOff[o[1]]
            val end = p + t.cLen[o[1]]
            while (p < end) {
                buf.clear(); buf.limit(minOf(buf.capacity().toLong(), end - p).toInt())
                val r = ch.read(buf, p)
                if (r <= 0) throw IOException("Unexpected end of ${t.file.name}")
                out.write(buf.array(), 0, r)
                p += r; done += r
            }
            if (done - lastP >= (8 shl 20)) {
                lastP = done
                if (cancelled()) throw Cancelled()
                progress((done.toDouble() / payload.coerceAtLeast(1)).toFloat().coerceIn(0f, 1f))
            }
        }
        out.flush()
        progress(1f)
        return ftyp.size + moov.size + 16L + payload
    }

    private fun mediaDur(t: Track): Long { var d = 0L; for (i in 0 until t.durs.n) d += t.durs[i].toLong() and 0xFFFFFFFFL; return d }

    private fun moov(tracks: List<Track>, rel: List<LongArray>, dataStart: Long): ByteArray {
        val durs = tracks.map { mediaDur(it) }
        val movieDurs = tracks.mapIndexed { i, t -> durs[i] * MOVIE_TS / t.ts }
        val movieDur = movieDurs.maxOrNull() ?: 0L
        return W().apply {
            box("moov") {
                val v1 = movieDur > 0xFFFFFFFFL
                full("mvhd", if (v1) 1 else 0, 0) {
                    if (v1) { u64(0); u64(0); u32(MOVIE_TS); u64(movieDur) } else { u32(0); u32(0); u32(MOVIE_TS); u32(movieDur) }
                    u32(0x00010000); u16(0x0100); zeros(10); bytes(IDENTITY); zeros(24); u32(tracks.size + 1)
                }
                for ((i, t) in tracks.withIndex()) trak(this, t, i + 1, durs[i], movieDurs[i], rel[i], dataStart)
            }
        }.toByteArray()
    }

    private fun trak(w: W, t: Track, id: Int, dur: Long, movieDur: Long, rel: LongArray, dataStart: Long) = w.box("trak") {
        val v1 = movieDur > 0xFFFFFFFFL
        full("tkhd", if (v1) 1 else 0, 0x000003) {
            if (v1) { u64(0); u64(0); u32(id); u32(0); u64(movieDur) } else { u32(0); u32(0); u32(id); u32(0); u32(movieDur) }
            zeros(8); u16(0); u16(0); u16(if (t.video) 0 else 0x0100); u16(0)
            bytes(t.matrix ?: IDENTITY)
            u32(if (t.video) t.width else 0); u32(if (t.video) t.height else 0)
        }
        t.edits?.takeIf { it.isNotEmpty() }?.let { edits ->
            box("edts") {
                val conv = edits.map { e ->
                    val segMs = if (e.segDur > 0) e.segDur * MOVIE_TS / t.movieTs
                        else (movieDur - (if (e.mediaTime > 0) e.mediaTime * MOVIE_TS / t.ts else 0L)).coerceAtLeast(0L) // "rest of the track"
                    Edit(segMs, e.mediaTime, e.rate)
                }
                val ev1 = conv.any { it.segDur > 0xFFFFFFFFL || it.mediaTime > Int.MAX_VALUE }
                full("elst", if (ev1) 1 else 0, 0) {
                    u32(conv.size)
                    for (e in conv) if (ev1) { u64(e.segDur); u64(e.mediaTime); u32(e.rate) } else { u32(e.segDur); u32(e.mediaTime.toInt()); u32(e.rate) }
                }
            }
        }
        box("mdia") {
            val mv1 = dur > 0xFFFFFFFFL
            full("mdhd", if (mv1) 1 else 0, 0) {
                if (mv1) { u64(0); u64(0); u32(t.ts); u64(dur) } else { u32(0); u32(0); u32(t.ts); u32(dur) }
                u16(t.language); u16(0)
            }
            bytes(t.hdlr!!)
            box("minf") {
                t.mhd?.let { bytes(it) } ?: if (t.video) full("vmhd", 0, 1) { zeros(8) } else full("smhd", 0, 0) { zeros(4) }
                box("dinf") { full("dref", 0, 0) { u32(1); full("url ", 0, 1) {} } }
                box("stbl") {
                    bytes(t.stsd!!)
                    stts(this, t)
                    if (t.anyCts) ctts(this, t)
                    if (t.video && t.nonSync.n > 0) stss(this, t)
                    stsc(this, t)
                    stsz(this, t)
                    full("co64", 0, 0) { u32(rel.size); for (r in rel) u64(dataStart + r) }
                }
            }
        }
    }

    /** Run-length (count, value) pairs of [v] over [n] items. */
    private inline fun runs(n: Int, v: (Int) -> Int, emit: (Int, Int) -> Unit) {
        var i = 0
        while (i < n) {
            val x = v(i)
            var j = i + 1
            while (j < n && v(j) == x) j++
            emit(j - i, x)
            i = j
        }
    }

    private fun countRuns(n: Int, v: (Int) -> Int): Int { var c = 0; runs(n, v) { _, _ -> c++ }; return c }

    private fun stts(w: W, t: Track) = w.full("stts", 0, 0) {
        u32(countRuns(t.durs.n) { t.durs[it] })
        runs(t.durs.n, { t.durs[it] }) { c, d -> u32(c); u32(d) }
    }

    private fun ctts(w: W, t: Track) = w.full("ctts", if (t.negCts) 1 else 0, 0) {
        u32(countRuns(t.cts.n) { t.cts[it] })
        runs(t.cts.n, { t.cts[it] }) { c, d -> u32(c); u32(d) }
    }

    private fun stss(w: W, t: Track) = w.full("stss", 0, 0) {
        // key frames = every sample not marked non-sync (1-based numbers)
        val non = t.nonSync
        u32(t.sampleCount - non.n)
        var k = 0
        for (i in 0 until t.sampleCount) {
            if (k < non.n && non[k] == i) { k++; continue }
            u32(i + 1)
        }
    }

    private fun stsc(w: W, t: Track) = w.full("stsc", 0, 0) {
        val n = t.cCount.n
        var entries = 0
        var prev = -1
        for (i in 0 until n) if (t.cCount[i] != prev) { entries++; prev = t.cCount[i] }
        u32(entries)
        prev = -1
        for (i in 0 until n) if (t.cCount[i] != prev) { u32(i + 1); u32(t.cCount[i]); u32(1); prev = t.cCount[i] }
    }

    private fun stsz(w: W, t: Track) = w.full("stsz", 0, 0) {
        val n = t.sizes.n
        val same = n > 0 && (1 until n).all { t.sizes[it] == t.sizes[0] }
        if (same) { u32(t.sizes[0]); u32(n) } else { u32(0); u32(n); for (i in 0 until n) u32(t.sizes[i]) }
    }
}
