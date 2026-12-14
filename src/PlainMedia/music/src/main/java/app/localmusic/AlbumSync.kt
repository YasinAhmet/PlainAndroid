package app.localmusic

import android.content.Context
import android.graphics.Bitmap
import android.os.Handler
import android.os.Looper
import android.util.AtomicFile
import android.util.Size
import app.plain.lang.tr
import java.io.File

/**
 * Synced albums (opt-in, Music ⋮ → Library, asked for 2026-12-14): extra albums made from the library itself.
 *  - **By cover:** songs whose embedded pictures look the same (a 64-bit difference hash of each thumbnail, cached in
 *    files/art_hash.tsv by id + size + date, so only new or changed files are read).
 *  - **By name:** songs whose titles share the same run of two or more words ("Kill Bill Vol. 1 – …" and "Kill Bill …").
 * A song keeps its tagged album and can be in any number of synced ones. Nothing is written to the files.
 */
object AlbumSync {
    const val PREF_ART = "albumSync.art"
    const val PREF_NAMES = "albumSync.names"
    /** Keys never collide with tag albums (groupKey keeps letters and digits only) or packs (\u0000). */
    const val ART_KEY = "~art:"
    const val NAME_KEY = "~name:"
    /** Covers at most this many bits apart (of 64) count as the same picture (re-encodes, small crops, YouTube's letterbox). */
    const val MAX_DIST = 6

    @Volatile var byArt: List<Group> = emptyList(); private set
    @Volatile var byName: List<Group> = emptyList(); private set
    /** Cover hashing still running: (done, total), else null. */
    @Volatile var progress: Pair<Int, Int>? = null; private set
    @Volatile private var bySong: Map<Long, List<Group>> = emptyMap()
    @Volatile private var hashing = false

    fun artOn(): Boolean = Store.prefs.getBoolean(PREF_ART, false)
    fun namesOn(): Boolean = Store.prefs.getBoolean(PREF_NAMES, false)

    fun all(): List<Group> = byName + byArt
    fun find(key: String): Group? = all().firstOrNull { it.key == key }
    /** Synced albums [s] is in. */
    fun of(s: Song): List<Group> = bySong[s.id].orEmpty()
    fun isSynced(g: Group): Boolean = g.key.startsWith(ART_KEY) || g.key.startsWith(NAME_KEY)

    /**
     * Rebuild from [idx] (call off the main thread: the library-load thread, or after a toggle). Covers already hashed
     * are used at once; missing ones are hashed on one low-priority thread, then [changed] runs on the main thread.
     */
    fun refresh(ctx: Context, idx: LibraryIndex, changed: () -> Unit) {
        byName = if (namesOn()) Names.albums(idx.songs, idx.albums, idx.artists.mapTo(HashSet()) { it.key }) else emptyList()
        if (!artOn()) { byArt = emptyList(); publish(); return }
        val app = ctx.applicationContext
        val cache = HashCache.load(app)
        byArt = Covers.albums(idx.songs, cache.known(idx.songs), idx.albums)
        publish()
        val missing = idx.songs.filter { Covers.wanted(it) && !cache.has(it) }
        if (missing.isEmpty() || hashing) return
        hashing = true
        Thread {
            try {
                progress = 0 to missing.size
                missing.forEachIndexed { i, s ->
                    if (!artOn()) return@Thread // switched off meanwhile
                    cache.put(s, hashOf(app, s))
                    if (i % 25 == 0) progress = i to missing.size
                }
                cache.save(app)
                val now = Library.index
                byArt = Covers.albums(now.songs, cache.known(now.songs), now.albums)
                publish()
            } finally {
                hashing = false
                progress = null
                Handler(Looper.getMainLooper()).post(changed)
            }
        }.apply { priority = Thread.MIN_PRIORITY; name = "album-sync" }.start()
    }

    private fun publish() {
        val m = HashMap<Long, MutableList<Group>>()
        for (g in all()) for (s in g.songs) m.getOrPut(s.id) { ArrayList() } += g
        bySong = m
    }

    /** Difference hash of the song's thumbnail; 0 = no picture (or a blank one, which would match everything). */
    private fun hashOf(ctx: Context, s: Song): Long = try {
        val b = ctx.contentResolver.loadThumbnail(Library.uri(s), Size(96, 96), null)
        val small = Bitmap.createScaledBitmap(b, 9, 8, true)
        val gray = IntArray(72) { i ->
            val p = small.getPixel(i % 9, i / 9)
            ((p shr 16 and 0xff) * 299 + (p shr 8 and 0xff) * 587 + (p and 0xff) * 114) / 1000
        }
        if (small !== b) small.recycle()
        b.recycle()
        Covers.dHash(gray)
    } catch (_: Exception) { 0L } catch (_: OutOfMemoryError) { 0L }

