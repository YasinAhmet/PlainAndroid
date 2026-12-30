package app.plain.media

import app.plain.download.Naming
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLConnection
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.Base64
import javax.crypto.Mac
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager

/**
 * The phone's half of the sync with Plain Media on the computer (linux/PlainMedia/plainmedia/phonesync.py is the other half
 * and explains the whole). Nothing Android-specific here, so the unit tests run it against the real server.
 */
object SyncWire {
    const val PORT = 47801
    const val CALL = "PLAIN-SYNC?1"
    const val ANSWER = "PLAIN-SYNC!"
    private const val ROUNDS = 200_000
    private val AUDIO = setOf("m4a", "mp3", "ogg", "opus", "flac", "wav", "aac", "mp4a", "oga", "wma", "m4b", "aiff", "aif", "mka") // library.py: EXT

    /** A song of this phone, as the computer hears about it. [k]: the computer's mark, for a song that came from there. */
    class PhoneSong(val id: Long, val path: String, val size: Long, val title: String, val artist: String, val album: String,
                    val seconds: Int, val vid: String, val at: Long, val k: String = "") {
        fun json(): JSONObject = JSONObject().put("id", id).put("path", path).put("size", size).put("title", title).put("artist", artist)
            .put("album", album).put("dur", seconds).put("vid", vid).put("at", at).put("k", k)
    }

    /** A song this phone lacks. */
    class Offer(val k: String, val dir: String, val name: String, val size: Long, val vid: String, val title: String, val artist: String, val album: String, val seconds: Int)

    /** [check]: that many of [put] may be songs the computer has under another artist; it listens and compares, and [get] is only right when asked for again. */
    class Plan(val get: List<Offer>, val put: List<Long>, val same: Int, val check: Int)

    class State(val busy: Boolean, val done: Int, val of: Int, val error: String?, val names: List<Triple<Long, String, String>>)

    /** A computer that answered: [fp] is its certificate's fingerprint, checked again by the connection itself. */
    class Computer(val host: String, val port: Int, val name: String, val fp: String)

    fun offers(o: JSONObject): List<Offer> {
        val a = o.optJSONArray("get") ?: return emptyList()
        return (0 until a.length()).mapNotNull { i ->
            val g = a.optJSONObject(i) ?: return@mapNotNull null
            val name = g.optString("name")
            val ext = name.substringAfterLast('.', "").lowercase()
            if (ext !in AUDIO || g.optString("k").isEmpty()) return@mapNotNull null
            Offer(g.optString("k"), folder(g.optString("dir")), Naming.title(name.substringBeforeLast('.')) + "." + ext, g.optLong("size"),
                g.optString("vid").takeIf { v -> v.matches(Regex("[A-Za-z0-9_-]{11}")) } ?: "", g.optString("title"), g.optString("artist"), g.optString("album"), g.optInt("dur"))
        }
    }

    /** The folder a song goes into: always inside Music, whatever the other side says. */
    fun folder(dir: String): String {
        val parts = dir.split('/').map { Naming.sanitize(it) }.filter { it.isNotEmpty() }
        val below = if (parts.firstOrNull() == "Music") parts.drop(1) else parts
        return "Music/" + below.joinToString("") { "$it/" }
    }

    /** What the user typed as the code, or null while it can't be one. */
    fun code(s: String): String? = s.uppercase(java.util.Locale.ROOT).filter { it.isLetterOrDigit() }.takeIf { it.length == 8 }

    /** "192.168.1.5" or "192.168.1.5:40000". */
    fun address(s: String): Pair<String, Int>? {
        val m = Regex("""\s*([A-Za-z0-9.-]+)(?::(\d{1,5}))?\s*""").matchEntire(s) ?: return null
        val port = m.groupValues[2].ifEmpty { "$PORT" }.toInt()
        return if (port in 1..65535) m.groupValues[1] to port else null
    }

    fun answer(data: String, host: String): Computer? = try {
        if (!data.startsWith(ANSWER)) null
        else JSONObject(data.substring(ANSWER.length)).let { o ->
            Computer(host, o.getInt("port").also { require(it in 1..65535) }, o.optString("name").take(60), o.getString("fp").also { f -> require(f.matches(Regex("[0-9a-f]{64}"))) })
        }
    } catch (_: Exception) { null }

    fun codeKey(code: String, fp: String): ByteArray {
        val salt = ByteArray(fp.length / 2) { fp.substring(2 * it, 2 * it + 2).toInt(16).toByte() }
        return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(PBEKeySpec(code.toCharArray(), salt, ROUNDS, 256)).encoded
    }

