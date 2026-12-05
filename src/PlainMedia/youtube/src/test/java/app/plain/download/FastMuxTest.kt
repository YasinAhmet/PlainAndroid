package app.plain.download

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.file.Files

class FastMuxTest {
    private fun res(name: String) = File(javaClass.classLoader!!.getResource(name)!!.toURI())

    private fun u32(b: ByteArray, o: Int) = ((b[o].toInt() and 0xFF) shl 24) or ((b[o + 1].toInt() and 0xFF) shl 16) or ((b[o + 2].toInt() and 0xFF) shl 8) or (b[o + 3].toInt() and 0xFF)
    private fun type(b: ByteArray, o: Int) = String(b, o + 4, 4, Charsets.ISO_8859_1)

    /** First box of [t] anywhere below [from, to) (depth-first through the usual containers). */
    private fun find(b: ByteArray, from: Int, to: Int, t: String): IntArray? {
        var p = from
        while (p + 8 <= to) {
            var size = u32(b, p).toLong() and 0xFFFFFFFFL
            var head = 8
            if (size == 1L) { size = (u32(b, p + 8).toLong() shl 32) or (u32(b, p + 12).toLong() and 0xFFFFFFFFL); head = 16 }
            val ty = type(b, p)
            if (ty == t) return intArrayOf(p, p + head, (p + size).toInt().coerceAtMost(b.size))
            if (ty in setOf("moov", "trak", "mdia", "minf", "stbl")) find(b, p + head, (p + size).toInt(), t)?.let { return it }
            p += size.toInt()
        }
        return null
    }

    private fun mux(vararg inputs: FastMux.Input): ByteArray {
        val bo = ByteArrayOutputStream()
        val n = FastMux.write(inputs.toList(), bo)
        assertEquals(bo.size().toLong(), n)
        return bo.toByteArray()
    }

    @Test fun mergeKeepsEverySampleAndItsBytes() {
        val v = FastMux.parse(FastMux.Input(res("fastmux_v.mp4"), "vide"))
        val a = FastMux.parse(FastMux.Input(res("fastmux_a.m4a"), "soun"))
        assertEquals(150, v.sampleCount) // 6 s at 25 fps
        assertTrue(a.sampleCount > 100)
        assertTrue(v.nonSync.n in 1 until v.sampleCount) // key frames every second, B-frames between
        assertTrue(v.anyCts)

        val out = mux(FastMux.Input(res("fastmux_v.mp4"), "vide"), FastMux.Input(res("fastmux_a.m4a"), "soun"))
        assertEquals("ftyp", type(out, 0))
        val moov = find(out, 0, out.size, "moov")!!
        val mdat = find(out, 0, out.size, "mdat")!!
        assertTrue("fast start: moov before mdat", moov[0] < mdat[0])
        // mdat holds exactly every sample of both parts
        var total = 0L
        for (t in listOf(v, a)) for (i in 0 until t.sampleCount) total += t.sizes[i]
        assertEquals(total, (mdat[2] - mdat[1]).toLong())

        // the first video chunk's bytes are the first samples of the part, unchanged
        val co64 = find(out, moov[1], moov[2], "co64")!!
        val firstOff = (u32(out, co64[1] + 8).toLong() shl 32) or (u32(out, co64[1] + 12).toLong() and 0xFFFFFFFFL)
        val src = Files.readAllBytes(res("fastmux_v.mp4").toPath())
        val len = v.cLen[0].toInt()
        assertArrayEquals(src.copyOfRange(v.cOff[0].toInt(), v.cOff[0].toInt() + len), out.copyOfRange(firstOff.toInt(), firstOff.toInt() + len))

        val stsz = find(out, moov[1], moov[2], "stsz")!!
        assertEquals(150, u32(out, stsz[1] + 8))
    }

    @Test fun audioOnly() {
        val out = mux(FastMux.Input(res("fastmux_a.m4a"), "soun"))
        assertTrue(find(out, 0, out.size, "moov") != null)
        assertTrue(find(out, 0, out.size, "stss") == null) // audio: every sample is a key sample
    }

    @Test fun refusesWhatItDoesntKnow() {
        val tmp = File.createTempFile("fastmux", ".mp4")
        try {
            tmp.writeBytes(byteArrayOf(0x1A, 0x45, 0xDF.toByte(), 0xA3.toByte(), 0, 0, 0, 0, 0, 0)) // WebM
            try { FastMux.parse(FastMux.Input(tmp, "soun")); fail() } catch (_: FastMux.Unsupported) {}
            // asking for a video track in an audio part
            try { FastMux.parse(FastMux.Input(res("fastmux_a.m4a"), "vide")); fail() } catch (_: FastMux.Unsupported) {}
        } finally { tmp.delete() }
    }

    /** Manual check on bigger files: FASTMUX_DIR with v.mp4 + a.m4a -> fast.mp4 (inspect with ffprobe). */
    @Test fun manualDir() {
        val d = System.getenv("FASTMUX_DIR") ?: return
        for ((vn, on) in listOf("v.mp4" to "fast.mp4", "v2.mp4" to "fast2.mp4")) {
            val vf = File(d, vn).takeIf { it.exists() } ?: continue
            val t0 = System.nanoTime()
            File(d, on).outputStream().buffered(1 shl 20).use { FastMux.merge(vf, File(d, "a.m4a"), it) }
            println("$on: ${(System.nanoTime() - t0) / 1_000_000} ms")
        }
    }
}
