package app.trekmap.trail

import app.plain.theme.PlainTheme
import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.text.TextUtils
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import app.plain.hub.Hub
import app.plain.lang.PlainLang
import app.plain.lang.tr
import app.plain.ui.Ic
import app.plain.ui.Sheet
import java.io.File
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import kotlin.concurrent.thread

/**
 * The Heatmap tab: a street map under fog, clear only around the places you've been on the chosen day, week or month
 * (or ever). Runs in the ":heat" process, apart from the city maps and from a trail recording.
 *
 * Streets are downloaded only after a tap on "Load streets", for the part of the map being looked at, over Wi-Fi, until
 * the tab is left; what was loaded stays on the phone and shows offline.
 */
class HeatActivity : Activity() {
    companion object {
        private const val RC_PERMS = 1
        private const val RC_BG = 2
        private const val RC_EXPORT = 3
        private const val RC_IMPORT = 4
        private const val ACCENT = 0xFF26C6DA.toInt()
        private val LABEL get() = PlainTheme.tone(0xFF747474.toInt())
        private const val STREETS_MAX_BYTES = 150L shl 20
        private const val STREETS_OLD_MS = 90L * 24 * 3600_000
        /** openstreetmap.org asks apps to name themselves. */
        private val UA = mapOf("User-Agent" to "PlainMaps/3 (personal Android map; loads viewed tiles only)")
    }

    private lateinit var root: File
    private lateinit var map: MapView
    private lateinit var provider: TileProvider
    private lateinit var wifi: Net.WifiWatcher
    private lateinit var fog: Fog
    private lateinit var title: TextView
    private lateinit var sub: TextView
    private lateinit var prev: TextView
    private lateinit var next: TextView
    private lateinit var track: TextView
    private lateinit var streets: TextView
    private val spanTabs = ArrayList<TextView>()
    private val prefs by lazy { getSharedPreferences("heat", MODE_PRIVATE) }

    private var span = Span.DAY
    private var day: LocalDate = LocalDate.now()
    private var bounds: BBox? = null
    private var fitted = false
    private var loadNo = 0
    @Volatile private var loading = false
    @Volatile private var failUntil = 0L

    override fun onCreate(savedInstanceState: Bundle?) {
        PlainLang.init(this)
        super.onCreate(savedInstanceState)
        root = Heat.root(this)
        if (Build.VERSION.SDK_INT >= 30) {
            @Suppress("DEPRECATION")
            window.setDecorFitsSystemWindows(false)
        }
        span = Span.entries.firstOrNull { it.name == prefs.getString("span", null) } ?: Span.DAY
        savedInstanceState?.getString("day")?.let { try { day = LocalDate.parse(it) } catch (_: Exception) {} }
        fog = Fog(resources.displayMetrics.density)
        wifi = Net.WifiWatcher(this) { runOnUiThread { map.invalidate() } }
        provider = TileProvider(2, 32 shl 20) { _, z, x, y -> tile(z, x, y) }
        map = MapView(this).apply {
            bg = C.BG
            layer = Layer.STREETS
            provider = this@HeatActivity.provider
            tileFilter = darkStreets()
            attribution = Layer.STREETS.attribution
            fog = this@HeatActivity.fog
        }
        val c = prefs.getString("view", null)?.split(',')?.mapNotNull { it.toDoubleOrNull() }
        if (c?.size == 3) map.centerOn(c[0], c[1], c[2]) else map.centerOn(39.0, 35.0, 5.0)
        setContentView(Hub.wrap(this, "heat", buildUi(), Hub.Style.FULL))
        thread(isDaemon = true) { try { pruneStreets() } catch (_: Exception) {} }
    }

    override fun onSaveInstanceState(o: Bundle) {
        super.onSaveInstanceState(o)
        o.putString("day", day.toString())
    }

    override fun onStart() {
        super.onStart()
        HeatService.ensure(this, visible = true)
        updateButtons()
        load()
    }

    override fun onStop() {
        setLoading(false)
        prefs.edit().putString("view", "${Geo.lat(map.cy)},${Geo.lon(map.cx)},${map.zoom}").apply()
        super.onStop()
    }

    override fun onDestroy() {
        if (::provider.isInitialized) provider.shutdown()
        super.onDestroy()
    }

