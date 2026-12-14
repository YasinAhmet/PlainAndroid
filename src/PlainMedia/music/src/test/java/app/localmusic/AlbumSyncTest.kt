package app.localmusic

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AlbumSyncTest {
    private fun s(id: Long, title: String, artist: String = "A$id", album: String = "") =
        Song(id, title, artist, album, "", -1, "", 0, 1, 0, 180_000, "Music/x/", "$id.m4a", 1, 0)

    private fun names(vararg songs: Song): List<Group> {
        val idx = LibraryIndex(songs.toList())
        return AlbumSync.Names.albums(idx.songs, idx.albums, idx.artists.mapTo(HashSet()) { it.key })
    }

    @Test fun sharedPhraseMakesAnAlbumAndASongCanBeInSeveral() {
        val g = names(
            s(1, "Kill Bill Vol 1 - Battle Without Honor"), s(2, "Kill Bill Vol 1 - Bang Bang"),
            s(3, "Battle Without Honor (Remix)"), s(4, "Something else"),
        )
        val titles = g.associate { it.title to it.songs.map { s -> s.id }.toSet() }
        assertEquals(setOf(1L, 2L), titles["Kill Bill Vol 1"]) // the longest shared run names it
        assertEquals(setOf(1L, 3L), titles["Battle Without Honor"])
        assertTrue(g.none { 4L in it.songs.map { s -> s.id } })
    }

    @Test fun shorterRunWithSameSongsIsDropped() {
        val g = names(s(1, "Star Wars Main Theme"), s(2, "Star Wars Main Theme Reprise"))
        assertEquals(listOf("Star Wars Main Theme"), g.map { it.title })
    }

    @Test fun fillerArtistNamesAndTagAlbumsMakeNoAlbum() {
        assertTrue(names(s(1, "Song (Official Music Video)"), s(2, "Other (Official Music Video)")).isEmpty())
        assertTrue(names(s(1, "Sezen Aksu - Gidiyorum", "Sezen Aksu"), s(2, "Sezen Aksu - Hadi Bakalım", "Sezen Aksu")).isEmpty())
        // both songs already make up the tagged album "Night Drive": nothing new
        assertTrue(names(s(1, "Night Drive One", album = "Night Drive"), s(2, "Night Drive Two", album = "Night Drive")).isEmpty())
    }

    @Test fun sharedFindsLongestCommonRun() {
        assertEquals("Blade Runner", AlbumSync.Names.shared(listOf("Blade Runner Blues", "Main Titles blade runner")))
        assertNull(AlbumSync.Names.shared(listOf("One", "Two")))
    }

    @Test fun coversWithinDistanceGroupAndBlankOnesDont() {
        val songs = listOf(s(1, "a"), s(2, "b"), s(3, "c"), s(4, "d"), s(5, "e"))
        val base = 0x0F0F_3355_AAAA_F00FL
        val hashes = mapOf(1L to base, 2L to (base xor 0b111), 3L to base.inv(), 4L to 0L, 5L to base.inv())
        val g = AlbumSync.Covers.albums(LibraryIndex(songs).songs, hashes, emptyList())
        assertEquals(setOf(setOf(1L, 2L), setOf(3L, 5L)), g.map { it.songs.map { s -> s.id }.toSet() }.toSet())
        assertTrue(g.all { it.key.startsWith(AlbumSync.ART_KEY) })
    }

    @Test fun coverAlbumNamesSkipFolderAlbumsAndStayDistinct() {
        // untagged files in one folder all carry the folder as album: that name would title both covers alike
        val songs = listOf(s(1, "Bang Bang", album = "SyncTest"), s(2, "Battle Theme", album = "SyncTest"),
            s(3, "Night Road", album = "SyncTest"), s(4, "Morning Road", album = "SyncTest"), s(5, "Dawn", album = "SyncTest"))
        val idx = LibraryIndex(songs)
        val h = 0x0F0F_3355_AAAA_F00FL
        val g = AlbumSync.Covers.albums(idx.songs, mapOf(1L to h, 2L to h, 3L to h.inv(), 4L to h.inv(), 5L to 0x1234_5678_9ABC_DEF0L), idx.albums)
        assertEquals(setOf("Bang Bang", "Morning Road"), g.map { it.title }.toSet())
    }

    @Test fun dHashReadsLeftToRightBrightness() {
        val falling = IntArray(72) { 255 - (it % 9) * 20 } // every pixel brighter than its right neighbour
        assertEquals(-1L, AlbumSync.Covers.dHash(falling))
        assertEquals(0L, AlbumSync.Covers.dHash(IntArray(72) { 100 }))
    }
}
