package app.plain.media

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.ContentUris
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.StatFs
import android.provider.MediaStore
import android.util.AtomicFile
import android.webkit.MimeTypeMap
import app.localmusic.Library
import app.localmusic.LinkedPlaylists
import app.localmusic.PcSync
import app.plain.download.Kind
import app.plain.download.Naming
import app.plain.download.Saver
import app.plain.download.Store
import app.plain.lang.tr
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.SocketTimeoutException
import java.net.URL
import java.net.URLConnection

/** The computer this phone is connected to and what the last sync said (files/pc_sync.json). Any thread. */
object SyncState {
    class Pc(val name: String, val host: String, val port: Int, val fp: String, val key: String)
    /** A song that came from the computer: MediaStore id -> the computer's mark for it. */
    private val got = HashMap<Long, String>()

    @Volatile var pc: Pc? = null
        private set
    @Volatile var last = 0L
        private set
    @Volatile var result = ""
        private set
    @Volatile var running = false
        private set
    @Volatile var text = ""
        private set
    @Volatile var progress = -1 // percent, -1: not known
        private set

    private var loaded = false
    private val main = Handler(Looper.getMainLooper())
    private val listeners = LinkedHashSet<() -> Unit>()

    private fun file(ctx: Context) = AtomicFile(File(ctx.filesDir, "pc_sync.json"))

    @Synchronized fun init(ctx: Context) {
        if (loaded) return
        loaded = true
        try {
            val o = JSONObject(String(file(ctx).readFully(), Charsets.UTF_8))
            o.optJSONObject("pc")?.let { pc = Pc(it.getString("name"), it.getString("host"), it.getInt("port"), it.getString("fp"), it.getString("key")) }
            last = o.optLong("last"); result = o.optString("result")
            val g = o.optJSONObject("got")
            g?.keys()?.forEach { got[it.toLong()] = g.getString(it) }
        } catch (_: Exception) {}
    }

    @Synchronized private fun save(ctx: Context) {
        val o = JSONObject().put("last", last).put("result", result).put("got", JSONObject().apply { for ((k, v) in got) put("$k", v) })
        pc?.let { o.put("pc", JSONObject().put("name", it.name).put("host", it.host).put("port", it.port).put("fp", it.fp).put("key", it.key)) }
        val f = file(ctx)
        val w = try { f.startWrite() } catch (_: IOException) { return }
        try { w.write(o.toString().toByteArray(Charsets.UTF_8)); f.finishWrite(w) } catch (_: IOException) { f.failWrite(w) }
    }

    @Synchronized fun connect(ctx: Context, p: Pc?) {
        if (p?.fp != pc?.fp) { got.clear(); last = 0; result = "" }
        pc = p
        save(ctx); tell()
    }

    @Synchronized fun came(ctx: Context, id: Long, k: String) { got[id] = k; save(ctx) }
    @Synchronized fun mark(id: Long): String = got[id] ?: ""
    @Synchronized fun marks(): Map<Long, String> = HashMap(got)

    @Synchronized fun say(t: String, pct: Int = -1) { running = true; text = t; progress = pct; tell() }

    @Synchronized fun done(ctx: Context, t: String, ok: Boolean) {
        running = false; text = ""; result = t
        if (ok) last = System.currentTimeMillis()
        save(ctx); tell()
    }

    fun listen(f: () -> Unit) { synchronized(listeners) { listeners += f } }
    fun unlisten(f: () -> Unit) { synchronized(listeners) { listeners -= f } }
    private fun tell() { main.post { synchronized(listeners) { listeners.toList() }.forEach { it() } } }
}