    /** files/art_hash.tsv: id, size, DATE_MODIFIED, hash (hex; 0 = no picture). */
    private class HashCache(private val map: HashMap<Long, Triple<Long, Long, Long>>) {
        fun has(s: Song) = map[s.id]?.let { it.first == s.size && it.second == s.modified } == true
        fun put(s: Song, h: Long) { map[s.id] = Triple(s.size, s.modified, h) }
        fun known(songs: List<Song>): Map<Long, Long> =
            songs.mapNotNull { s -> map[s.id]?.takeIf { has(s) && it.third != 0L }?.let { s.id to it.third } }.toMap()

        fun save(ctx: Context) {
            val f = AtomicFile(File(ctx.filesDir, FILE))
            val out = f.startWrite()
            try {
                out.write(map.entries.joinToString("\n") { (id, v) -> "$id\t${v.first}\t${v.second}\t${java.lang.Long.toHexString(v.third)}" }.toByteArray())
                f.finishWrite(out)
            } catch (_: Exception) { f.failWrite(out) }
        }

        companion object {
            const val FILE = "art_hash.tsv"
            fun load(ctx: Context): HashCache {
                val m = HashMap<Long, Triple<Long, Long, Long>>()
                runCatching {
                    String(AtomicFile(File(ctx.filesDir, FILE)).readFully()).lineSequence().forEach { line ->
                        val p = line.split('\t')
                        if (p.size == 4) runCatching { m[p[0].toLong()] = Triple(p[1].toLong(), p[2].toLong(), java.lang.Long.parseUnsignedLong(p[3], 16)) }
                    }
                }
                return HashCache(m)
            }
        }
    }

    /** Same-cover albums (pure). */
    object Covers {
        /** Audio from the library only: a video's thumbnail is a frame, not a cover. */
        fun wanted(s: Song) = !s.isVideo && s.externalUri == null && s.id >= 0

        /** 9×8 grey pixels (row by row) → 64 bits: is each pixel brighter than its right-hand neighbour. */
        fun dHash(gray: IntArray): Long {
            var h = 0L
            for (y in 0 until 8) for (x in 0 until 8) {
                h = h shl 1
                if (gray[y * 9 + x] > gray[y * 9 + x + 1]) h = h or 1L
            }
            return h
        }

        /** Songs whose cover hashes are within [MAX_DIST] bits (linked in a chain) form one album; a lone cover forms none.
         *  A group that is exactly one tagged album adds nothing and is left out. */
        fun albums(songs: List<Song>, hashes: Map<Long, Long>, tagAlbums: List<Group>): List<Group> {
            val withArt = songs.filter { wanted(it) && (hashes[it.id] ?: 0L) != 0L }
            if (withArt.size < 2) return emptyList()
            // songs sharing an exact hash are one node; then compare the distinct hashes pairwise
            val nodes = withArt.groupBy { hashes.getValue(it.id) }.entries.toList()
            val parent = IntArray(nodes.size) { it }
            fun root(i: Int): Int { var r = i; while (parent[r] != r) r = parent[r]; var j = i; while (parent[j] != r) { val n = parent[j]; parent[j] = r; j = n }; return r }
            for (i in nodes.indices) for (j in i + 1 until nodes.size)
                if (java.lang.Long.bitCount(nodes[i].key xor nodes[j].key) <= MAX_DIST) parent[root(i)] = root(j)
            val tagSets = tagAlbums.mapTo(HashSet()) { a -> a.songs.mapTo(HashSet()) { it.id } }
            return nodes.indices.groupBy { root(it) }.values
                .map { members -> members.flatMap { nodes[it].value } }
                .filter { it.size >= 2 && it.mapTo(HashSet()) { s -> s.id } !in tagSets }
                .map { list -> LibraryIndex.albumOrder(list) }
                .map { ordered -> Group(ART_KEY + ordered.minOf { it.id }, titleOf(ordered, tagAlbums), ordered, artistOf(ordered)) }
                .let { unique(it) }
                .sortedWith(compareBy({ it.sortTitle }, { it.key }))
        }

        /**
         * The words their titles share; else the album most of them are on, if they hold most of that album (untagged
         * files take their folder's name as album, which says nothing); else the first title.
         */
        private fun titleOf(songs: List<Song>, tagAlbums: List<Group>): String {
            Names.shared(songs.map { it.title })?.let { return it }
            val top = songs.groupingBy { it.albumKey }.eachCount().maxByOrNull { it.value }
            val album = top?.let { t -> tagAlbums.firstOrNull { it.key == t.key } }
            if (top != null && album != null && songs[0].album.isNotBlank() && top.value * 2 >= songs.size && top.value * 2 > album.count) return album.title
            return songs.first().title
        }

        /** Two covers named the same get " (2)", " (3)"… so the grid tells them apart. */
        private fun unique(groups: List<Group>): List<Group> {
            val seen = HashMap<String, Int>()
            return groups.map { g ->
                val n = seen.merge(Text.fold(g.title), 1, Int::plus)!!
                if (n == 1) g else Group(g.key, "${g.title} ($n)", g.songs, g.artist)
            }
        }
    }

