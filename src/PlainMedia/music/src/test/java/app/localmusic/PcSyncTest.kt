package app.localmusic

import org.junit.Assert.*
import org.junit.Test

class PcSyncTest {
    private val list = listOf(PcSync.Name(1, "Music/A/x.mp3", 10, "Rammstein", "Mutter"), PcSync.Name(2, "Music/B/y.mp3", 20, "Türkü \"q\"", ""))

    @Test fun roundTrip() {
        val l = PcSync.decode(PcSync.encode(list))
        assertEquals(listOf("Rammstein", "Türkü \"q\""), l.map { it.artist })
        assertEquals("", l[1].album)
        assertTrue(PcSync.decode("[[1]]").isEmpty() && PcSync.decode("rubbish").isEmpty())
    }

    @Test fun namesStayWithTheirFile() {
        val n = PcSync.Names(list)
        assertEquals("Mutter", n.of(1, "Music/A/x.mp3", 10)?.album)
        assertEquals("Mutter", n.of(1, "Music/C/x.mp3", 10)?.album)  // moved
        assertEquals("Mutter", n.of(1, "music/a/X.mp3", 99)?.album)  // its tags were rewritten
        assertEquals("Mutter", n.of(77, "Music/A/x.mp3", 10)?.album) // another id after a rescan
        assertNull(n.of(1, "Music/Z/other.mp3", 55))                 // the id belongs to another file now
        assertNull(n.of(77, "Music/A/x.mp3", 11))
    }
}
