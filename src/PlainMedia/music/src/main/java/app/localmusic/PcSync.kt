package app.localmusic

import android.app.Activity
import android.content.Context
import android.util.AtomicFile
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * 3.26: the sync with Plain Media on the computer (app.plain.media.SyncService in :app), as far as this tab knows it.
 * After a sync the computer says which artist and album each song goes by. YouTube leads: a song kept as a plain file joins
 * the album YouTube Music puts it in. The files are not touched; the names live in files/pc_names.json and are laid over the
 * tags when the library loads.
 */
object PcSync {
    const val NAMES = "pc_names.json"

    /** Set by the app: opens the sync screen. */
    @Volatile var open: ((Activity) -> Unit)? = null

    class Name(val id: Long, val path: String, val size: Long, val artist: String, val album: String)

    /** The names by song. An entry counts for the same file only: ids and paths are reused by other files (pure). */
    class Names(list: List<Name>) {
        private val byId = list.associateBy { it.id }
        private val byPath = list.associateBy { LibraryIndex.pathKey(it.path) }

        fun of(id: Long, path: String, size: Long): Name? {
            val n = byId[id]
            if (n != null && (n.size == size || n.path.equals(path, ignoreCase = true))) return n // moved, or its tags rewritten
            return byPath[LibraryIndex.pathKey(path)]?.takeIf { it.size == size } // MediaStore gave it another id
        }
    }

    fun encode(list: List<Name>): String = JSONArray().apply {
        for (n in list) put(JSONArray().put(n.id).put(n.path).put(n.size).put(n.artist).put(n.album))
    }.toString()

    fun decode(s: String): List<Name> = try {
        val a = JSONArray(s)
        (0 until a.length()).mapNotNull { i ->
            val n = a.optJSONArray(i)?.takeIf { it.length() >= 5 } ?: return@mapNotNull null
            Name(n.optLong(0), n.optString(1), n.optLong(2), n.optString(3), n.optString(4))
        }
    } catch (_: Exception) { emptyList() }

    private fun file(ctx: Context) = AtomicFile(File(ctx.filesDir, NAMES))

    fun load(ctx: Context): Names = Names(try { decode(String(file(ctx).readFully(), Charsets.UTF_8)) } catch (_: Exception) { emptyList() })

    fun save(ctx: Context, list: List<Name>) {
        val f = file(ctx)
        val w = f.startWrite()
        try { w.write(encode(list).toByteArray(Charsets.UTF_8)); f.finishWrite(w) } catch (e: Exception) { f.failWrite(w); throw e }
        Library.forget()
    }
}
