package app.plain.media

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.io.File

class SyncWireTest {
    @Test fun foldersStayInsideMusic() {
        assertEquals("Music/A/B/", SyncWire.folder("Music/A/B/"))
        assertEquals("Music/", SyncWire.folder("Music/"))
        assertEquals("Music/", SyncWire.folder("../../"))
        assertEquals("Music/Android/data/", SyncWire.folder("/../Android/data"))
        assertEquals("Music/hidden/", SyncWire.folder("Music/.hidden/"))
    }

    @Test fun offersAreChecked() {
        val o = JSONObject("""{"get":[{"k":"1","dir":"Music/A/","name":"x.mp3","size":3,"vid":"../../../../"},{"k":"2","dir":"Music/","name":"evil.apk"},{"k":"3","dir":"Music/","name":"../a/b.OGG"},{"k":"","name":"y.mp3"}]}""")
        val l = SyncWire.offers(o)
        assertEquals(listOf("x.mp3", "-a-b.ogg"), l.map { it.name })
        assertEquals("", l[0].vid)
    }

    @Test fun codesAndAddresses() {
        assertEquals("ABCDEFG2", SyncWire.code(" abcd-efg2 "))
        assertNull(SyncWire.code("abc"))
        assertEquals("192.168.1.5" to SyncWire.PORT, SyncWire.address("192.168.1.5"))
        assertEquals("192.168.1.5" to 40000, SyncWire.address(" 192.168.1.5:40000 "))
        for (bad in listOf("", "a b", "1.2.3.4:99999", "http://x")) assertNull(bad, SyncWire.address(bad))
        val fp = "ab".repeat(32)
        assertEquals(5, SyncWire.answer("""PLAIN-SYNC!{"name":"pc","port":5,"fp":"$fp"}""", "h")?.port)
        assertNull(SyncWire.answer("""PLAIN-SYNC!{"name":"pc","port":5,"fp":"zz"}""", "h"))
        assertNull(SyncWire.answer("hello", "h"))
    }

    /** Against the real server: tests/serve_phone.py of the desktop app writes [port, code] to the file named here. */
    @Test fun wholeSyncWithTheComputer() {
        val at = System.getenv("PLAIN_SYNC_TEST")
        assumeTrue(at != null)
        val (port, code) = File(at!!).readText().trim().split(' ')
        val first = SyncWire.Client("127.0.0.1", port.toInt(), null)
        assertThrows(SyncWire.Refused::class.java) { SyncWire.Client("127.0.0.1", port.toInt(), null).pair("AAAAAAAA", "Test") }
        val key = first.pair(code, "Test")
        assertThrows(Exception::class.java) { SyncWire.Client("127.0.0.1", port.toInt(), "00".repeat(32), key).hello() } // another certificate
        val c = SyncWire.Client("127.0.0.1", port.toInt(), first.seen, key)
        val bytes = ByteArray(3_000_000) { (it * 31).toByte() }
        val mine = SyncWire.PhoneSong(7, "Music/Türkü/Şarkı.mp3", bytes.size.toLong(), "Şarkı", "Ben", "", 100, "", 1_700_000_000)
        val bad = SyncWire.PhoneSong(8, "Music/x.exe", bytes.size.toLong(), "x", "", "", 100, "", 0)
        val p = c.plan(listOf(mine))
        assertEquals(listOf(7L), p.put)
        assertEquals(0, p.check)
        assertEquals(1, p.get.size)
        val o = p.get[0]
        val out = ByteArrayOutputStream()
        c.get(o, out)
        assertEquals(o.size, out.size().toLong())
        assertTrue(c.put(mine, bytes.size.toLong(), bytes.inputStream()))
        assertEquals(400, assertThrows(SyncWire.Refused::class.java) { c.put(bad, bytes.size.toLong(), bytes.inputStream()) }.code)
        val came = SyncWire.PhoneSong(9, o.dir + o.name, o.size, "other tags", "", "", 0, "", 0, o.k)
        assertTrue(c.plan(listOf(mine, came)).let { it.get.isEmpty() && it.put.isEmpty() })
        c.finish(listOf(mine, came))
        var s = c.state()
        while (s.busy) { Thread.sleep(50); s = c.state() }
        assertNull(s.error)
        assertTrue(s.names.any { it.first == 9L })
    }
}