    /** "One artist", "A & more" or "Various artists", as tag albums say it. */
    internal fun artistOf(songs: List<Song>): String {
        val artists = songs.groupingBy { it.mainArtist }.eachCount()
        val top = artists.maxBy { it.value }
        return when {
            artists.size == 1 -> top.key
            top.value * 2 >= songs.size -> top.key + tr(" & more", " ve diğerleri")
            else -> tr("Various artists", "Çeşitli sanatçılar")
        }
    }

    /** Shared-title albums (pure). */
    object Names {
        const val MIN_WORDS = 2
        const val MAX_WORDS = 6
        private val WORD = Regex("[\\p{L}\\p{N}]+(?:['’][\\p{L}]+)?")
        /** Words that make no album on their own: filler, and what video titles are decorated with. */
        private val FILLER = setOf(
            "the", "a", "an", "of", "in", "on", "at", "to", "for", "and", "or", "my", "your", "me", "you", "i", "it", "is", "be", "by", "with", "from", "we", "us", "our", "no", "not", "all",
            "ve", "bir", "bu", "su", "o", "da", "de", "ile", "mi", "mu", "ne", "ki", "ben", "sen", "biz", "siz", "icin", "gibi", "ama", "cok", "her",
            "official", "video", "audio", "music", "lyric", "lyrics", "lyrical", "hd", "hq", "4k", "mv", "clip", "visualizer", "visualiser", "live", "version",
            "remaster", "remastered", "remix", "mix", "edit", "radio", "extended", "original", "feat", "ft", "featuring", "prod", "explicit", "clean", "full",
            "album", "single", "ep", "cover", "acoustic", "instrumental", "karaoke", "sped", "up", "slowed", "reverb", "nightcore", "bass", "boosted", "ost",
            "resmi", "klip", "sarki", "sozleri", "canli", "akustik",
            "vol", "part", "pt",
        )

        private class Hit(val words: List<String>, val songs: LinkedHashSet<Long> = LinkedHashSet())

        /**
         * Every run of [MIN_WORDS]..[MAX_WORDS] words that two or more titles share becomes an album named after it.
         * A shorter run with the same songs as a longer one is dropped ("Kill Bill" inside "Kill Bill Vol"), and so is a run
         * that is just an artist's name or exactly one tagged album.
         */
        fun albums(songs: List<Song>, tagAlbums: List<Group>, artistKeys: Set<String>): List<Group> {
            val hits = HashMap<String, Hit>()
            for (s in songs) {
                val words = WORD.findAll(s.title).map { it.value }.toList()
                val folded = words.map { Text.fold(it) }
                val seen = HashSet<String>()
                for (i in folded.indices) for (n in MIN_WORDS..MAX_WORDS) {
                    if (i + n > folded.size) break
                    val run = folded.subList(i, i + n)
                    if (!meaningful(run)) continue
                    val key = run.joinToString(" ")
                    if (!seen.add(key)) continue
                    hits.getOrPut(key) { Hit(words.subList(i, i + n)) }.songs += s.id
                }
            }
            val byId = songs.associateBy { it.id }
            val taken = tagAlbums.mapTo(HashSet()) { a -> a.songs.mapTo(HashSet()) { it.id } }
            val out = ArrayList<Group>()
            for ((key, hit) in hits.entries.filter { it.value.songs.size >= 2 }.sortedWith(compareByDescending<Map.Entry<String, Hit>> { it.value.words.size }.thenBy { it.key })) {
                if (Text.groupKey(key) in artistKeys) continue
                val set = hit.songs.toHashSet()
                if (!taken.add(set)) continue // same songs as a longer run, or as a tagged album
                val list = LibraryIndex.albumOrder(hit.songs.mapNotNull { byId[it] })
                out += Group(NAME_KEY + key, hit.words.joinToString(" "), list, artistOf(list))
            }
            return out.sortedWith(compareBy({ it.sortTitle }, { it.key }))
        }

        /** At least one real word (not filler, 3+ letters or a number) and not starting or ending on filler. */
        private fun meaningful(run: List<String>): Boolean =
            run.first() !in FILLER && run.last() !in FILLER && run.any { it !in FILLER && (it.length >= 3 || it.all(Char::isDigit)) }

        /** The longest run of words all of [titles] share (shown case as in the first), or null. */
        fun shared(titles: List<String>): String? {
            if (titles.size < 2) return null
            val words = WORD.findAll(titles[0]).map { it.value }.toList()
            val rest = titles.drop(1).map { t -> " " + WORD.findAll(t).joinToString(" ") { Text.fold(it.value) } + " " }
            for (n in minOf(MAX_WORDS, words.size) downTo MIN_WORDS) for (i in 0..words.size - n) {
                val run = words.subList(i, i + n).map { Text.fold(it) }
                if (!meaningful(run)) continue
                val needle = " " + run.joinToString(" ") + " "
                if (rest.all { it.contains(needle) }) return words.subList(i, i + n).joinToString(" ")
            }
            return null
        }
    }
}