    fun proof(key: ByteArray, who: String, nonce: String): String =
        hex(Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(key, "HmacSHA256")) }.doFinal("$who|$nonce".toByteArray()))

    fun hex(b: ByteArray): String = b.joinToString("") { "%02x".format(it) }

    /** The computer said no: [code] is the HTTP status. */
    class Refused(val code: Int, msg: String) : IOException(msg)

    /**
     * Talks to one computer. [fp]: the certificate it must show; null (only to pair) takes any and remembers it in [seen],
     * where the pairing proof then ties it to the code. [open]: how a connection is made (a certain network, on the phone).
     */
    class Client(private val host: String, private val port: Int, private val fp: String?, private val key: String = "",
                 private val open: (URL) -> URLConnection = { it.openConnection() }) {
        @Volatile var seen: String = ""
            private set
        @Volatile private var live: HttpURLConnection? = null
        @Volatile var cancelled = false
            private set

        private val trust = object : X509TrustManager {
            override fun checkClientTrusted(c: Array<out X509Certificate>?, t: String?) = throw CertificateException()
            override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
            override fun checkServerTrusted(c: Array<out X509Certificate>?, t: String?) {
                val got = hex(MessageDigest.getInstance("SHA-256").digest(c?.firstOrNull()?.encoded ?: throw CertificateException()))
                if (fp != null && got != fp) throw CertificateException("another computer")
                seen = got
            }
        }
        private val sockets = SSLContext.getInstance("TLS").apply { init(null, arrayOf(trust), SecureRandom()) }.socketFactory

        fun cancel() { cancelled = true; try { live?.disconnect() } catch (_: Exception) {} }

        private fun <T> call(method: String, path: String, timeout: Int = 60_000, send: ((HttpURLConnection) -> Unit)? = null, read: (HttpURLConnection) -> T): T {
            if (cancelled) throw IOException("cancelled")
            val c = open(URL("https", if (':' in host) "[$host]" else host, port, path)) as HttpsURLConnection
            live = c
            try {
                c.sslSocketFactory = sockets
                c.setHostnameVerifier { _, _ -> true } // the certificate itself is what is checked
                c.requestMethod = method
                c.connectTimeout = 5_000
                c.readTimeout = timeout
                c.useCaches = false
                if (key.isNotEmpty()) c.setRequestProperty("Authorization", "Bearer $key")
                send?.invoke(c)
                val code = c.responseCode
                if (code != 200) {
                    val said = try { c.errorStream?.use { JSONObject(String(it.readBytes(), Charsets.UTF_8)).optString("error") } } catch (_: Exception) { null }
                    throw Refused(code, said?.ifEmpty { null } ?: "HTTP $code")
                }
                return read(c)
            } finally { live = null }
        }

        private fun json(method: String, path: String, body: JSONObject? = null, timeout: Int = 60_000): JSONObject = call(method, path, timeout, body?.let { b ->
            { c ->
                val bytes = b.toString().toByteArray(Charsets.UTF_8)
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/json")
                c.setFixedLengthStreamingMode(bytes.size)
                c.outputStream.use { it.write(bytes) }
            }
        }) { c -> c.inputStream.use { JSONObject(String(it.readBytes(), Charsets.UTF_8)) } }

        fun hello(): String = json("GET", "/hello", timeout = 5_000).optString("name")

        /** With the code the computer shows -> this phone's own key. The computer proves it knows the code too. */
        fun pair(code: String, phone: String): String {
            hello()
            val shown = seen
            val k = codeKey(code, shown)
            val nonce = hex(ByteArray(16).also { SecureRandom().nextBytes(it) })
            val r = Client(host, port, shown, open = open).json("POST", "/pair", JSONObject().put("name", phone).put("nonce", nonce).put("proof", proof(k, "phone", nonce)))
            if (!MessageDigest.isEqual(r.optString("proof").toByteArray(), proof(k, "pc", nonce).toByteArray())) throw Refused(403, "proof")
            return r.getString("key")
        }

        private fun list(songs: List<PhoneSong>) = JSONObject().put("songs", JSONArray().apply { songs.forEach { put(it.json()) } })

        fun plan(songs: List<PhoneSong>, again: Boolean = false): Plan {
            val r = json("POST", "/plan", list(songs).put("again", again), 180_000)
            val put = r.optJSONArray("put") ?: JSONArray()
            return Plan(offers(r), (0 until put.length()).map { put.getLong(it) }, r.optInt("same"), r.optInt("check"))
        }

        /** Copies a song from the computer into [out]; a transfer that ends early throws. */
        fun get(o: Offer, out: OutputStream, progress: (Long) -> Unit = {}) = call("GET", "/song?k=" + o.k, read = { c ->
            val total = c.contentLengthLong
            val n = c.inputStream.use { copy(it, out, progress) }
            if (total < 0 || n != total) throw IOException("cut short")
        })

        /** -> false: the computer had the song already, under another artist, and kept its own. */
        fun put(s: PhoneSong, size: Long, from: InputStream, progress: (Long) -> Unit = {}): Boolean =
            call("PUT", "/song", 120_000, { c ->
                c.doOutput = true
                c.setRequestProperty("Content-Type", "application/octet-stream")
                c.setRequestProperty("X-Song", Base64.getEncoder().encodeToString(s.json().toString().toByteArray(Charsets.UTF_8)))
                c.setFixedLengthStreamingMode(size)
                try { c.outputStream.use { copy(from, it, progress) } }
                catch (e: IOException) { // refused before it was all sent: the reason is in the answer
                    if (cancelled || try { c.responseCode } catch (_: Exception) { 200 } == 200) throw e
                }
            }) { c -> !JSONObject(String(c.inputStream.use { it.readBytes() }, Charsets.UTF_8)).optBoolean("same") }

        private fun copy(from: InputStream, to: OutputStream, progress: (Long) -> Unit): Long {
            val buf = ByteArray(1 shl 18)
            var n = 0L
            while (true) {
                if (cancelled) throw IOException("cancelled")
                val r = from.read(buf)
                if (r < 0) return n
                to.write(buf, 0, r)
                n += r
                progress(n)
            }
        }

        fun finish(songs: List<PhoneSong>) { json("POST", "/finish", list(songs)) }

        fun state(): State {
            val r = json("GET", "/state")
            val a = r.optJSONArray("names") ?: JSONArray()
            return State(r.optBoolean("busy"), r.optInt("done"), r.optInt("of"), r.optString("error").ifEmpty { null },
                (0 until a.length()).mapNotNull { i -> a.optJSONArray(i)?.let { Triple(it.getLong(0), it.optString(1), it.optString(2)) } })
        }
    }
}
