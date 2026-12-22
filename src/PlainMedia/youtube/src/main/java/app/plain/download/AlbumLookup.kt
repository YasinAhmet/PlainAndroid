package app.plain.download

import android.content.Context

/**
 * The real album of a downloaded song (3.24, asked for 2026-12-22: "110 Rammstein songs from one playlist show as one
 * album"). A playlist's name is only a guess; this asks, in order:
 *  1. the Spotify data, when the song came from a converted Spotify playlist (Spotify's album, or its match's);
 *  2. YouTube Music's own album for the video (`next`: known for "- Topic" tracks, sometimes for music videos);
 *  3. a YouTube Music song search for "artist title" (the music video's title cleaned up), matched like Spotify
 *     tracks are ([SpMatcher]: same artist, same title words), whose album is taken.
 * Network only on the user's action (a download, or ⋮ → Find real albums). Null = not known: callers keep what they had.
 */
object AlbumLookup {
    fun find(ctx: Context, calls: Calls, g: Int, videoId: String, title: String, channel: String): String? {
        fromSpotify(ctx, videoId)?.let { return it }
        Naming.album(WebApi.remixAlbum(ctx, calls, g, videoId))?.let { return it }
        val artist = artistOf(channel)
        val song = songTitle(title, artist)
        if (artist.isEmpty() || song.isEmpty()) return null
        val found = try { RemixSearch.parse(WebApi.remixSearch(ctx, calls, g, "$artist $song", RemixSearch.SONGS)) }
            catch (e: Cancelled) { throw e } catch (e: NoWifi) { throw e } catch (_: Exception) { return null }
        return pick(song, artist, found)
    }

    private fun fromSpotify(ctx: Context, videoId: String): String? = try {
        SpotifySync.init(ctx)
        val d = SpotifySync.data()
        d.matches.entries.firstOrNull { it.value.videoId == videoId }?.key?.let { d.albumOf(it) }?.let { Naming.album(it) }
    } catch (_: Exception) { null }

    /** The album of the search result that is this song (same artist, title close enough), or null. */
    fun pick(song: String, artist: String, found: List<YtSong>): String? {
        val t = SpTrack("", song, listOf(artist), "", 0)
        val (best, _) = SpMatcher.pick(t, found.filter { it.album.isNotBlank() }) ?: return null
        if (SpMatcher.titleSim(song, best.title) < 0.6) return null
        return Naming.album(best.album)
    }

    /** "Rammstein Official" / "RammsteinVEVO" / "Rammstein - Topic" → "Rammstein". */
    fun artistOf(channel: String): String = channel.trim()
        .replace(Regex("""\s*-\s*Topic$""", RegexOption.IGNORE_CASE), "")
        .replace(Regex("""(?i)vevo$"""), "")
        .replace(Regex("""(?i)\s+(official|officiel|oficial|music|band|tv|channel)$"""), "")
        .replace(Regex("""(?i)\s+(official|officiel|oficial)$"""), "")
        .trim()

    private val DECOR = Regex(
        """\s*[(\[][^)\]]*(official|video|audio|lyric|visuali[sz]er|clip|hd|hq|4k|remaster|music|mv|explicit|live|from|ft\.?|feat)[^)\]]*[)\]]""",
        RegexOption.IGNORE_CASE)

    /** A music video's title as a song title: "Rammstein - Du Hast (Official Video)" → "Du Hast". */
    fun songTitle(videoTitle: String, artist: String): String {
        var t = videoTitle.replace(DECOR, " ").trim()
        // "Artist - Song" / "Song - Artist" / "Artist: Song" / "Artist – Song"
        val parts = t.split(Regex("""\s+[-–—|]\s+|\s*:\s+""")).map { it.trim() }.filter { it.isNotEmpty() }
        if (parts.size >= 2 && artist.isNotEmpty()) {
            val a = Browse.fold(artist)
            val rest = parts.filterNot { p -> val f = Browse.fold(p); f.isNotEmpty() && (f == a || f.contains(a) && f.length <= a.length + 8) }
            if (rest.isNotEmpty() && rest.size < parts.size) t = rest.joinToString(" - ")
        }
        t = t.replace(Regex("""\s+(official\s+)?(music\s+)?video$""", RegexOption.IGNORE_CASE), "")
        return SpMatcher.core(t).trim().trim('"', '\'', '“', '”').trim()
    }
}
