package app.plain.download

import org.json.JSONArray
import org.json.JSONObject

/**
 * Spotify artists (3.24, asked for 2026-12-22: "search Spotify artists and download all of their music through
 * YouTube, all handled by the app"). Read like the playlists ([SpotifyPublic], [SpotifyWeb]): public pages only, no
 * account, no token —
 *  - the search page open.spotify.com/search/<q>/artists (rendered by the page reader) → artists;
 *  - the artist's open.spotify.com/artist/<id>/discography/all (rendered) → every release with its type and year;
 *  - each picked release's embed page open.spotify.com/embed/album/<id> over plain HTTP → its tracks.
 * The songs are then found on YouTube Music like playlist songs and downloaded under Artist/<Release>/.
 */
object SpotifyArtist {
    data class Artist(val id: String, val name: String)

    enum class Kind(val en: String, val trk: String) {
        ALBUM("Album", "Albüm"), EP("EP", "EP"), SINGLE("Single", "Single"), COMPILATION("Compilation", "Derleme");

        /** Ticked at first: the studio catalogue. Singles and compilations repeat album songs. */
        val wanted get() = this == ALBUM || this == EP
    }

    data class Release(val id: String, val name: String, val kind: Kind, val year: Int)

    private val LINK = Regex("""(?:open\.spotify\.com/(?:intl-[a-zA-Z-]+/)?|spotify:)artist[/:]([A-Za-z0-9]{10,40})""")

    /** An artist link or URI → its id, else null. */
    fun linkId(input: String): String? = LINK.find(input.trim())?.groupValues?.get(1)

    /** {"found":true,"artists":[{"id","name"}]} from [SpotifyWeb.ARTIST_SEARCH_JS]. */
    fun artists(json: String): List<Artist> {
        val a = JSONObject(json).optJSONArray("artists") ?: JSONArray()
        val seen = HashSet<String>()
        return (0 until a.length()).mapNotNull { i ->
            val o = a.optJSONObject(i) ?: return@mapNotNull null
            val id = o.optString("id").ifEmpty { return@mapNotNull null }
            val name = o.optString("name").trim().ifEmpty { return@mapNotNull null }
            if (seen.add(id)) Artist(id, name) else null
        }
    }

    /** "Album" / "Single" / "EP" / "Compilation" as the page says it (English or Turkish). */
    fun kind(s: String): Kind {
        val k = s.trim().lowercase()
        return when {
            k == "ep" -> Kind.EP
            k.startsWith("album") || k.startsWith("albüm") -> Kind.ALBUM
            k.startsWith("compilation") || k.startsWith("derleme") -> Kind.COMPILATION
            else -> Kind.SINGLE
        }
    }

    class Discography(val name: String, val releases: List<Release>)

    /** {"found":true,"name","releases":[{"id","t","k","y"}]} from [SpotifyWeb.DISCOGRAPHY_JS]. */
    fun discography(json: String): Discography {
        val o = JSONObject(json)
        val a = o.optJSONArray("releases") ?: JSONArray()
        val seen = HashSet<String>()
        val list = (0 until a.length()).mapNotNull { i ->
            val r = a.optJSONObject(i) ?: return@mapNotNull null
            val id = r.optString("id").ifEmpty { return@mapNotNull null }
            val t = r.optString("t").trim().ifEmpty { return@mapNotNull null }
            if (seen.add(id)) Release(id, t, kind(r.optString("k")), r.optInt("y")) else null
        }
        return Discography(o.optString("name"), order(list))
    }

    /** Albums, then EPs, singles and compilations; oldest first within each (a song found twice goes to the first). */
    fun order(list: List<Release>): List<Release> =
        list.sortedWith(compareBy({ it.kind.ordinal }, { if (it.year > 0) it.year else Int.MAX_VALUE }, { it.name.lowercase() }))

    /** A release's tracks from its embed page; their album is the release. Null when it isn't an album page. */
    fun tracks(html: String, release: Release): List<SpTrack>? =
        SpotifyPublic.embed(html)?.tracks?.map { it.copy(album = release.name) }
}