/** Finding the computer on the home network, and connections that stay on it (also with a VPN on). */
object SyncNet {
    /** The Wi-Fi or cable network; null when there is none (the phone's own hotspot, say): the system then picks. */
    private fun home(ctx: Context): Network? {
        val cm = ctx.getSystemService(ConnectivityManager::class.java) ?: return null
        @Suppress("DEPRECATION")
        return cm.allNetworks.firstOrNull { n ->
            val c = cm.getNetworkCapabilities(n) ?: return@firstOrNull false
            !c.hasTransport(NetworkCapabilities.TRANSPORT_VPN) && (c.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || c.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET))
        }
    }

    fun opener(ctx: Context): (URL) -> URLConnection {
        val n = home(ctx)
        return { u -> n?.openConnection(u, java.net.Proxy.NO_PROXY) ?: u.openConnection(java.net.Proxy.NO_PROXY) }
    }

    /** Asks the whole network; the computers that answer within [ms]. Stops early at the one with [fp]. */
    fun find(ctx: Context, fp: String? = null, ms: Int = 2500): List<SyncWire.Computer> {
        val out = LinkedHashMap<String, SyncWire.Computer>()
        try {
            DatagramSocket().use { s ->
                try { home(ctx)?.bindSocket(s) } catch (_: IOException) {}
                s.broadcast = true
                val to = LinkedHashSet<InetAddress>()
                to += InetAddress.getByName("255.255.255.255")
                for (i in NetworkInterface.getNetworkInterfaces() ?: return emptyList()) for (a in i.interfaceAddresses) a.broadcast?.let { to += it }
                val call = SyncWire.CALL.toByteArray()
                val end = System.currentTimeMillis() + ms
                var next = 0L
                val buf = ByteArray(1024)
                while (System.currentTimeMillis() < end) {
                    if (System.currentTimeMillis() >= next) { // packets get lost: asked again
                        next = System.currentTimeMillis() + 700
                        for (a in to) try { s.send(DatagramPacket(call, call.size, a, SyncWire.PORT)) } catch (_: IOException) {}
                    }
                    s.soTimeout = 250
                    val p = DatagramPacket(buf, buf.size)
                    try { s.receive(p) } catch (_: SocketTimeoutException) { continue }
                    val c = SyncWire.answer(String(p.data, 0, p.length, Charsets.UTF_8), p.address.hostAddress?.substringBefore('%') ?: continue) ?: continue
                    out[c.fp] = c
                    if (c.fp == fp) break
                }
            }
        } catch (_: IOException) {}
        return out.values.toList()
    }
}

/** One sync, start to end; exists only while it runs. Nothing is deleted or replaced on either side. */
class SyncService : Service() {
    companion object {
        private const val CHANNEL = "pc_sync"
        private const val NOTIF = 4710
        private const val CANCEL = "cancel"
        private const val SPARE = 200L shl 20

        fun start(ctx: Context) { ctx.startForegroundService(Intent(ctx, SyncService::class.java)) }
        fun cancel(ctx: Context) { try { ctx.startService(Intent(ctx, SyncService::class.java).setAction(CANCEL)) } catch (_: IllegalStateException) {} }
    }

    @Volatile private var client: SyncWire.Client? = null
    @Volatile private var stopped = false
    private var worker: Thread? = null
    private var shown = 0L

    override fun onBind(i: Intent?) = null

