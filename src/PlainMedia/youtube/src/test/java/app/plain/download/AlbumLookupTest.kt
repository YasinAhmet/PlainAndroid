package app.plain.download

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AlbumLookupTest {
    @Test fun cleansMusicVideoTitles() {
        assertEquals("Du Hast", AlbumLookup.songTitle("Rammstein - Du Hast (Official Video)", "Rammstein"))
        assertEquals("Sonne", AlbumLookup.songTitle("Rammstein - Sonne (Official Video)", "Rammstein"))
        assertEquals("Deutschland", AlbumLookup.songTitle("Rammstein: Deutschland (Official Video)", "Rammstein"))
        assertEquals("Mein Herz brennt", AlbumLookup.songTitle("Rammstein - Mein Herz brennt [Piano Version] (Official Video)", "Rammstein"))
        assertEquals("Ich will", AlbumLookup.songTitle("Ich will", "Rammstein"))
        assertEquals("Engel", AlbumLookup.songTitle("Engel - Rammstein (HD)", "Rammstein"))
    }

    @Test fun artistFromChannel() {
        assertEquals("Rammstein", AlbumLookup.artistOf("Rammstein Official"))
        assertEquals("Rammstein", AlbumLookup.artistOf("RammsteinVEVO"))
        assertEquals("Rammstein", AlbumLookup.artistOf("Rammstein - Topic"))
        assertEquals("Rammstein", AlbumLookup.artistOf("Rammstein"))
    }

    @Test fun picksTheAlbumOfTheSameSong() {
        val found = listOf(
            YtSong("a1", "Du hast", listOf("Rammstein"), "Sehnsucht", 234),
            YtSong("a2", "Du hast (Live)", listOf("Rammstein"), "Völkerball", 240),
        )
        assertEquals("Sehnsucht", AlbumLookup.pick("Du Hast", "Rammstein", found))
        // a cover by someone else is not the song
        assertNull(AlbumLookup.pick("Du Hast", "Rammstein", listOf(YtSong("b", "Du hast", listOf("Some Band"), "Covers", 230))))
        // nothing with an album
        assertNull(AlbumLookup.pick("Du Hast", "Rammstein", listOf(YtSong("c", "Du hast", listOf("Rammstein"), "", 230))))
    }

    @Test fun spotifyAlbumBeatsMatchAlbum() {
        val d = SpData(tracks = mapOf("t1" to SpTrack("t1", "Sonne", listOf("Rammstein"), "Mutter", 0), "t2" to SpTrack("t2", "Engel", listOf("Rammstein"), "", 0)),
            matches = mapOf("t1" to SpMatch("v1", album = "Sonne"), "t2" to SpMatch("v2", album = "Sehnsucht")))
        assertEquals("Mutter", d.albumOf("t1"))
        assertEquals("Sehnsucht", d.albumOf("t2"))
        assertEquals("Sehnsucht", SpData.decode(d.encode()).albumOf("t2"))
    }

    @Test fun channelFromFolder() {
        assertEquals("Rammstein", Art.channelOf("Music/PlainDownload/Rammstein/Best of/"))
        assertEquals("Rammstein", Art.channelOf("Music/PlainDownload/Cached/Rammstein/"))
    }
}