    // ------------------------------------------------------------------ screen
    private fun buildUi(): View {
        val frame = FrameLayout(this).apply { setBackgroundColor(C.BG) }
        frame.addView(map, lpF(MATCH, MATCH, Gravity.TOP))
        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = outline(dpf(12), fill = C.PANEL)
            setPadding(dp(6), dp(6), dp(6), dp(6))
            isClickable = true // taps on the panel don't reach the map
        }
        // period: ‹ Thursday, 24 December ›
        prev = arrow("‹", tr("Earlier", "Önceki")) { step(-1) }
        next = arrow("›", tr("Later", "Sonraki")) { step(1) }
        title = text("", 15f, Sheet.TEXT, bold = true).apply { gravity = Gravity.CENTER; isSingleLine = true; ellipsize = TextUtils.TruncateAt.END }
        sub = text("", 12.5f, LABEL).apply { gravity = Gravity.CENTER; isSingleLine = true; ellipsize = TextUtils.TruncateAt.END }
        val mid = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            background = ripple(outline(dpf(10), stroke = 0))
            // tap: show this period's places; hold: back to today
            setOnClickListener { bounds?.let { map.fit(it) } }
            setOnLongClickListener { day = LocalDate.now(); load(); true }
            addView(title, lpL(MATCH, WRAP)); addView(sub, lpL(MATCH, WRAP))
        }
        panel.addView(LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            addView(prev, lpL(dp(48), dp(48))); addView(mid, lpL(0, dp(48), 1f)); addView(next, lpL(dp(48), dp(48)))
        }, lpL(MATCH, WRAP))
        // span
        panel.addView(LinearLayout(this).apply {
            for (s in Span.entries) {
                val v = pill(when (s) {
                    Span.DAY -> tr("Day", "Gün"); Span.WEEK -> tr("Week", "Hafta"); Span.MONTH -> tr("Month", "Ay"); Span.ALL -> tr("All", "Tümü")
                }) { if (span != s) { span = s; prefs.edit().putString("span", s.name).apply(); load() } }
                spanTabs += v
                addView(v, lpL(0, dp(44), 1f).apply { setMargins(dp(3), dp(3), dp(3), dp(3)) })
            }
        }, lpL(MATCH, WRAP))
        // tracking, streets, menu
        track = pill("") { setTracking(!Heat.isOn(root)) }
        streets = pill("") { setLoading(!loading) }
        panel.addView(LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            addView(track, lpL(0, dp(44), 1f).apply { setMargins(dp(3), dp(3), dp(3), dp(3)) })
            addView(streets, lpL(0, dp(44), 1f).apply { setMargins(dp(3), dp(3), dp(3), dp(3)) })
            addView(arrow("⋮", tr("Menu", "Menü")) { menu() }, lpL(dp(44), dp(44)))
        }, lpL(MATCH, WRAP))
        val lp = lpF(MATCH, WRAP, Gravity.BOTTOM).apply { setMargins(dp(8), 0, dp(8), dp(8)) }
        frame.addView(panel, lp)
        panel.addOnLayoutChangeListener { _, _, t, _, _, _, _, _, _ ->
            val pad = frame.height - t
            if (map.padBottom != pad) { map.padBottom = pad; map.invalidate() }
        }
        frame.setOnApplyWindowInsetsListener { _, ins ->
            val l: Int; val r: Int; val b: Int
            if (Build.VERSION.SDK_INT >= 30) {
                val i = ins.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout()); l = i.left; r = i.right; b = i.bottom
            } else {
                @Suppress("DEPRECATION") run { l = ins.systemWindowInsetLeft; r = ins.systemWindowInsetRight; b = ins.systemWindowInsetBottom }
            }
            lp.setMargins(dp(8) + l, 0, dp(8) + r, dp(8) + b)
            panel.layoutParams = lp
            ins
        }
        return frame
    }

    private fun arrow(s: String, desc: String, fn: () -> Unit) = text(s, 24f, Sheet.TEXT).apply {
        gravity = Gravity.CENTER
        includeFontPadding = false
        contentDescription = desc
        background = ripple(outline(dpf(10), stroke = 0))
        setOnClickListener { fn() }
    }

    private fun pill(s: String, fn: () -> Unit) = text(s, 14f, Sheet.TEXT, bold = true).apply {
        gravity = Gravity.CENTER
        isSingleLine = true
        ellipsize = TextUtils.TruncateAt.END
        setPadding(dp(6), 0, dp(6), 0)
        setOnClickListener { fn() }
    }

    private fun mark(v: TextView, on: Boolean) {
        v.background = ripple(outline(dpf(20), if (on) ACCENT else C.LINE))
        v.setTextColor(if (on) ACCENT else Sheet.TEXT)
    }

    private fun updateButtons() {
        val on = Heat.isOn(root)
        track.text = if (on) tr("Tracking on", "Takip açık") else tr("Tracking off", "Takip kapalı")
        mark(track, on)
        streets.text = if (loading) tr("Streets on", "Sokaklar açık") else tr("Load streets", "Sokakları yükle")
        mark(streets, loading)
        spanTabs.forEachIndexed { i, v -> mark(v, Span.entries[i] == span); v.isSelected = Span.entries[i] == span }
    }

    // ------------------------------------------------------------------ period
    private fun step(n: Long) {
        val d = span.step(day, n)
        if (span.start(d) > LocalDate.now()) return
        day = d
        load()
    }

    private fun label(): String {
        val a = span.start(day); val b = span.end(day); val now = LocalDate.now()
        fun f(p: String, d: LocalDate) = d.format(DateTimeFormatter.ofPattern(p, PlainLang.locale))
        return when (span) {
            Span.DAY -> when (day) {
                now -> tr("Today", "Bugün") + " · " + f("d MMMM", day)
                now.minusDays(1) -> tr("Yesterday", "Dün") + " · " + f("d MMMM", day)
                else -> f(if (day.year == now.year) "EEEE, d MMMM" else "d MMMM yyyy", day)
            }
            Span.WEEK -> f(if (a.month == b.month) "d" else "d MMM", a) + " – " + f(if (b.year == now.year) "d MMM" else "d MMM yyyy", b)
            Span.MONTH -> f("LLLL yyyy", a)
            Span.ALL -> tr("Everywhere you've been", "Gittiğiniz her yer")
        }
    }

    private fun load() {
        updateButtons()
        title.text = label()
        val fixed = span == Span.ALL
        prev.visibility = if (fixed) View.INVISIBLE else View.VISIBLE
        next.visibility = prev.visibility
        val last = !fixed && span.end(day) >= LocalDate.now()
        next.isEnabled = !last
        next.setTextColor(if (last) C.LINE else Sheet.TEXT)
        val no = ++loadNo
        val s = span; val a = s.start(day); val b = s.end(day)
        thread {
            val fixes = Heat.read(root, a, b)
            val spots = Fog.spots(fixes)
            val box = if (fixes.isEmpty()) null
                else BBox(fixes.minOf { it.lon }, fixes.minOf { it.lat }, fixes.maxOf { it.lon }, fixes.maxOf { it.lat }).pad(400.0)
            val line = describe(s, fixes)
            runOnUiThread {
                if (no != loadNo || isDestroyed) return@runOnUiThread
                fog.spots = spots
                bounds = box
                sub.text = line
                // move the map only when this period has nothing where it's looking (or on the first show)
                if (box != null && (!fitted || !box.intersects(map.visibleBBox()))) map.fit(box)
                if (box != null) fitted = true
                map.invalidate()
            }
        }
    }

    /** "08:12 – 19:40 · 34 points" for a day; "5 days · 210 points" for longer. */
    private fun describe(s: Span, fixes: List<Heat.Fix>): String {
        if (fixes.isEmpty()) return if (Heat.isOn(root)) tr("Nothing here yet", "Henüz bir şey yok") else tr("Nothing here · tracking is off", "Kayıt yok · takip kapalı")
        val n = fixes.size
        val pts = if (n == 1) tr("1 point", "1 nokta") else tr("$n points", "$n nokta")
        fun hm(f: Heat.Fix) = Instant.ofEpochMilli(f.t).atOffset(ZoneOffset.ofTotalSeconds(f.offsetMin * 60)).format(DateTimeFormatter.ofPattern("HH:mm"))
        if (s == Span.DAY) return hm(fixes.first()) + (if (n > 1) " – " + hm(fixes.last()) else "") + " · " + pts
        val days = fixes.distinctBy { it.day }.size
        return (if (days == 1) tr("1 day", "1 gün") else tr("$days days", "$days gün")) + " · " + pts
    }

    // ------------------------------------------------------------------ streets
    /** Light street tiles turned into dark ones: inverted, then the hues turned back (water stays blue). */
    private fun darkStreets() = ColorMatrixColorFilter(ColorMatrix(floatArrayOf(
        -0.574f, 1.430f, 0.144f, 0f, 0f,
        0.426f, 0.430f, 0.144f, 0f, 0f,
        0.426f, 1.430f, -0.856f, 0f, 0f,
        0f, 0f, 0f, 1f, 0f)).apply {
        preConcat(ColorMatrix(floatArrayOf(-1f, 0f, 0f, 0f, 255f, 0f, -1f, 0f, 0f, 255f, 0f, 0f, -1f, 0f, 255f, 0f, 0f, 0f, 1f, 0f)))
    })

    private fun streetsDir() = File(root, "streets")

    private fun setLoading(on: Boolean) {
        if (on == loading) return
        loading = on
        if (on) {
            failUntil = 0L
            provider.clearMissing()
            wifi.start()
            map.postDelayed({ if (loading && wifi.current == null) toast(tr("Streets load over Wi-Fi only. They start as soon as it's connected.",
                "Sokaklar yalnızca Wi-Fi ile yüklenir. Bağlanınca kendiliğinden başlar.")) }, 1500)
        } else wifi.stop()
        updateButtons()
        map.invalidate()
    }

    private fun tile(z: Int, x: Int, y: Int): ByteArray? {
        val f = File(streetsDir(), "$z/$x/$y.png")
        val have = f.exists()
        val old = have && System.currentTimeMillis() - f.lastModified() > STREETS_OLD_MS
        val net = if (loading) wifi.current else null
        if (net != null && (!have || old) && System.currentTimeMillis() >= failUntil) {
            try {
                val data = Net.get(net, Layer.STREETS.url(z, x, y), UA)
                try {
                    f.parentFile?.mkdirs()
                    val tmp = File(f.path + ".tmp${Thread.currentThread().id}")
                    tmp.writeBytes(data)
                    if (!tmp.renameTo(f)) tmp.delete()
                } catch (_: Exception) {} // storage full: shown now, just not kept
                return data
            } catch (e: Net.Http) {
                if (e.code == 404) return TileProvider.EMPTY
                failUntil = System.currentTimeMillis() + 30_000L // busy or refusing: leave the server alone for a while
            } catch (_: Exception) {
                failUntil = System.currentTimeMillis() + 5_000L
                map.postDelayed({ map.invalidate() }, 5_500L)
            }
        }
        return if (have) f.readBytes() else null
    }

    /** Keeps the saved streets within their size limit, oldest out first. */
    private fun pruneStreets() {
        val files = streetsDir().walkTopDown().filter { it.isFile }.toList()
        var size = files.sumOf { it.length() }
        if (size <= STREETS_MAX_BYTES) return
        for (f in files.sortedBy { it.lastModified() }) {
            size -= f.length()
            f.delete()
            if (size <= STREETS_MAX_BYTES * 8 / 10) break
        }
    }

    // ------------------------------------------------------------------ tracking
    private fun setTracking(on: Boolean) {
        if (!on) {
            Heat.setOn(root, false)
            HeatService.stop(this)
            load()
            return
        }
        if (!HeatService.hasPermission(this)) {
            val p = arrayListOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
            if (Build.VERSION.SDK_INT >= 33) p += Manifest.permission.POST_NOTIFICATIONS
            requestPermissions(p.toTypedArray(), RC_PERMS)
            return
        }
        Heat.setOn(root, true)
        HeatService.ensure(this, visible = true)
        load()
        if (!HeatService.hasBackground(this) && !prefs.getBoolean("askedBg", false)) askBackground()
    }

    private fun askBackground() {
        AlertDialog.Builder(this)
            .setTitle(tr("Keep tracking by itself", "Takip kendiliğinden sürsün"))
            .setMessage(tr("After the phone restarts, or if HiOS closes the app, tracking can only go on by itself with location set to “Allow all the time”. " +
                "Without it, tracking goes on when you next open Plain Maps.",
                "Telefon yeniden başlayınca ya da HiOS uygulamayı kapatınca takip ancak konum izni “Her zaman izin ver” ise kendiliğinden sürer. " +
                    "Bu olmadan takip, Plain Maps'i bir sonraki açışınızda sürer."))
            .setPositiveButton(tr("Set it", "Ayarla")) { _, _ ->
                prefs.edit().putBoolean("askedBg", true).apply()
                if (Build.VERSION.SDK_INT >= 29) requestPermissions(arrayOf(Manifest.permission.ACCESS_BACKGROUND_LOCATION), RC_BG)
            }
            .setNegativeButton(tr("No thanks", "Hayır, kalsın")) { _, _ -> prefs.edit().putBoolean("askedBg", true).apply() }
            .show()
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != RC_PERMS) return
        if (HeatService.hasPermission(this)) setTracking(true)
        else if (permissions.isNotEmpty()) toast(tr("The heatmap needs the Precise location permission.", "Isı haritası için Hassas konum izni gerekir."))
    }

    // ------------------------------------------------------------------ menu
    private fun menu() {
        val s = Sheet(this, ACCENT).header(tr("Heatmap", "Isı haritası"),
            tr("Checks where you are every 5 minutes while you move and rests while you don't. A trail recording fills it in detail.",
                "Hareket ederken 5 dakikada bir yerinize bakar, durunca dinlenir. Rota kaydı ayrıntılı olarak eklenir."))
        val bg = HeatService.hasBackground(this)
        val pm = getSystemService(PowerManager::class.java)
        val free = pm.isIgnoringBatteryOptimizations(packageName)
        if (!bg || !free) {
            s.section(tr("Keep it running", "Çalışmaya devam etsin"))
            if (!bg) s.item(Ic.PLACE, tr("Go on after a restart", "Yeniden başlatınca sürsün"),
                tr("Needs location “Allow all the time”", "Konum için “Her zaman izin ver” gerekir"), more = true) { askBackground() }
            if (!free) s.item(Ic.BATTERY, tr("Don't let Android stop it", "Android durdurmasın"),
                tr("Leaves the app out of battery optimisation", "Uygulamayı pil optimizasyonunun dışında tutar"), more = true) {
                try { startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName"))) } catch (_: Exception) {}
            }
        }
        s.section(tr("History", "Geçmiş"))
            .item(Ic.UPLOAD, tr("Export", "Dışa aktar"), tr("One file with every place and time. Uninstalling the app erases the history on the phone.",
                "Her yer ve saat tek dosyada. Uygulamayı kaldırmak telefondaki geçmişi siler.")) {
                pick(Intent(Intent.ACTION_CREATE_DOCUMENT).setType("text/csv").putExtra(Intent.EXTRA_TITLE, "plain-heatmap-${LocalDate.now()}.csv"), RC_EXPORT)
            }
            .item(Ic.RESTORE, tr("Import", "İçe aktar"), tr("Adds an exported file to what's here", "Dışa aktarılan dosyayı buradakilere ekler")) {
                pick(Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*"), RC_IMPORT)
            }
            .note(tr("Places and times stay on this phone. Load streets asks openstreetmap.org for the part of the map you look at.",
                "Yerler ve saatler bu telefonda kalır. Sokakları yükle, baktığınız harita parçasını openstreetmap.org'dan ister."))
            .show()
    }

    private fun pick(i: Intent, rc: Int) {
        try { startActivityForResult(i.addCategory(Intent.CATEGORY_OPENABLE), rc) }
        catch (_: Exception) { toast(tr("No file picker available", "Dosya seçici bulunamadı")) }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        val uri = data?.data
        if (resultCode != RESULT_OK || uri == null || (requestCode != RC_EXPORT && requestCode != RC_IMPORT)) return
        thread {
            val msg = try {
                if (requestCode == RC_EXPORT) {
                    contentResolver.openOutputStream(uri, "wt")!!.use { Heat.export(root, it) }
                    tr("Heatmap exported", "Isı haritası dışa aktarıldı")
                } else {
                    val n = contentResolver.openInputStream(uri)!!.use { Heat.import(root, it) }
                    if (n < 0) tr("This isn't an exported heatmap", "Bu, dışa aktarılmış bir ısı haritası değil")
                    else tr("$n points added", "$n nokta eklendi")
                }
            } catch (e: Exception) { tr("Didn't work: ${e.message}", "Olmadı: ${e.message}") }
            runOnUiThread { toast(msg); if (!isDestroyed) load() }
        }
    }
}