    override fun onStartCommand(i: Intent?, flags: Int, startId: Int): Int {
        if (i?.action == CANCEL) {
            stopped = true
            client?.let { c -> Thread { c.cancel() }.start() }
            if (worker == null) stopSelf()
            return START_NOT_STICKY
        }
        SyncState.init(this)
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, tr("Sync with the computer", "Bilgisayarla eşitleme"), NotificationManager.IMPORTANCE_LOW).apply { setShowBadge(false) })
        try { startForeground(NOTIF, note(tr("Starting…", "Başlıyor…"), -1), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC) }
        catch (_: Exception) { // Android's daily limit for such work
            if (worker == null) { SyncState.done(this, tr("Android doesn't allow a sync right now. Try again later.", "Android şu an eşitlemeye izin vermiyor. Sonra yeniden deneyin."), false); stopSelf() }
            return START_NOT_STICKY
        }
        if (worker != null) return START_NOT_STICKY
        say(tr("Looking for the computer…", "Bilgisayar aranıyor…"))
        worker = Thread({
            val wake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "PlainMedia:sync").apply { setReferenceCounted(false); acquire(6 * 3600_000L) }
            @Suppress("DEPRECATION")
            val wifi = getSystemService(WifiManager::class.java).createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "PlainMedia:sync").apply { setReferenceCounted(false) }
            try {
                try { wifi.acquire() } catch (_: Exception) {}
                SyncState.done(this, run(), true)
            } catch (e: Exception) {
                SyncState.done(this, if (stopped) tr("Stopped. The next sync goes on from there.", "Durduruldu. Sonraki eşitleme kaldığı yerden sürer.") else reason(e), false)
            } finally {
                try { if (wifi.isHeld) wifi.release() } catch (_: Exception) {}
                try { wake.release() } catch (_: Exception) {}
                Handler(Looper.getMainLooper()).post { stopForeground(STOP_FOREGROUND_REMOVE); stopSelf() }
            }
        }, "pc-sync").apply { start() }
        return START_NOT_STICKY
    }

    override fun onTimeout(startId: Int, fgsType: Int) { stopped = true; client?.let { c -> Thread { c.cancel() }.start() }; stopSelf() }

    private fun reason(e: Exception): String = when {
        e is SyncWire.Refused && e.code == 401 -> tr("The computer doesn't know this phone any more. Connect it again.", "Bilgisayar bu telefonu artık tanımıyor. Yeniden bağlayın.")
        e is SyncWire.Refused -> e.message ?: "?"
        else -> tr("The connection was lost: ", "Bağlantı koptu: ") + (e.message ?: e.javaClass.simpleName)
    }

    private fun say(t: String, pct: Int = -1) {
        SyncState.say(t, pct)
        val now = System.currentTimeMillis()
        if (now - shown < 700) return
        shown = now
        getSystemService(NotificationManager::class.java).notify(NOTIF, note(t, pct))
    }

    private fun note(t: String, pct: Int): Notification = Notification.Builder(this, CHANNEL)
        .setSmallIcon(app.plain.download.R.drawable.yt_ic_notif)
        .setContentTitle(tr("Sync with the computer", "Bilgisayarla eşitleme")).setContentText(t)
        .setProgress(100, pct.coerceAtLeast(0), pct < 0).setOngoing(true).setOnlyAlertOnce(true).setShowWhen(false)
        .setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
        .setContentIntent(PendingIntent.getActivity(this, 0, Intent(this, SyncActivity::class.java), PendingIntent.FLAG_IMMUTABLE))
        .addAction(Notification.Action.Builder(null, tr("Stop", "Durdur"),
            PendingIntent.getService(this, 1, Intent(this, SyncService::class.java).setAction(CANCEL), PendingIntent.FLAG_IMMUTABLE)).build())
        .build()

    /** The computer at its last address, else wherever it is now. */
    private fun connect(): SyncWire.Client {
        val pc = SyncState.pc ?: throw IOException(tr("no computer is connected", "bağlı bilgisayar yok"))
        val open = SyncNet.opener(this)
        fun at(host: String, port: Int) = SyncWire.Client(host, port, pc.fp, pc.key, open)
        try { return at(pc.host, pc.port).also { it.hello() } } catch (_: IOException) {}
        val c = SyncNet.find(this, pc.fp, 5000).firstOrNull { it.fp == pc.fp } ?: throw SyncWire.Refused(0,
            tr("“${pc.name}” was not found. Plain Media must be open there, with “Sync with the phone” on, on the same network.",
                "“${pc.name}” bulunamadı. Orada Plain Media açık, “Telefonla eşitle” etkin ve aynı ağda olmalı."))
        SyncState.connect(this, SyncState.Pc(pc.name, c.host, c.port, pc.fp, pc.key))
        return at(c.host, c.port).also { it.hello() }
    }

    private fun run(): String {
        val c = connect()
        client = c
        if (stopped) throw IOException("stopped")
        say(tr("Comparing the songs…", "Şarkılar karşılaştırılıyor…"))
        val mine = songs()
        var plan = c.plan(mine)
        val ids = mine.associateBy { it.id }
        val put = plan.put.mapNotNull { ids[it] }
        val total = (plan.get.sumOf { it.size } + put.sumOf { it.size }).coerceAtLeast(1)
        var count = plan.get.size + put.size
        var moved = 0L; var n = 0; var sent = 0; var got = 0; var merged = 0
        val failed = ArrayList<String>()

        /** One song; a song that can't be copied is named at the end, a lost connection ends the sync. */
        fun one(title: String, size: Long, arrow: String, work: ((Long) -> Unit) -> Unit): Boolean {
            n++
            val start = moved
            fun show(b: Long) = say("$arrow $n/$count · $title", ((start + b) * 100 / total).toInt().coerceIn(0, 100))
            show(0)
            var tries = 0
            while (true) {
                if (stopped) throw IOException("stopped")
                try { work(::show); moved = start + size; return true }
                catch (e: SyncWire.Refused) { if (e.code == 401) throw e; failed += "$title: ${e.message}"; break }
                catch (e: FileTrouble) { failed += "$title: ${e.message}"; break }
                catch (e: IOException) {
                    if (stopped) throw e
                    if (tries++ >= 2) { failed += "$title: ${e.message}"; break }
                    Thread.sleep(1500L * tries)
                    c.hello() // gone for good: this throws, and the next sync goes on from here
                }
            }
            moved = start + size
            return false
        }
        for (s in put) {
            var new = true
            if (one(s.title, s.size, "→") { p -> new = send(c, s, p) }) { if (new) sent++ else merged++ }
        }
        merged += plan.same
        if (plan.check > 0) {
            say(tr("Comparing the songs…", "Şarkılar karşılaştırılıyor…"))
            plan = c.plan(mine, again = true)
            count = put.size + plan.get.size
        }
        for (o in plan.get) if (one(o.title, o.size, "←") { p -> receive(c, o, p) }) got++

        say(tr("Artists and albums from YouTube…", "Sanatçı ve albümler YouTube'dan alınıyor…"))
        c.finish(songs())
        var st: SyncWire.State
        while (true) {
            st = c.state()
            if (!st.busy) break
            if (stopped) throw IOException("stopped")
            say(tr("Artists and albums from YouTube", "Sanatçı ve albümler YouTube'dan alınıyor") + if (st.of > 0) " · ${st.done}/${st.of}" else "…", if (st.of > 0) st.done * 100 / st.of else -1)
            Thread.sleep(1000)
        }
        val lib = Library.index.byId
        if (st.error == null) PcSync.save(this, st.names.mapNotNull { (id, artist, album) -> lib[id]?.let { PcSync.Name(id, it.path, it.size, artist, album) } })
        Library.load(this)
        val lines = arrayListOf(tr("$sent songs went to the computer, $got came; $merged were on both sides already.", "$sent şarkı bilgisayara gitti, $got şarkı geldi; $merged şarkı zaten iki tarafta da vardı."))
        st.error?.let { lines += tr("The album names could not be worked out: ", "Albüm adları çıkarılamadı: ") + it }
        if (failed.isNotEmpty()) lines += tr("${failed.size} could not be copied:\n", "${failed.size} şarkı kopyalanamadı:\n") + failed.take(20).joinToString("\n")
        return lines.joinToString("\n\n")
    }

    private class FileTrouble(msg: String) : IOException(msg)

    /** Every song of the Music tab but videos and Plain Media's own cache, and those that came from the computer and are no song to the tab. */
    private fun songs(): List<SyncWire.PhoneSong> {
        if (!Library.hasPermission(this)) throw SyncWire.Refused(0, tr("Music needs its permission first: open the Music tab.", "Önce Müzik izni gerekli: Müzik sekmesini açın."))
        val lib = Library.load(this)
        val vids = HashMap<Long, String>()
        try {
            for ((k, u) in LinkedPlaylists.savedUris(File(filesDir, LinkedPlaylists.SAVED).readText()))
                if (k.endsWith(":A")) u.substringAfterLast('/').toLongOrNull()?.let { vids[it] = k.substringBeforeLast(':') }
        } catch (_: IOException) {}
        val out = lib.songs.filter { !it.isVideo && !it.cached }.mapTo(ArrayList()) { s ->
            SyncWire.PhoneSong(s.id, s.path, s.size, s.title, s.artist.ifBlank { s.inferredArtist ?: "" }, s.album, ((s.durationMs + 500) / 1000).toInt(), vids[s.id] ?: "", s.dateAdded, SyncState.mark(s.id))
        }
        for ((id, k) in SyncState.marks()) if (id !in lib.byId) contentResolver.query(ContentUris.withAppendedId(Saver.collection(Kind.AUDIO), id),
            arrayOf(MediaStore.MediaColumns.RELATIVE_PATH, MediaStore.MediaColumns.DISPLAY_NAME, MediaStore.MediaColumns.SIZE), null, null, null)?.use { q ->
            if (q.moveToFirst()) out += SyncWire.PhoneSong(id, (q.getString(0) ?: "") + q.getString(1), q.getLong(2), q.getString(1).substringBeforeLast('.'), "", "", 0, vids[id] ?: "", 0, k)
        }
        return out
    }

    private fun send(c: SyncWire.Client, s: SyncWire.PhoneSong, progress: (Long) -> Unit): Boolean {
        val fd = try { contentResolver.openFileDescriptor(Library.uri(s.id), "r") } catch (_: Exception) { null } ?: throw FileTrouble(tr("can't be read", "okunamıyor"))
        return fd.use { f -> java.io.FileInputStream(f.fileDescriptor).use { c.put(s, f.statSize, it, progress) } }
    }

    private fun receive(c: SyncWire.Client, o: SyncWire.Offer, progress: (Long) -> Unit) {
        if (StatFs(android.os.Environment.getExternalStorageDirectory().path).availableBytes < o.size + SPARE) throw FileTrouble(tr("not enough space on the phone", "telefonda yer yok"))
        val cr = contentResolver
        val ext = o.name.substringAfterLast('.')
        val name = Naming.unique(o.name.substringBeforeLast('.'), ext, Saver.takenNames(cr, Kind.AUDIO, o.dir))
        val uri = try { Saver.create(cr, Kind.AUDIO, o.dir, name, MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext) ?: "audio/mpeg", o.title) }
            catch (e: Exception) { throw FileTrouble(e.message ?: tr("can't be saved", "kaydedilemiyor")) }
        try {
            (cr.openFileDescriptor(uri, "w") ?: throw FileTrouble(tr("can't be saved", "kaydedilemiyor"))).use { f -> FileOutputStream(f.fileDescriptor).use { c.get(o, it, progress) } }
            Saver.publish(cr, uri)
        } catch (e: Exception) { Saver.discard(cr, uri); throw e }
        SyncState.came(this, ContentUris.parseId(uri), o.k)
        if (o.vid.isNotEmpty() && Store.savedUri(o.vid, Kind.AUDIO) == null) Store.setSaved(o.vid, Kind.AUDIO, uri.toString()) // "downloaded" in the Youtube tab too
    }
}
