package app.plain.download

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SpotifyArtistTest {
    @Test fun artistLinks() {
        assertEquals("6wWVKhxIU2cEi0K81v7HvP", SpotifyArtist.linkId("https://open.spotify.com/artist/6wWVKhxIU2cEi0K81v7HvP?si=abc"))
        assertEquals("6wWVKhxIU2cEi0K81v7HvP", SpotifyArtist.linkId("https://open.spotify.com/intl-tr/artist/6wWVKhxIU2cEi0K81v7HvP"))
        assertEquals("6wWVKhxIU2cEi0K81v7HvP", SpotifyArtist.linkId("spotify:artist:6wWVKhxIU2cEi0K81v7HvP"))
        assertNull(SpotifyArtist.linkId("rammstein"))
        assertNull(SpotifyArtist.linkId("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"))
    }

    @Test fun searchResults() {
        val a = SpotifyArtist.artists("""{"found":true,"artists":[{"id":"6wWVKhxIU2cEi0K81v7HvP","name":"Rammstein"},{"id":"6wWVKhxIU2cEi0K81v7HvP","name":"Rammstein"},{"id":"x","name":" "}]}""")
        assertEquals(listOf(SpotifyArtist.Artist("6wWVKhxIU2cEi0K81v7HvP", "Rammstein")), a)
    }

    @Test fun discographyKindsAndOrder() {
        // shape of the page script's answer for Rammstein (2026-12-22, read live)
        val d = SpotifyArtist.discography("""{"found":true,"name":"Rammstein","releases":[
            {"id":"s1","t":"Engel","k":"Single","y":1997},
            {"id":"a3","t":"Zeit","k":"Album","y":2022},
            {"id":"c1","t":"Made In Germany 1995 - 2011","k":"Compilation","y":2011},
            {"id":"a1","t":"Sehnsucht","k":"Album","y":1997},
            {"id":"a2","t":"Mutter","k":"Albüm","y":2001},
            {"id":"e1","t":"Some EP","k":"EP","y":2000},
            {"id":"a1","t":"Sehnsucht","k":"Album","y":1997}]}""")
        assertEquals("Rammstein", d.name)
        assertEquals(listOf("a1", "a2", "a3", "e1", "s1", "c1"), d.releases.map { it.id })
        assertEquals(listOf(true, true, true, true, false, false), d.releases.map { it.kind.wanted })
    }

    @Test fun releaseTracksFromEmbed() {
        val html = """<html><script id="__NEXT_DATA__" type="application/json">{"props":{"pageProps":{"state":{"data":{"entity":{"type":"album","name":"Mutter","subtitle":"Rammstein","trackList":[
            {"uri":"spotify:track:aaa","title":"Mein Herz brennt","subtitle":"Rammstein","duration":279000},
            {"uri":"spotify:track:bbb","title":"Links 2 3 4","subtitle":"Rammstein","duration":216000}]}}}}}}</script></html>"""
        val ts = SpotifyArtist.tracks(html, SpotifyArtist.Release("r", "Mutter", SpotifyArtist.Kind.ALBUM, 2001))!!
        assertEquals(listOf("Mein Herz brennt", "Links 2 3 4"), ts.map { it.title })
        assertTrue(ts.all { it.album == "Mutter" && it.artist == "Rammstein" })
        assertNull(SpotifyArtist.tracks("<html></html>", SpotifyArtist.Release("r", "x", SpotifyArtist.Kind.ALBUM, 0)))
    }
}
