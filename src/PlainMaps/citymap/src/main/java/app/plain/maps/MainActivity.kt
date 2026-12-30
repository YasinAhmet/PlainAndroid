package app.plain.maps

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.Editable
import android.text.TextWatcher
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import app.plain.hub.Hub
import app.plain.lang.PlainLang
import app.plain.lang.tr
import app.plain.ui.Ic
import app.plain.ui.Sheet
import java.util.Calendar
import java.util.concurrent.Executors

/** The map with a card for every city. [City.id] is the card in use; its database is [store]. */
class MainActivity : Activity() {
    // ------------------------------------------------------------------ screens in the bottom sheet
    sealed class Screen {
        /** Shows something of the active city: closed when another city becomes active. */
        open val ofCity get() = true
        /** A page of the fishing guide: it has a way forward too, after going back. */
        open val guide get() = false
        /** How far it was scrolled when another page was opened. */
        var scroll = 0

        class Area(val lat: Double, val lon: Double, val r: Double) : Screen()
        /** [mine]: the saved place it was opened from. */
        class StopS(val id: Int, val mine: String? = null) : Screen()
        class LineS(var variant: Int, var focus: Int, var timetable: Boolean = false, var day: Int = 0, var notes: Boolean = false) : Screen()
        class PlaceS(val id: Long, val mine: String? = null) : Screen()
        /** A typed search, or a saved query pack ([pack] = its name, [q] unused). */
        class Search(val q: String, val pack: String? = null) : Screen()
        object Settings : Screen() { override val ofCity get() = false }
        object Welcome : Screen()
        /** The route finder: from/to and, once both are set, the best options. */
        object Route : Screen()
        class Legs(val q: JourneyPages.Asked, val j: Journeys.Journey) : Screen()
        /** One of the user's places, and all of them. */
        class Mine(val id: String) : Screen() { override val ofCity get() = false }
        object Mines : Screen() { override val ofCity get() = false }
        /** Fishing mode: a water (NaN = opened from a list, not by a tap), a fish, all waters. */
        class WaterS(val id: String, val lat: Double = Double.NaN, val lon: Double = Double.NaN, val depth: Float = 0f) : Screen() { override val ofCity get() = false; override val guide get() = true }
        class FishS(val id: String, val lat: Double, val lon: Double, val depth: Float = 0f) : Screen() { override val ofCity get() = false; override val guide get() = true }
        object Waters : Screen() { override val ofCity get() = false; override val guide get() = true }
        /** The guide's index ("guide"), a group ("fish", "bait" …) or an article. [query]: typed in the index. */
        class Wiki(val id: String, var query: String = "") : Screen() { override val ofCity get() = false; override val guide get() = true }
        /** What to try, [day]s from today. */
        class Advise(var day: Int = 0) : Screen() { override val ofCity get() = false; override val guide get() = true }
        class Cam(val spot: Cameras.Spot, var at: Int = 0, var ok: Boolean = false) : Screen() { override val ofCity get() = false }
    }

    /** A chosen point (route start or destination). */
    class Pt(val lat: Double, val lon: Double, val name: String)

    /** A city's database and its tile painter; the same index as the map's cards. */
    private class CityData(val def: City.Def, val store: Store, val renderer: TileRenderer) {
        /** Of the data file that is open; -1 = not looked at yet. */
        @Volatile var stamp = -1L
    }

    private lateinit var data: List<CityData>
    internal val store get() = data[map.active].store
    private val renderer get() = data[map.active].renderer
    private lateinit var tiles: Tiles
    internal lateinit var map: MapView
    private val placePages = PlacePages(this)
    internal val journeyPages = JourneyPages(this)
    internal val fishPages = FishPages(this)
    internal val wikiPages = WikiPages(this)
    internal val advicePages = AdvicePages(this)
    private val prefs get() = getSharedPreferences("app", MODE_PRIVATE)
    private lateinit var gps: Gps
    private val bg = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    internal var token = 0
        private set

    private lateinit var ui: FrameLayout
    private lateinit var topBar: LinearLayout
    private lateinit var search: EditText
    private lateinit var clearSearch: Icon
    private lateinit var packsBtn: Icon
    /** Search filters. They last for one search session and start from "everything" each time. */
    private var searchKinds = Store.Kinds.ALL
    private var searchCats: Set<Int>? = null
    private lateinit var gpsBtn: Icon
    private lateinit var fishBtn: Icon
    private lateinit var sheet: CappedLinear
    private lateinit var sheetHandle: View
    private lateinit var sheetHead: LinearLayout
    private lateinit var sheetBack: Icon
    private lateinit var sheetForward: Icon
    private lateinit var sheetTitle: LinearLayout
    internal lateinit var sheetBody: LinearLayout
    private lateinit var sheetScroll: ScrollView
    /** Controls that stay put above the scrolling body (the line screen's strip and notices); emptied on every render. */
    private lateinit var sheetPinned: LinearLayout
    private val stack = ArrayList<Screen>()
    /** What "back" was pressed on, the nearest last; a newly opened page clears it. */
    private val ahead = ArrayList<Screen>()
    private var expanded = false
    private var gotFix = false

    /** The active city's sync, as last looked at. */
    private var sync = SyncState.Of()
    private val tick = object : Runnable {
        override fun run() { lookAtSyncs(); main.postDelayed(this, 1000) }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        PlainLang.init(this)
        super.onCreate(savedInstanceState)
        reopenSettings = savedInstanceState?.getBoolean("lang_settings") == true
        edgeToEdge()
        map = MapView(this)
        val dens = resources.displayMetrics.density
        data = City.all.mapIndexed { i, d ->
            val st = Store(java.io.File(City.files(this, d.id), "data.db"), d.id == "istanbul", { bundledTimes(d.id) }) { bundledDolmus(d.id) }
            CityData(d, st, TileRenderer(i, st, dens, map.tilePx))
        }
        tiles = Tiles(2, (Runtime.getRuntime().maxMemory() / 5).toInt().coerceIn(24 shl 20, 96 shl 20)) { i, z, x, y ->
            data[i].let { if (it.store.ready) it.renderer.render(z, x, y) else null }
        }
        map.tiles = tiles
        Style.load(prefs)
        // the city the notification of a sync, or the last use, left the map on
        val seen = prefs.getString("board", null)?.split(',')
        val start = (intent?.getStringExtra("city") ?: seen?.firstOrNull() ?: "istanbul").let { id -> data.indexOfFirst { it.def.id == id }.coerceAtLeast(0) }
        City.id = data[start].def.id
        map.setCards(data.map { d -> Card(d.def.id, d.def.label, norm(d.def.area, true)) }, start)
        map.maySwitch = { journeyPages.picking == 0 && stack.none { it.ofCity } }
        map.onActive = { i -> cityChanged(i) }
        map.onMark = { m -> markTapped(m) }
        map.fliesOnTap = { i -> !(Style.fishing && data[i].store.ready) }
        gps = Gps(this) { l ->
            val at = map.cardOf(l.latitude, l.longitude)
            // following moves the map only inside the city it is on
            if (map.follow && at != map.active) { if (at >= 0) map.activate(at) else map.follow = false }
            map.setMe(l.latitude, l.longitude, l.accuracy, l.time.coerceAtMost(System.currentTimeMillis()))
            rememberFix(l.latitude, l.longitude, l.accuracy, l.time)
            if (!gotFix) {
                gotFix = true
                if (at >= 0) {
                    map.activate(at)
                    map.follow = true
                    map.centerOn(l.latitude, l.longitude, maxOf(map.zoom, 16.0))
                } else toast(tr("You are outside the cities on the map", "Haritadaki şehirlerin dışındasınız"))
            }
            updateGpsBtn()
        }
        buildUi()
        map.cx = Geo.mx(City.centerLon); map.cy = Geo.my(City.centerLat)
        // a NaN or out-of-range value (a bad write) would leave the map stuck on nothing at every start
        seen?.drop(1)?.mapNotNull { it.toDoubleOrNull() }?.takeIf { seen[0] == City.id && it.size == 3 && it.all { v -> v.isFinite() } }
            ?.takeIf { it[0] in 0.0..1.0 && it[1] in 0.0..1.0 }?.let {
                map.cx = it[0]; map.cy = it[1]; map.zoom = it[2].coerceIn(MapView.MIN_Z, MapView.MAX_Z)
            }
        // the last known position, kept across restarts (drawn grey once it is over a minute old)
        prefs.getString("fix", null)?.split(',')?.mapNotNull { it.toDoubleOrNull() }?.takeIf { it.size == 4 && it.all { v -> v.isFinite() } }
            ?.takeIf { it[0] in -90.0..90.0 && it[1] in -180.0..180.0 }?.let {
                map.setMe(it[0], it[1], it[2].toFloat().coerceAtLeast(0f), it[3].toLong().coerceAtMost(System.currentTimeMillis()))
            }
        // the first time: all cities at once
        if (seen == null && intent?.getStringExtra("city") == null) map.post { map.showAll() }
        for (i in data.indices.sortedBy { it != start }) openStore(i)
        marksChanged()
        if (prefs.getBoolean("l_fish", false)) setFishing(true)
        if (prefs.getBoolean("l_cams", false)) loadCameras()
    }

    override fun onNewIntent(i: Intent) {
        super.onNewIntent(i)
        val k = data.indexOfFirst { it.def.id == i.getStringExtra("city") }
        if (k >= 0) { map.activate(k); map.showCard(k); show(Screen.Settings, replaceAll = true) }
    }

    internal fun toast(m: String) = android.widget.Toast.makeText(this, m, android.widget.Toast.LENGTH_LONG).show()

    /** A city's box as normalised x0, y0, x1, y1. [room]: a city without data gets a card big enough to read and tap. */
    private fun norm(b: BBox, room: Boolean): DoubleArray {
        val r = doubleArrayOf(Geo.mx(b.w), Geo.my(b.n), Geo.mx(b.e), Geo.my(b.s))
        if (room) {
            val x = (r[0] + r[2]) / 2; val y = (r[1] + r[3]) / 2
            val w = maxOf(r[2] - r[0], 0.0039) / 2; val h = maxOf(r[3] - r[1], 0.0026) / 2
            return doubleArrayOf(x - w, y - h, x + w, y + h)
        }
        return r
    }

    /** The app's dolmuş lines for a city as a file SQLite can open; null when there are none. Copied again after an update. */
    private fun bundledDolmus(id: String): java.io.File? {
        val name = "dolmus_$id.db"
        if (assets.list("")?.contains(name) != true) return null
        val dir = java.io.File(filesDir, "dolmus").apply { mkdirs() }
        val f = java.io.File(dir, "${packageManager.getPackageInfo(packageName, 0).lastUpdateTime}-$name")
        if (!f.exists()) {
            val tmp = java.io.File(dir, "$name.tmp")
            assets.open(name).use { i -> tmp.outputStream().use { i.copyTo(it) } }
            if (!tmp.renameTo(f)) return null
            dir.listFiles()?.filter { it.name.endsWith("-$name") && it != f }?.forEach { it.delete() }
        }
        return f
    }

    /** When a city's rail, ferry and dolmuş lines go, as published; null when the app has none. */
    private fun bundledTimes(id: String): String? =
        "times_$id.json".let { n -> if (assets.list("")?.contains(n) == true) assets.open(n).use { it.readBytes().decodeToString() } else null }

    /** The map is on another city's card now. */
    private fun cityChanged(i: Int) {
        City.id = data[i].def.id
        data.forEachIndexed { k, d -> if (k != i) d.store.trim() }
        journeyPages.reset()
        search.hint = searchHint()
        if (stack.any { it.ofCity }) closeSheet()
        lookAtSyncs()
        if (stack.lastOrNull() is Screen.Settings) render()
    }

    private fun searchHint() = tr("Search ${City.localName}", "${City.localName} içinde ara")

    // ------------------------------------------------------------------ what lies on the map: places, fishing spots, cameras
    private var cams: List<Cameras.Spot> = emptyList()
    private var camsUp = false

    /** Puts the icons on the cards again. */
    fun marksChanged() {
        val l = ArrayList<Mark>()
        for (p in Places.get(this).all) l.add(Mark(p.x, p.y, p.glyph, p.color, p.name, p, Mark.PLACE))
        if (Style.fishing) Fishing.get(this)?.waters?.forEach { w ->
            if (!w.sea) l.add(Mark(Geo.mx(w.lon), Geo.my(w.lat), fishPages.glyph(w), if (w.lake) 0xFF26A69A.toInt() else 0xFF29B6F6.toInt(), w.name, w, Mark.FISH))
        }
        for (c in map.cards) {
            c.marks = l.filter { c.holds(it.x, it.y) } +
                if (c.id == "istanbul") cams.filter { it.scenic || camsUp }.map { Mark(it.x, it.y, "📹", if (it.scenic) 0xFFD9573F.toInt() else 0xFF2F7DD1.toInt(), it.cams[0].name, it, Mark.CAMERA) } else emptyList()
        }
        map.invalidate()
    }

    private fun markTapped(m: Mark) {
        if (search.hasFocus()) { search.clearFocus(); hideKeyboard() }
        when (val t = m.tag) {
            is Places.Place -> if (journeyPages.picking != 0) mapTap(t.lat, t.lon) else placePages.open(t)
            is Fishing.Water -> if (goTo(t.lat, t.lon, map.zoom)) show(Screen.WaterS(t.id), replaceAll = true)
            is Cameras.Spot -> show(Screen.Cam(t), replaceAll = true)
        }
    }

    /** Moves the map to a place, on the card that has it; false when no downloaded city does. */
    fun goTo(lat: Double, lon: Double, z: Double): Boolean {
        val i = map.cardOf(lat, lon)
        if (i < 0 || !data[i].store.ready) return false
        map.activate(i)
        map.centerOn(lat, lon, maxOf(map.zoom, z))
        return true
    }

    internal fun top() = stack.lastOrNull()

    /** Is this place on the map of a downloaded city? */
    fun onMap(lat: Double, lon: Double) = map.cardOf(lat, lon).let { it >= 0 && data[it].store.ready }

    /** The middle of the map. */
    fun here() = Geo.lat(map.cy) to Geo.lon(map.cx)

    private fun setFishing(on: Boolean) {
        prefs.edit().putBoolean("l_fish", on).apply()
        fishBtn.visibility = if (on) View.VISIBLE else View.GONE
        inBg {
            if (on) { Style.depth = DepthGrid.get(this); Style.lakes = LakeGrid.get(this); Fishing.get(this) }
            main.post {
                if (isDestroyed) return@post
                Style.fishing = on
                tiles.clear()
                marksChanged()
                if (!on && stack.lastOrNull()?.guide == true) closeSheet()
                Weather.schedule(this, on && Weather.auto(this))
                if (on) advicePages.sync(false)
            }
        }
    }

    /** The camera layer: İBB's list (saved for a day), and whether the traffic cameras send anything at the moment. */
    private fun loadCameras() {
        cams = Cameras.scenic
        marksChanged()
        kotlin.concurrent.thread(isDaemon = true, name = "cameras") {
            val t = Cameras.traffic(this)
            val up = t.isNotEmpty() && Cameras.sending(t)
            main.post {
                if (isDestroyed || !prefs.getBoolean("l_cams", false)) return@post
                cams = Cameras.scenic + t; camsUp = up
                marksChanged()
            }
        }
    }

    private fun layers() {
        val sh = Sheet(this, C.ACCENT).header(tr("Map layers", "Harita katmanları"))
            .item(Ic.GRID, tr("All cities", "Tüm şehirler")) { closeSheet(); map.showAll() }
            .toggle(Ic.MAP, tr("Fishing mode", "Balıkçılık modu"), Style.fishing, tr("Depth of the sea and lakes, spots; tap the water to see what bites now", "Deniz ve göl derinliği, meralar; şu an hangi balığın bulunduğunu görmek için suya dokunun")) { setFishing(it) }
            .toggle(Ic.VIDEO, tr("Cameras (İstanbul)", "Kameralar (İstanbul)"), prefs.getBoolean("l_cams", false), tr("İBB's live views and traffic cameras; uses the internet", "İBB'nin canlı manzaraları ve trafik kameraları; internet kullanır")) { on ->
                prefs.edit().putBoolean("l_cams", on).apply()
                if (on) loadCameras() else { cams = emptyList(); marksChanged(); if (stack.lastOrNull() is Screen.Cam) closeSheet() }
            }
            .toggle(Ic.ROUTE, tr("Dolmuş lines", "Dolmuş hatları"), Style.dolmus) { Style.dolmus = it; Style.save(prefs); tiles.clear(); map.invalidate() }
            .toggle(Ic.ROUTE, tr("Dolmuş in routes", "Rotalarda dolmuş"), journeyPages.rides("dolmus")) { on ->
                journeyPages.allow("dolmus", on)
                if (stack.lastOrNull() is Screen.Route) render()
            }
            .toggle(Ic.EYE, tr("Names", "Yer adları"), Style.names) { Style.names = it; Style.save(prefs); map.invalidate() }
            .item(Ic.MAP, tr("What the map shows…", "Haritada görünenler…"), sub = Style.KINDS.filter { !Style.shows(it.first) }.joinToString(", ") { it.second }.let { if (it.isEmpty()) tr("Everything", "Hepsi") else tr("Hidden: $it", "Gizli: $it") }) { kinds() }
        sh.show()
    }

    /** Each kind of thing on the map, on or off. */
    private fun kinds() {
        val sh = Sheet(this, C.ACCENT).header(tr("What the map shows", "Haritada görünenler"), tr("Searching and journeys still know what is hidden", "Gizlenenler aramada ve rotalarda yine bulunur"))
        for ((id, name) in Style.KINDS) sh.toggle(null, name, Style.shows(id)) { on ->
            Style.hidden = if (on) Style.hidden - id else Style.hidden + id
            Style.save(prefs); tiles.clear(); map.namesChanged()
        }
        sh.show()
    }

    private fun renderCam(s: Screen.Cam) {
        val cam = s.spot.cams[s.at.coerceIn(0, s.spot.cams.size - 1)]
        header(cam.name, if (s.spot.scenic) tr("Live view", "Canlı manzara") + " · İstanbul'u Seyret" else tr("Traffic camera", "Trafik kamerası") + " · İBB")
        map.circle = null; map.lines = emptyList()
        map.dots = listOf(MapView.Dot(s.spot.x, s.spot.y, C.HIGHLIGHT, 4.5f, 0xFF000000.toInt()))
        val v = ArrayList<View>()
        if (Net.wifi(this) == null && !s.ok) {
            v.add(note(tr("Not on Wi-Fi: the picture would use mobile data.", "Wi-Fi bağlı değil: görüntü mobil veri kullanır.")))
            v.add(button(tr("Play anyway", "Yine de oynat"), C.ACCENT, C.ACCENT) { s.ok = true; render() })
        } else sheetPinned.addView(CamPlayer(this, cam), lpL(MATCH, WRAP).apply { bottomMargin = dp(6) })
        if (s.spot.cams.size > 1) v.add(LinearLayout(this).apply {
            s.spot.cams.forEachIndexed { i, c -> addView(chip("${i + 1}", if (i == s.at) C.ACCENT else C.CARD, if (i == s.at) C.ACCENT else C.TEXT) { s.at = i; render() }.apply { contentDescription = c.name }, lpL(WRAP, WRAP).apply { rightMargin = dp(6) }) }
        })
        v.add(routeButtons(Pt(s.spot.lat, s.spot.lon, cam.name)))
        body(*v.toTypedArray())
    }

    // ---- the user's places as a file
    fun exportPlaces() {
        try { @Suppress("DEPRECATION") startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("application/json").putExtra(Intent.EXTRA_TITLE, "plain-maps-places.json"), 11) }
        catch (_: Exception) { toast(tr("No file app on this phone", "Bu telefonda dosya uygulaması yok")) }
    }

    fun importPlaces() {
        try { @Suppress("DEPRECATION") startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"), 12) }
        catch (_: Exception) { toast(tr("No file app on this phone", "Bu telefonda dosya uygulaması yok")) }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, r: Intent?) {
        @Suppress("DEPRECATION") super.onActivityResult(requestCode, resultCode, r)
        val u = r?.data ?: return
        if (resultCode != RESULT_OK) return
        val places = Places.get(this)
        try {
            if (requestCode == 11) contentResolver.openOutputStream(u, "wt")!!.use { it.write(Places.write(places.all).toByteArray()) }.also { toast(tr("Exported", "Dışa aktarıldı")) }
            else if (requestCode == 12) {
                val n = places.import(contentResolver.openInputStream(u)!!.use { it.readBytes().toString(Charsets.UTF_8) })
                toast(tr("$n new places", "$n yeni yer"))
                marksChanged(); if (stack.lastOrNull() is Screen.Mines) render()
            }
        } catch (_: Exception) { toast(tr("This file could not be read or written", "Bu dosya okunamadı ya da yazılamadı")) }
    }

    private var lastSaved = 0L

    /** Set after a language change: the recreated activity opens the settings again, scrolled to the language row. */
    private var reopenSettings = false
    private var langRow: View? = null

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        if (stack.lastOrNull() is Screen.Settings) outState.putBoolean("lang_settings", true)
    }

    private fun rememberFix(lat: Double, lon: Double, acc: Float, time: Long) {
        val now = System.currentTimeMillis()
        if (now - lastSaved < 5000) return
        lastSaved = now
        prefs.edit().putString("fix", "$lat,$lon,$acc,${time.coerceAtMost(now)}").apply()
    }

    /** Opens (again) a city's data. */
    private fun openStore(i: Int) {
        val d = data[i]
        inBg {
            d.stamp = d.store.file.lastModified()
            val ok = d.store.open()
            val names = if (ok) d.store.labels() else emptyList()
            d.renderer.clear()
            tiles.clear(i)
            main.post {
                if (isDestroyed) return@post
                val c = map.cards[i]
                c.ready = ok; c.labels = names
                c.rect = d.store.area?.takeIf { ok }?.let { norm(it, false) } ?: norm(d.def.area, true)
                map.layoutCards()
                marksChanged()
                if (i != map.active) return@post
                if (reopenSettings) {
                    reopenSettings = false
                    show(Screen.Settings, replaceAll = true)
                    sheetScroll.postDelayed({ langRow?.let { r -> sheetScroll.scrollTo(0, maxOf(0, r.top - dp(80))) } }, 200)
                } else if (ok && stack.lastOrNull() is Screen.Welcome) closeSheet()
                else if (stack.lastOrNull() is Screen.Settings) render()
            }
        }
    }

    /** What the sync brings for buses, in running text. */
    private fun busWhat() = if (City.timetables) tr("all ${City.operator} bus lines, stops and timetables", "tüm ${City.operator} otobüs hatları, durakları ve saatleri")
        else tr("the bus lines and stops mapped in OpenStreetMap (${City.operator} publishes no open timetables)",
            "OpenStreetMap'te çizili otobüs hatları ve durakları (${City.operator} açık saat verisi yayımlamıyor)")

    private fun busWhatAcc() = if (City.timetables) "tüm ${City.operator} otobüs hatlarını, duraklarını ve saatlerini"
        else "OpenStreetMap'te çizili otobüs hatlarını ve duraklarını"

    override fun onStart() {
        super.onStart()
        main.removeCallbacks(tick); tick.run()
        if (stack.lastOrNull() is Screen.Cam) render()
        if (Style.fishing) advicePages.sync(false) // the day may have changed since
    }

    override fun onStop() {
        super.onStop()
        main.removeCallbacks(tick)
        sheetPinned.let { if (stack.lastOrNull() is Screen.Cam) it.removeAllViews() } // the camera stops
        // location is only ever on while the app is on screen (the last fix stays, and turns grey)
        if (gps.on) { gps.stop(); gotFix = false; updateGpsBtn() }
        prefs.edit().putString("board", "${City.id},${map.cx},${map.cy},${map.zoom}").apply()
    }

    override fun onDestroy() {
        super.onDestroy()
        tiles.shutdown()
        bg.execute { data.forEach { it.store.close() } }
        bg.shutdown()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (search.hasFocus() || search.text.isNotEmpty()) {
            search.setText(""); search.clearFocus(); hideKeyboard()
            if (stack.lastOrNull() is Screen.Search) back()
            return
        }
        if (stack.isNotEmpty()) { back(); return }
        @Suppress("DEPRECATION")
        super.onBackPressed()
    }

    private fun edgeToEdge() {
        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false)
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_LAYOUT_STABLE or
                View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
        }
    }

    // ------------------------------------------------------------------ layout
    private fun buildUi() {
        val root = FrameLayout(this)
        root.addView(map, FrameLayout.LayoutParams(MATCH, MATCH))
        ui = FrameLayout(this)
        root.addView(ui, FrameLayout.LayoutParams(MATCH, MATCH))

        // thumb row (the sheet's top row, always shown): search box, settings (the city drawers sit on top, Hub)
        topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(8), dp(10), dp(8), dp(8))
        }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = outline(dpf(22))
            setPadding(dp(10), 0, dp(2), 0)
        }
        box.addView(Icon(this, Icon.SEARCH).apply { color = C.DIM }, lpL(dp(20), dp(20)))
        search = EditText(this).apply {
            hint = searchHint()
            setHintTextColor(C.DIM)
            setTextColor(C.TEXT)
            textSize = 15f
            background = null
            setSingleLine()
            imeOptions = EditorInfo.IME_ACTION_SEARCH
            setPadding(dp(6), dp(8), dp(4), dp(8))
            setOnEditorActionListener { _, a, _ -> if (a == EditorInfo.IME_ACTION_SEARCH) { hideKeyboard(); true } else false }
        }
        box.addView(search, lpL(0, dp(42), 1f))
        clearSearch = Icon(this, Icon.CLOSE).apply {
            color = C.DIM
            visibility = View.GONE
            background = ripple(null)
            contentDescription = tr("Clear", "Temizle")
            setOnClickListener { search.setText(""); if (stack.lastOrNull() is Screen.Search) back() }
        }
        box.addView(clearSearch, lpL(dp(38), dp(38)))
        packsBtn = Icon(this, Icon.LIST).apply {
            color = C.DIM
            background = ripple(null)
            contentDescription = tr("Query packs", "Arama paketleri")
            setOnClickListener { hideKeyboard(); search.clearFocus(); packsDialog() }
        }
        box.addView(packsBtn, lpL(dp(38), dp(38)))
        topBar.addView(box, lpL(0, WRAP, 1f))
        val settings = Icon(this, Icon.SETTINGS).apply {
            background = ripple(null)
            contentDescription = tr("Settings", "Ayarlar")
            setOnClickListener { hideKeyboard(); search.clearFocus(); show(Screen.Settings) }
        }
        topBar.addView(settings, lpL(dp(42), dp(42)).apply { leftMargin = dp(2) })

        search.addTextChangedListener(object : TextWatcher {
            private val run = Runnable { doSearch() }
            override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun afterTextChanged(s: Editable?) {
                clearSearch.visibility = if (s.isNullOrEmpty()) View.GONE else View.VISIBLE
                packsBtn.visibility = if (s.isNullOrEmpty()) View.VISIBLE else View.GONE
                main.removeCallbacks(run)
                if (!s.isNullOrBlank()) main.postDelayed(run, 220)
            }
        })

        // bottom: route finder and location buttons above the sheet
        val bottom = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val fabs = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.END }
        fun fab(kind: Int, what: String, tint: Int = C.TEXT, click: () -> Unit) = Icon(this, kind).apply {
            color = tint
            background = ripple(outlineOval(fill = C.PANEL))
            contentDescription = what
            setOnClickListener { hideKeyboard(); search.clearFocus(); click() }
        }.also { fabs.addView(it, lpL(dp(50), dp(50)).apply { rightMargin = dp(10) }) }
        fishBtn = fab(Icon.FISH, tr("Fishing", "Balıkçılık"), 0xFF29B6F6.toInt()) { show(Screen.Waters, replaceAll = true) }.apply { visibility = View.GONE }
        fab(Icon.STAR, tr("My places", "Yerlerim"), 0xFFFFC107.toInt()) { show(Screen.Mines, replaceAll = true) }
        fab(Icon.LAYERS, tr("Map layers", "Harita katmanları")) { layers() }
        val routeBtn = Icon(this, Icon.ROUTE).apply {
            color = C.ACCENT
            background = ripple(outlineOval(fill = C.PANEL))
            contentDescription = tr("Route", "Rota")
            setOnClickListener { hideKeyboard(); search.clearFocus(); openRoute() }
            // hold: straight to the saved routes (also "My routes ▾" in the route sheet)
            setOnLongClickListener {
                performHapticFeedback(android.view.HapticFeedbackConstants.LONG_PRESS)
                hideKeyboard(); search.clearFocus()
                if (!store.ready) show(Screen.Welcome, replaceAll = true) else journeyPages.mine()
                true
            }
        }
        fabs.addView(routeBtn, lpL(dp(50), dp(50)).apply { rightMargin = dp(10) })
        gpsBtn = Icon(this, Icon.GPS).apply {
            color = C.DIM
            background = ripple(outlineOval(fill = C.PANEL))
            setOnClickListener { gpsTap() }
            // hold: location off at once, wherever the tap cycle is (on, following, panned away)
            setOnLongClickListener {
                performHapticFeedback(android.view.HapticFeedbackConstants.LONG_PRESS)
                if (gps.on) {
                    gps.stop(); map.follow = false; gotFix = false; map.invalidate(); updateGpsBtn()
                    android.widget.Toast.makeText(this@MainActivity, tr("Location off", "Konum kapalı"), android.widget.Toast.LENGTH_SHORT).show()
                } else gpsTap()
                true
            }
        }
        fabs.addView(gpsBtn, lpL(dp(50), dp(50)))
        bottom.addView(fabs, lpL(MATCH, WRAP).apply { rightMargin = dp(12); bottomMargin = dp(10) })
        sheet = CappedLinear(this).apply {
            orientation = LinearLayout.VERTICAL
            background = GradientDrawable().apply {
                setColor(C.PANEL)
                cornerRadii = floatArrayOf(dpf(16), dpf(16), dpf(16), dpf(16), 0f, 0f, 0f, 0f)
                setStroke(dp(1), C.LINE)
            }
            isClickable = true
        }
        // grab handle: tap or swipe up to make the sheet taller, swipe down to make it small again
        val handle = object : View(this) {
            val p = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply { color = 0x66FFFFFF }
            override fun onDraw(c: android.graphics.Canvas) {
                val w = dpf(36); val h = dpf(4)
                c.drawRoundRect(width / 2f - w / 2, height / 2f - h / 2, width / 2f + w / 2, height / 2f + h / 2, h, h, p)
            }
        }
        var downY = 0f
        handle.setOnTouchListener { v, e ->
            when (e.actionMasked) {
                android.view.MotionEvent.ACTION_DOWN -> downY = e.rawY
                android.view.MotionEvent.ACTION_UP -> {
                    val dy = e.rawY - downY
                    expanded = when {
                        dy < -dpf(24) -> true
                        dy > dpf(24) -> false
                        else -> !expanded
                    }
                    sizeSheet()
                    v.performClick()
                }
            }
            true
        }
        sheetHandle = handle
        sheet.addView(handle, lpL(MATCH, dp(18)))
        sheet.addView(topBar, lpL(MATCH, WRAP))
        sheetHead = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(6), 0, dp(6), dp(2))
        }
        sheetBack = Icon(this, Icon.BACK).apply { background = ripple(null); contentDescription = tr("Back", "Geri"); setOnClickListener { back() } }
        sheetHead.addView(sheetBack, lpL(dp(36), dp(36)))
        sheetForward = Icon(this, Icon.FORWARD).apply { background = ripple(null); contentDescription = tr("Forward", "İleri"); setOnClickListener { forward() } }
        sheetHead.addView(sheetForward, lpL(dp(36), dp(36)))
        sheetTitle = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(4), 0, dp(4), 0) }
        sheetHead.addView(sheetTitle, lpL(0, WRAP, 1f))
        sheetHead.addView(Icon(this, Icon.CLOSE).apply { background = ripple(null); setOnClickListener { closeSheet() } }, lpL(dp(36), dp(36)))
        sheet.addView(sheetHead, lpL(MATCH, WRAP))
        sheetPinned = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(10), 0, dp(10), 0) }
        sheet.addView(sheetPinned, lpL(MATCH, WRAP))
        sheetScroll = ScrollView(this).apply { isFillViewport = false; isVerticalScrollBarEnabled = false }
        sheetScroll.setOnScrollChangeListener { _, _, _, _, _ -> maybeMoreRows() }
        sheetBody = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(10), 0, dp(10), dp(10)) }
        sheetScroll.addView(sheetBody, FrameLayout.LayoutParams(MATCH, WRAP))
        sheet.addView(sheetScroll, lpL(MATCH, WRAP))
        bottom.addView(sheet, lpL(MATCH, WRAP))
        ui.addView(bottom, lpF(MATCH, WRAP, Gravity.BOTTOM))
        showSheetContent(false)

        sheet.addOnLayoutChangeListener { _, _, _, _, _, _, _, _, _ -> updatePads() }

        root.setOnApplyWindowInsetsListener { _, ins ->
            val top: Int; val bot: Int; val l: Int; val r: Int
            if (Build.VERSION.SDK_INT >= 30) {
                val sys = ins.getInsets(WindowInsets.Type.systemBars())
                top = sys.top; bot = sys.bottom; l = sys.left; r = sys.right
            } else {
                @Suppress("DEPRECATION") run { top = ins.systemWindowInsetTop; bot = ins.systemWindowInsetBottom; l = ins.systemWindowInsetLeft; r = ins.systemWindowInsetRight }
            }
            ui.setPadding(l, top, r, 0)
            navBottom = bot
            imeBottom = if (Build.VERSION.SDK_INT >= 30) ins.getInsets(WindowInsets.Type.ime()).bottom else 0
            applyInsets()
            sizeSheet()
            WindowInsets.CONSUMED
        }
        setContentView(Hub.wrap(this, "istanbul", root, Hub.Style.FULL))

        map.onTap = { lat, lon, _, _ -> mapTap(lat, lon) }
        map.onHold = { lat, lon, r -> mapHold(lat, lon, r) }
        map.onUserMove = { updateGpsBtn(); searchHere?.let { b -> if (b.visibility != View.VISIBLE && movedAway()) b.visibility = View.VISIBLE } }
    }

    private var navBottom = 0
    private var imeBottom = 0
    private val insetBottom get() = if (imeBottom > 0) imeBottom else navBottom

    /**
     * The keyboard lifts the whole bottom part (so the search field in the sheet's top row stays above it); otherwise
     * the sheet pads itself above the navigation bar. The sheet is always shown: closed, it is just its top row.
     */
    private fun applyInsets() {
        val bottom = sheet.parent as View
        bottom.setPadding(0, 0, 0, if (imeBottom > 0) imeBottom else 0)
        // the sheet itself stops above the navigation bar, so its last rows are never under it
        sheet.setPadding(0, 0, 0, if (imeBottom > 0) 0 else navBottom)
        sheetBody.setPadding(dp(10), dp(2), dp(10), dp(12))
        main.post { updatePads() }
    }

    private fun oval(color: Int) = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(color) }

    private fun updatePads() {
        val top = ui.paddingTop
        // the sheet (always shown, at least its top row) plus the keyboard under it
        val bottomH = maxOf(sheet.height + (sheet.parent as View).paddingBottom, insetBottom)
        if (map.padTop != top || map.padBottom != bottomH) { map.padTop = top; map.padBottom = bottomH }
    }

    private fun sizeSheet() {
        val h = resources.displayMetrics.heightPixels
        val top = stack.lastOrNull()
        val frac = when {
            expanded -> 0.70
            top is Screen.Settings || top is Screen.Welcome || top is Screen.Cam -> 0.50
            top is Screen.Wiki -> 0.56
            top is Screen.Route || top is Screen.Mines || top?.guide == true -> 0.44
            else -> 0.34
        }
        // plus the top row (search, settings), which used to sit at the top of the screen
        sheet.maxH = (h * frac).toInt() + maxOf(topBar.height, dp(60))
    }

    private fun hideKeyboard() {
        getSystemService(InputMethodManager::class.java)?.hideSoftInputFromWindow(search.windowToken, 0)
    }

    // ------------------------------------------------------------------ location button
    private fun gpsTap() {
        if (!gps.on) {
            if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION), 1)
                return
            }
            startGps()
        } else if (!map.follow) {
            map.follow = true
            gotFix = false // re-centre on the next fix
        } else {
            gps.stop(); map.follow = false; gotFix = false; map.invalidate()
        }
        updateGpsBtn()
    }

    private fun startGps() {
        gotFix = false
        if (!gps.start()) {
            android.widget.Toast.makeText(this, tr("Location is switched off in Android", "Android'de konum kapalı"), android.widget.Toast.LENGTH_LONG).show()
        }
        updateGpsBtn()
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        if (requestCode == 1 && grantResults.any { it == PackageManager.PERMISSION_GRANTED }) startGps()
    }

    private fun updateGpsBtn() {
        gpsBtn.color = if (gps.on) 0xFF42A5F5.toInt() else C.DIM
        gpsBtn.filled = gps.on && map.follow
    }

    // ------------------------------------------------------------------ navigation
    internal fun show(s: Screen, replaceAll: Boolean = false) {
        stack.lastOrNull()?.scroll = sheetScroll.scrollY
        ahead.clear()
        if (replaceAll) { stack.clear(); expanded = false } // a new selection starts small
        // a new search replaces the previous one
        if (s is Screen.Search && stack.lastOrNull() is Screen.Search) stack.removeAt(stack.size - 1)
        stack.add(s)
        render()
    }

    private fun back() {
        if (stack.isNotEmpty()) stack.removeAt(stack.size - 1).let { it.scroll = sheetScroll.scrollY; ahead.add(it) }
        if (stack.isEmpty()) closeSheet() else again()
    }

    private fun forward() {
        if (ahead.isEmpty()) return
        stack.lastOrNull()?.scroll = sheetScroll.scrollY
        stack.add(ahead.removeAt(ahead.size - 1))
        again()
    }

    /** Shows a page of the guide where it was left; others start at their top. */
    private fun again() {
        render()
        val s = stack.lastOrNull() ?: return
        val t = token
        if (s.guide && s.scroll > 0) sheetScroll.post { if (t == token) sheetScroll.scrollTo(0, s.scroll) }
    }

    /** Keeps [v] above the page while it is scrolled. */
    internal fun pin(v: View) = sheetPinned.addView(v)
    internal fun scrollTo(v: View) = sheetScroll.smoothScrollTo(0, v.top)

    internal fun closeSheet() {
        stack.clear(); ahead.clear()
        expanded = false
        token++
        sheetPinned.removeAllViews()
        showSheetContent(false)
        applyInsets()
        map.lines = emptyList(); map.dots = emptyList(); map.circle = null
    }

    private fun openSheet() {
        if (sheetScroll.visibility != View.VISIBLE) {
            showSheetContent(true)
            applyInsets()
        }
        val guide = stack.last().guide
        sheetBack.visibility = if (stack.size > 1 || guide) View.VISIBLE else View.INVISIBLE
        sheetForward.visibility = if (guide) View.VISIBLE else View.GONE
        // both arrows stay in their place on the guide's pages, dimmed when there is nowhere to go
        for ((v, on) in listOf(sheetBack to (stack.size > 1), sheetForward to ahead.isNotEmpty())) { v.alpha = if (on) 1f else .28f; v.isEnabled = on }
    }

    /** Open: grab handle, title row and body under the top row. Closed: only the top row (search, settings). */
    private fun showSheetContent(open: Boolean) {
        val v = if (open) View.VISIBLE else View.GONE
        sheetHandle.visibility = v
        sheetHead.visibility = v
        sheetScroll.visibility = v
        sheetPinned.visibility = v
        topBar.setPadding(dp(8), if (open) 0 else dp(10), dp(8), dp(8))
    }

    internal fun render() {
        val s = stack.lastOrNull() ?: return closeSheet()
        val t = ++token
        sheetPinned.removeAllViews()
        openSheet()
        sizeSheet()
        when (s) {
            is Screen.Area -> renderArea(s, t)
            is Screen.StopS -> renderStop(s, t)
            is Screen.LineS -> renderLine(s, t)
            is Screen.PlaceS -> renderPlace(s, t)
            is Screen.Search -> renderSearch(s, t)
            is Screen.Settings -> renderSettings()
            is Screen.Welcome -> renderWelcome()
            is Screen.Route -> journeyPages.route(t)
            is Screen.Legs -> journeyPages.legs(s)
            is Screen.Mine -> placePages.render(s, t)
            is Screen.Mines -> placePages.renderAll()
            is Screen.WaterS -> fishPages.water(s)
            is Screen.FishS -> fishPages.fish(s)
            is Screen.Waters -> fishPages.all()
            is Screen.Advise -> advicePages.page(s)
            is Screen.Wiki -> wikiPages.page(s)
            is Screen.Cam -> renderCam(s)
        }
    }

    /** Runs [work] off the main thread, then [done] on it unless the screen changed meanwhile. */
    internal fun <T : Any> load(t: Int, work: () -> T?, done: (T) -> Unit) {
        inBg {
            // typing queues a search per pause: one the screen has already moved past is skipped, not run
            if (t != token) return@inBg
            val r = try { work() } catch (_: Exception) { null }
            main.post { if (!isDestroyed && t == token && r != null) done(r) }
        }
    }

    /**
     * Runs [r] on the background thread. A result posted after the activity was destroyed (back pressed while a tap
     * was loading) can still lead here; the executor is shut down then, and execute() would throw.
     */
    private fun inBg(r: () -> Unit) {
        try { bg.execute(r) } catch (_: java.util.concurrent.RejectedExecutionException) {}
    }

    internal fun header(title: CharSequence, sub: CharSequence?, badge: View? = null, lines: Int = 1) {
        sheetTitle.removeAllViews()
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        if (badge != null) row.addView(badge, lpL(WRAP, WRAP).apply { rightMargin = dp(8) })
        row.addView(text(title, 16f, bold = true, lines = lines), lpL(0, WRAP, 1f))
        sheetTitle.addView(row)
        if (!sub.isNullOrEmpty()) sheetTitle.addView(text(sub, 12.5f, C.DIM, lines = 1))
    }

    /** Adds the next rows of a long list (search results) as the sheet scrolls near its end; null once all are shown. */
    private var moreRows: (() -> Unit)? = null

    private fun maybeMoreRows() {
        val more = moreRows ?: return
        if (sheetBody.height - (sheetScroll.scrollY + sheetScroll.height) < dp(900)) {
            more()
            sheetScroll.post { maybeMoreRows() }
        }
    }

    internal fun body(vararg v: View) {
        moreRows = null
        sheetBody.removeAllViews()
        for (x in v) sheetBody.addView(x)
        sheetScroll.scrollTo(0, 0)
    }

    internal fun note(s: String, color: Int = C.DIM) = text(s, 13f, color).apply { setPadding(dp(6), dp(8), dp(6), dp(8)) }

    private fun loading() = body(note(tr("Loading…", "Yükleniyor…")))

    // ------------------------------------------------------------------ time helpers
    private class Now(val sec: Int, val today: Int, val yesterday: Int)

    private fun now(): Now {
        val c = Calendar.getInstance()
        val sec = c.get(Calendar.HOUR_OF_DAY) * 3600 + c.get(Calendar.MINUTE) * 60 + c.get(Calendar.SECOND)
        val today = Times.dayBit(c.get(Calendar.DAY_OF_WEEK))
        val yest = if (today == 1) 1 shl 6 else today shr 1
        return Now(sec, today, yest)
    }

    // ------------------------------------------------------------------ map taps
    /** The search results on the map now. */
    private var found: List<Store.Hit> = emptyList()

    private fun mapTap(lat: Double, lon: Double) {
        if (search.hasFocus()) { search.clearFocus(); hideKeyboard() }
        if (!store.ready) { show(Screen.Welcome, replaceAll = true); return }
        if (journeyPages.picking != 0 && stack.lastOrNull() is Screen.Route) {
            val which = journeyPages.picking
            journeyPages.picking = 0
            inBg {
                val p = pointNamed(lat, lon)
                main.post { if (isDestroyed) return@post; if (which == 1) journeyPages.from = p else journeyPages.to = p; render() }
            }
            return
        }
        val mpp = map.metersPerPx()
        val tol = dpf(20) * mpp
        val z = map.zoom
        // a search result under the finger: open it, "back" returns to the results
        if (stack.lastOrNull() is Screen.Search) {
            val h = found.minByOrNull { Geo.dist(lat, lon, it.lat, it.lon) }
            if (h != null && Geo.dist(lat, lon, h.lat, h.lon) < tol) {
                if (h.kind == Store.HitKind.PLACE) show(Screen.PlaceS(h.id)) else if (h.kind == Store.HitKind.STOP) show(Screen.StopS(h.id.toInt())) else pick(h)
                return
            }
        }
        val t = ++token
        class Hit(val stop: Pair<Store.StopR, Double>?, val poi: Pair<Store.PoiR, Double>?, val water: Screen.WaterS?)
        load(t, {
            // what is hidden was not meant
            val stop = if (z >= 14.5) store.stopsNear(lat, lon, tol, 12).firstOrNull { (s, _) -> when (s.mode) {
                Mode.BUS -> Style.shows("stops"); Mode.DOLMUS -> Style.dolmus && Style.shows("stops"); Mode.FERRY -> Style.shows("ferry"); else -> Style.shows("rail") } } else null
            val poi = if (z >= 16.5 && Style.shows("places")) store.poisNear(lat, lon, tol * 0.9, 1).firstOrNull() else null
            Hit(stop, poi, if (Style.fishing) waterAt(lat, lon) else null)
        }) { h ->
            val stop = h.stop; val poi = h.poi
            when {
                stop != null && (poi == null || stop.second <= poi.second) -> show(Screen.StopS(stop.first.id), replaceAll = stack.lastOrNull() !is Screen.Search)
                poi != null -> show(Screen.PlaceS(poi.first.id), replaceAll = stack.lastOrNull() !is Screen.Search)
                h.water != null -> show(h.water, replaceAll = true)
                map.far(map.active) -> map.showCard(map.active)
                else -> show(Screen.Area(lat, lon, MapView.HOLD_MIN_M), replaceAll = true)
            }
        }
    }

    /** The lake or sea at a point, with its depth there. */
    private fun waterAt(lat: Double, lon: Double): Screen.WaterS? {
        val f = Fishing.get(this) ?: return null
        f.lakeAt(lat, lon)?.let { return Screen.WaterS(it.id, lat, lon, Style.lakes?.at(lat, lon) ?: 0f) }
        val d = Style.depth?.at(lat, lon) ?: 0f
        if (d <= 0f || store.hasLand && renderer.land(Geo.mx(lon), Geo.my(lat))) return null
        return f.seaAt(lat, lon)?.let { Screen.WaterS(it.id, lat, lon, d) }
    }

    /** Press and hold: lines within the circle that grew while the finger was down (100–400 m). */
    private fun mapHold(lat: Double, lon: Double, r: Double) {
        if (search.hasFocus()) { search.clearFocus(); hideKeyboard() }
        if (!store.ready) { show(Screen.Welcome, replaceAll = true); return }
        if (journeyPages.picking != 0 && stack.lastOrNull() is Screen.Route) { mapTap(lat, lon); return }
        show(Screen.Area(lat, lon, r), replaceAll = true)
    }

    // ------------------------------------------------------------------ nearby lines (area & place)
    private class Near(val v: Store.Variant, val stop: Store.StopR, val idx: Int, val dist: Double, val next: List<Int>, val geom: List<DoubleArray>)

    private fun nearby(lat: Double, lon: Double, r: Double): List<Near> {
        val stops = store.stopsNear(lat, lon, r, 150)
        val byId = stops.associateBy { it.first.id }
        val serving = store.serving(byId.keys)
        val best = HashMap<Int, IntArray>() // variant → (stop, idx)
        for (sv in serving) {
            val v = store.variant(sv[1]) ?: continue
            if (sv[2] == v.stops.size - 1 && v.stops.size > 1) continue // last stop: nothing departs
            val cur = best[sv[1]]
            if (cur == null || byId[sv[0]]!!.second < byId[cur[0]]!!.second) best[sv[1]] = intArrayOf(sv[0], sv[2])
        }
        val n = now()
        val rows = best.mapNotNull { (vid, si) ->
            val v = store.variant(vid) ?: return@mapNotNull null
            val st = byId[si[0]] ?: return@mapNotNull null
            // one more than shown, to tell whether the last one shown is the day's last
            val next = Times.next(store.trips(vid), v.dists, si[1], n.sec, n.today, n.yesterday, 4)
            Near(v, st.first, si[1], st.second, next, emptyList())
        }
        // one row per line and direction: the nearest stop, else the variant with the next departure
        // (a dolmuş line has dozens of slightly different routes: one row each way)
        val rows2 = rows.groupBy { it.v.line.toString() + "|" + if (it.v.mode == Mode.DOLMUS) it.v.dir else it.v.headsign }
            .map { (_, l) -> l.minWith(compareBy({ it.dist.toInt() / 60 }, { it.next.firstOrNull() ?: Int.MAX_VALUE }, { -it.v.ntrips })) }
            .sortedWith(compareBy({ when (it.v.mode) { Mode.BUS -> 1; Mode.DOLMUS -> 2; else -> 0 } }, { (it.dist / 50).toInt() }, { it.v.ref.length }, { it.v.ref }))
            .take(60)
        return rows2.mapIndexed { i, r -> Near(r.v, r.stop, r.idx, r.dist, r.next, if (i < 24) store.geometry(r.v).map { Pieces.merc(it) } else emptyList()) }
    }

    private fun lineColor(v: Store.Variant, i: Int) = if (v.mode == Mode.BUS) C.PALETTE[i % C.PALETTE.size] else v.color

    /** The lines around a place, for a page of its own; nothing when the map isn't on its city. */
    fun nearRowsAt(lat: Double, lon: Double, t: Int, done: (List<View>) -> Unit) {
        if (!store.ready || !map.cards[map.active].holds(Geo.mx(lon), Geo.my(lat))) return
        val n = now()
        load(t, { nearby(lat, lon, 400.0) }) { rows ->
            if (rows.isEmpty()) return@load
            showWeb(rows, Geo.mx(lon), Geo.my(lat))
            map.dots = map.dots.dropLast(1)
            done(listOf(text(tr("Lines within 400 m", "400 m içindeki hatlar"), 14f, C.TEXT, bold = true).apply { setPadding(dp(6), dp(8), dp(6), dp(4)) }) + nearRows(rows, n.sec, lat, lon))
        }
    }

    private fun nearRows(rows: List<Near>, now: Int, fromLat: Double, fromLon: Double): List<View> {
        if (rows.isEmpty()) return listOf(note(tr("No lines stop within this circle. Press and hold the map for a bigger circle (up to 400 m), or tap closer to a street.",
            "Bu dairede duran hat yok. Daha büyük daire için haritaya basılı tutun (400 m'ye kadar) ya da bir sokağa daha yakın dokunun.")))
        return rows.mapIndexed { i, r ->
            val col = lineColor(r.v, i)
            // tap: the line; hold: the stop named under it (all its lines)
            row(badge(r.v.ref, col), "→ " + r.v.headsign.ifEmpty { r.v.lineName },
                warn(r.v) + "${r.stop.name} · ${Fmt.dist(r.dist)}" + times(r.next, now, r.v), onLong = { show(Screen.StopS(r.stop.id)) }) {
                show(Screen.LineS(r.v.id, r.stop.id))
            }
        }
    }

    /** "⚠ " when İETT has a current announcement for the line (from Situational sync). */
    private fun warn(v: Store.Variant) = if (v.mode == Mode.BUS && store.noticed().contains(v.ref)) "⚠ " else ""

    /**
     * "Route from here" / "Route to here" and "Save" for a stop, place or tapped point. [ref] says what it is ([Places.Place.ref]),
     * [mine] which saved place it was opened from; a saved one shows its note.
     */
    internal fun routeButtons(p: Pt, ref: String = "", mine: String? = null): View {
        val saved = mine?.let { Places.get(this).get(it) } ?: Places.get(this).byRef(ref)
        val top = stack.lastOrNull()
        val bar = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setPadding(0, dp(2), 0, dp(6)) }
        bar.addView(button(tr("Route from here", "Buradan rota")) { journeyPages.from = p; journeyPages.prefer = null; openRoute() }, lpL(WRAP, WRAP).apply { rightMargin = dp(8) })
        bar.addView(button(tr("Route to here", "Buraya rota")) { journeyPages.to = p; journeyPages.prefer = null; openRoute() }, lpL(WRAP, WRAP).apply { rightMargin = dp(8) })
        if (saved == null && top !is Screen.Mine) bar.addView(button(tr("☆ Save", "☆ Kaydet"), C.CARD, 0xFFFFC107.toInt()) { placePages.edit(null, p.lat, p.lon, p.name, ref) }, lpL(WRAP, WRAP))
        val strip = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false; addView(bar) }
        if (saved == null || top is Screen.Mine) return strip
        return LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; addView(placePages.noteCard(saved)); addView(strip) }
    }

    /** " · 5 min, 18 min, 23:40 (last)": the first [shown] of [next] (asked for one more, see [Times.lastShown]). */
    private fun times(next: List<Int>, now: Int, v: Store.Variant, shown: Int = 3): String = when {
        v.mode == Mode.DOLMUS -> tr(" · leaves when full", " · doldukça kalkar")
        v.ntrips == 0 -> if (v.mode == Mode.BUS) "" else tr(" · no timetable offline", " · çevrimdışı saat yok")
        next.isEmpty() -> tr(" · no more today", " · bugün sefer kalmadı")
        else -> " · " + departures(next, now, shown)
    }

    /** The first [shown] departures as "5 min", "23:40", with the day's last one marked. */
    private fun departures(next: List<Int>, now: Int, shown: Int): String {
        val last = Times.lastShown(next, shown)
        return next.take(shown).mapIndexed { i, t -> Times.mins(t, now) + if (i == last) tr(" (last)", " (son)") else "" }.joinToString(", ")
    }

    /** A place's coordinates and plus code; a tap copies the coordinates. */
    internal fun coordinates(lat: Double, lon: Double): View {
        val s = String.format(java.util.Locale.US, "%.5f, %.5f", lat, lon)
        return text("$s · ${Geo.plusCode(lat, lon)}  ⧉", 12.5f, C.DIM).apply {
            setPadding(dp(6), dp(6), dp(6), dp(6)); background = ripple(null)
            contentDescription = tr("Copy coordinates $s", "Koordinatları kopyala $s")
            setOnClickListener {
                getSystemService(android.content.ClipboardManager::class.java)?.setPrimaryClip(android.content.ClipData.newPlainText(s, s))
                if (Build.VERSION.SDK_INT < 33) toast(tr("Coordinates copied", "Koordinatlar kopyalandı")) // newer ones say so themselves
            }
        }
    }

    private fun showWeb(rows: List<Near>, focusX: Double, focusY: Double) {
        val lines = ArrayList<MapView.Line>()
        rows.forEachIndexed { i, r -> if (r.geom.isNotEmpty()) lines.add(MapView.Line(r.geom, lineColor(r.v, i), 2.4f, casing = false)) }
        map.lines = lines.reversed() // nearest on top
        val dots = rows.map { it.stop }.distinctBy { it.id }.map { MapView.Dot(Geo.mx(it.lon), Geo.my(it.lat), 0xFF101214.toInt(), 3.2f) }
        map.dots = dots + MapView.Dot(focusX, focusY, C.HIGHLIGHT, 4.5f, 0xFF000000.toInt())
    }

    private fun renderArea(s: Screen.Area, t: Int) {
        header(tr("Lines near here", "Yakındaki hatlar"), tr("Within ${Fmt.dist(s.r)} · tap a line to see its route and stops",
            "${Fmt.dist(s.r)} içinde · güzergâh ve duraklar için bir hatta dokunun"))
        loading()
        map.circle = doubleArrayOf(Geo.mx(s.lon), Geo.my(s.lat), s.r)
        map.lines = emptyList(); map.dots = emptyList()
        val n = now()
        load(t, { nearby(s.lat, s.lon, s.r) }) { rows ->
            showWeb(rows, Geo.mx(s.lon), Geo.my(s.lat))
            header(tr("Lines near here", "Yakındaki hatlar"), tr("${rows.size} lines and directions within ${Fmt.dist(s.r)}",
                "${Fmt.dist(s.r)} içinde ${rows.size} hat ve yön"))
            body(routeButtons(Pt(s.lat, s.lon, rows.firstOrNull()?.stop?.name?.let { tr("Near $it", "$it yakını") } ?: tr("Point on map", "Haritada nokta"))), coordinates(s.lat, s.lon), *nearRows(rows, n.sec, s.lat, s.lon).toTypedArray())
        }
    }

    // ------------------------------------------------------------------ stop
    private class StopData(val stop: Store.StopR, val rows: List<Triple<Store.Variant, Int, List<Int>>>, val geoms: List<List<DoubleArray>>, val notices: List<Store.Notice>)

    private fun renderStop(s: Screen.StopS, t: Int) {
        header(tr("Stop", "Durak"), null)
        loading()
        map.circle = null
        val n = now()
        load(t, {
            val st = store.stop(s.id) ?: return@load null
            val rows = store.serving(listOf(s.id)).mapNotNull { sv ->
                val v = store.variant(sv[1]) ?: return@mapNotNull null
                if (sv[2] == v.stops.size - 1 && v.stops.size > 1) return@mapNotNull null
                Triple(v, sv[2], Times.next(store.trips(v.id), v.dists, sv[2], n.sec, n.today, n.yesterday, 5))
            }.groupBy { it.first.line.toString() + "|" + if (it.first.mode == Mode.DOLMUS) it.first.dir else it.first.headsign }
                .map { (_, l) -> l.minWith(compareBy({ it.third.firstOrNull() ?: Int.MAX_VALUE }, { -it.first.ntrips })) }
                .sortedWith(compareBy({ it.third.firstOrNull() ?: Int.MAX_VALUE }, { it.first.ref }))
            StopData(st, rows, rows.take(24).map { r -> store.geometry(r.first).map { Pieces.merc(it) } },
                if (st.code.isNotEmpty()) store.notices("durak:" + st.code) else emptyList())
        }) { d ->
            val st = d.stop
            val nLines = d.rows.map { it.first.line }.distinct().size
            val sub = (if (st.mode == Mode.DOLMUS) tr("Dolmuş stop", "Dolmuş durağı") else if (st.mode == Mode.BUS) tr("Bus stop", "Otobüs durağı") + (if (st.code.isNotEmpty()) " ${st.code}" else "")
                else tr(Mode.name(st.mode) + " station", if (st.mode == Mode.FERRY) "İskele" else Mode.name(st.mode) + " istasyonu")) +
                tr(" · $nLines lines", " · $nLines hat")
            header(st.name, sub)
            val lines = ArrayList<MapView.Line>()
            d.rows.forEachIndexed { i, r -> if (i < d.geoms.size) lines.add(MapView.Line(d.geoms[i], lineColor(r.first, i), 2.4f, casing = false)) }
            map.lines = lines.reversed()
            val x = Geo.mx(st.lon); val y = Geo.my(st.lat)
            map.dots = listOf(MapView.Dot(x, y, C.HIGHLIGHT, 5f, 0xFF000000.toInt()))
            if (map.zoom < 15) map.centerOn(st.lat, st.lon, 15.5) else map.invalidate()
            val views = ArrayList<View>()
            views.add(routeButtons(Pt(st.lat, st.lon, st.name), "stop:${City.id}:${st.id}", s.mine))
            // notices start folded to two lines; a tap unfolds or folds one
            for (nt in d.notices) views.add(text("⚠ ${nt.at} · ${nt.msg}", 12.5f, 0xFFFFCC80.toInt(), lines = 2).apply {
                setPadding(dp(8), dp(4), dp(8), dp(4)); background = ripple(outline(dpf(8), 0x99FF9800.toInt()))
                layoutParams = lpL(MATCH, WRAP).apply { bottomMargin = dp(4) }
                setOnClickListener { maxLines = if (maxLines == 2) Int.MAX_VALUE else 2 }
            })
            if (d.rows.isEmpty()) views.add(note(tr("No departures from this stop in the timetable.", "Saat çizelgesinde bu duraktan kalkış yok.")))
            d.rows.forEachIndexed { i, r ->
                val v = r.first
                views.add(row(badge(v.ref, lineColor(v, i)), "→ " + v.headsign.ifEmpty { v.lineName }, warn(v) + times(r.third, n.sec, v, shown = 4).removePrefix(" · ").ifEmpty { v.lineName }) {
                    show(Screen.LineS(v.id, st.id))
                })
            }
            body(*views.toTypedArray())
        }
    }

    // ------------------------------------------------------------------ line
    private class LineData(val v: Store.Variant, val others: List<Store.Variant>, val stops: Map<Int, Store.StopR>, val geom: List<DoubleArray>, val trips: IntArray, val notices: List<Store.Notice>)

    private fun renderLine(s: Screen.LineS, t: Int) {
        header(tr("Line", "Hat"), null)
        loading()
        map.circle = null
        val n = now()
        load(t, {
            val v = store.variant(s.variant) ?: return@load null
            LineData(v, store.variantsOfLine(v.line), store.stops(v.stops), store.geometry(v).map { Pieces.merc(it) }, store.trips(v.id),
                if (v.mode == Mode.BUS) store.notices(v.ref) else emptyList())
        }) { d ->
            val v = d.v
            val col = if (v.mode == Mode.BUS) C.HIGHLIGHT else v.color
            val tripsToday = run { var k = 0; var i = 0; while (i < d.trips.size) { if (d.trips[i] and n.today != 0) k++; i += 3 }; k }
            // the subtitle carries the times: the next departures from the focused stop, always in sight
            val fIdx = v.stops.indexOf(s.focus).takeIf { it >= 0 && it < v.stops.size - 1 } ?: 0
            val fStop = d.stops[v.stops.getOrElse(fIdx) { 0 }]
            val sub = if (v.ntrips > 0) {
                val next = Times.next(d.trips, v.dists, fIdx, n.sec, n.today, n.yesterday, 4)
                (fStop?.name?.let { "$it: " } ?: "") + (if (next.isEmpty()) tr("no more today", "bugün sefer kalmadı") else departures(next, n.sec, 3)) +
                    tr(" · $tripsToday today", " · bugün $tripsToday")
            } else v.lineName + " · " + Mode.name(v.mode)
            header("→ " + v.headsign.ifEmpty { v.lineName }, sub, badge(v.ref, col))
            // map: the route, its stops, the focused stop
            map.lines = listOf(MapView.Line(d.geom, col, 4.5f))
            val dots = ArrayList<MapView.Dot>()
            for (sid in v.stops) d.stops[sid]?.let { dots.add(MapView.Dot(Geo.mx(it.lon), Geo.my(it.lat), 0xFFFFFFFF.toInt(), 2.6f, 0xFF101214.toInt())) }
            d.stops[s.focus]?.let { dots.add(MapView.Dot(Geo.mx(it.lon), Geo.my(it.lat), col, 5f, 0xFF000000.toInt(), it.name)) }
            map.dots = dots
            val fit = !s.timetable

            // pinned strip, one row: direction, variants, stops/timetable, notices, and the days while the timetable is open
            val bar = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL; setPadding(0, dp(2), 0, dp(4)) }
            fun add(v0: View) = bar.addView(v0, lpL(WRAP, WRAP).apply { rightMargin = dp(6) })
            val opposite = d.others.filter { it.id != v.id && it.dir != v.dir }.maxByOrNull { it.ntrips }
                ?: d.others.firstOrNull { it.id != v.id && it.headsign != v.headsign }
            if (opposite != null) add(chip(tr("⇄ Other way", "⇄ Diğer yön")) {
                s.variant = opposite.id
                s.focus = nearestStopIn(opposite, d.stops[s.focus])
                render()
            })
            if (d.others.size > 2) add(chip(tr("Variants ${d.others.size}", "Güzergâh ${d.others.size}")) { chooseVariant(s, d) })
            if (v.ntrips > 0) add(chip(if (s.timetable) tr("Stops", "Duraklar") else tr("Timetable", "Saatler")) {
                s.timetable = !s.timetable
                if (s.day == 0) s.day = n.today
                render()
            })
            if (d.notices.isNotEmpty()) add(chip("⚠ ${d.notices.size}", if (s.notes) 0xFFFFB74D.toInt() else 0x99FF9800.toInt(), 0xFFFFCC80.toInt()) {
                s.notes = !s.notes
                render()
            })
            if (s.timetable) {
                val sat = 1 shl 5; val sun = 1 shl 6; val weekday = 0x1F
                for ((label, mask) in listOf(tr("Weekdays", "Hafta içi") to weekday, tr("Sat", "Cmt") to sat, tr("Sun", "Paz") to sun)) {
                    val on = s.day and mask != 0
                    add(chip(label, if (on) C.ACCENT else C.CARD, if (on) C.ACCENT else C.TEXT) {
                        s.day = if (mask == weekday) 1 else mask
                        render()
                    })
                }
            }
            if (bar.childCount > 0) sheetPinned.addView(HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false; addView(bar) })
            // notices only when asked for (the ⚠ chip): a short scrolling box, so the stops stay in view
            if (s.notes && d.notices.isNotEmpty()) {
                val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(8), dp(4), dp(8), dp(4)) }
                for (nt in d.notices) box.addView(text(tr("⚠ İETT", "⚠ İETT") + " · ${nt.kind} · ${nt.at}\n${nt.msg}", 12.5f, 0xFFFFCC80.toInt()).apply { setPadding(0, dp(3), 0, dp(3)) })
                val cap = CappedLinear(this).apply { maxH = dp(104); background = outline(dpf(8), 0x99FF9800.toInt()) }
                cap.addView(ScrollView(this).apply { isVerticalScrollBarEnabled = false; addView(box) }, lpL(MATCH, WRAP))
                sheetPinned.addView(cap, lpL(MATCH, WRAP).apply { bottomMargin = dp(4) })
            }

            val views = ArrayList<View>()
            var focusRow: View? = null
            if (s.timetable) {
                views.addAll(timetable(s, d))
            } else {
                if (v.mode == Mode.DOLMUS) views.add(smallNote(tr("No published times: it leaves when full and stops where you wave or ask. “On the way” marks places along the route. ",
                    "Yayımlanmış saati yok: doldukça kalkar, el kaldırınca ya da isteyince durur. “Yol üstü” güzergâh üzerindeki noktalardır. ") +
                    if (City.istanbul) tr("Source: İBB Open Data.", "Kaynak: İBB Açık Veri.") else tr("Source: OpenStreetMap.", "Kaynak: OpenStreetMap.")))
                else if (v.mode != Mode.BUS && v.ntrips == 0) views.add(smallNote(tr("Metro, tram and ferry lines come from OpenStreetMap, without timetables.",
                    "Metro, tramvay ve vapur hatları OpenStreetMap'ten gelir; saatleri yoktur.")))
                else if (v.ntrips == 0 && !City.timetables) views.add(smallNote(tr("${City.operator} publishes no open timetables; this line comes from OpenStreetMap.",
                    "${City.operator} açık saat verisi yayımlamıyor; bu hat OpenStreetMap'ten gelir.")))
                v.stops.forEachIndexed { i, sid ->
                    val st = d.stops[sid] ?: return@forEachIndexed
                    val next = if (v.ntrips > 0 && i < v.stops.size - 1) Times.next(d.trips, v.dists, i, n.sec, n.today, n.yesterday, 1).firstOrNull() else null
                    val r = stopRow(i, v.stops.size, st.name, next?.let { Times.clock(it) } ?: "", col, sid == s.focus) {
                        show(Screen.StopS(sid))
                    }
                    if (sid == s.focus && i > 0) focusRow = r
                    views.add(r)
                }
            }
            body(*views.toTypedArray())
            focusRow?.let { fr -> sheetScroll.post { sheetScroll.scrollTo(0, maxOf(0, fr.top - dp(56))) } }
            // fit the route once the sheet has its new height, so none of it hides behind the sheet
            if (fit) sheet.post { updatePads(); fitGeom(d.geom) }
        }
    }

    /** A one-line-ish explanation in the label grey, with little padding (compact screens). */
    private fun smallNote(s: String) = text(s, 12f, C.DIM).apply { setPadding(dp(6), dp(2), dp(6), dp(4)) }

    private fun nearestStopIn(v: Store.Variant, from: Store.StopR?): Int {
        if (from == null) return v.stops.firstOrNull() ?: 0
        val st = store.stops(v.stops)
        return v.stops.minByOrNull { id -> st[id]?.let { Geo.dist(from.lat, from.lon, it.lat, it.lon) } ?: Double.MAX_VALUE } ?: 0
    }

    private fun chooseVariant(s: Screen.LineS, d: LineData) {
        val sheet = Sheet(this, C.ACCENT).header(tr(d.v.ref + " variants", d.v.ref + " · güzergâhlar"), tr("Other routes this line runs", "Bu hattın diğer güzergâhları"))
        for (o in d.others) sheet.item(Ic.ROUTE, "→ ${o.headsign}", sub = tr("${o.stops.size} stops", "${o.stops.size} durak") +
            (if (o.ntrips > 0) tr(" · ${o.ntrips} trips/week", " · haftada ${o.ntrips} sefer") else "")) {
            inBg {
                val f = nearestStopIn(o, d.stops[s.focus])
                main.post { if (isDestroyed) return@post; s.variant = o.id; s.focus = f; render() }
            }
        }
        sheet.show()
    }

    private fun fitGeom(g: List<DoubleArray>) {
        var x0 = 1.0; var y0 = 1.0; var x1 = 0.0; var y1 = 0.0
        for (p in g) { val b = Clip.bounds(p); x0 = minOf(x0, b[0]); y0 = minOf(y0, b[1]); x1 = maxOf(x1, b[2]); y1 = maxOf(y1, b[3]) }
        if (x1 > x0) map.fit(doubleArrayOf(x0, y0, x1, y1), 16.0)
    }

    private fun timetable(s: Screen.LineS, d: LineData): List<View> {
        val v = d.v
        val idx = v.stops.indexOf(s.focus).takeIf { it >= 0 && it < v.stops.size - 1 } ?: 0
        val st = d.stops[v.stops[idx]]
        val out = ArrayList<View>()
        val sat = 1 shl 5; val sun = 1 shl 6; val weekday = 0x1F
        out.add(smallNote(tr("At ${st?.name ?: "the first stop"}", "${st?.name ?: "İlk durak"}") +
            if (idx > 0) tr(" · estimated from the first stop", " · ilk duraktan tahmini") else ""))
        val dayMask = if (s.day and weekday != 0 && s.day and (sat or sun) == 0) (s.day and weekday).let { if (it == 0) 1 else it } else s.day
        val times = Times.all(d.trips, v.dists, idx, dayMask)
        if (times.isEmpty()) { out.add(smallNote(tr("No trips on this day.", "Bu gün sefer yok."))); return out }
        val byHour = times.groupBy { (it / 3600) }
        for ((h, l) in byHour.toSortedMap()) {
            val r = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setPadding(dp(6), dp(1), dp(6), dp(1)) }
            r.addView(text(String.format(java.util.Locale.US, "%02d", h % 24), 14f, C.ACCENT, bold = true), lpL(dp(30), WRAP))
            r.addView(text(l.joinToString("  ") { String.format(java.util.Locale.US, "%02d", (it / 60) % 60) }, 14f).apply { fontFeatureSettings = "tnum" }, lpL(0, WRAP, 1f))
            out.add(r)
        }
        return out
    }

    // ------------------------------------------------------------------ place
    private fun renderPlace(s: Screen.PlaceS, t: Int) {
        header(tr("Place", "Yer"), null)
        loading()
        map.circle = null
        val n = now()
        load(t, {
            val p = store.poi(s.id) ?: return@load null
            p to nearby(p.lat, p.lon, 400.0)
        }) { (p, rows) ->
            header(p.name.ifEmpty { p.label }, p.label)
            val tags = p.info.lines().filter { it.contains('=') }.associate { it.substringBefore('=') to it.substringAfter('=') }
            val views = ArrayList<View>()
            views.add(routeButtons(Pt(p.lat, p.lon, p.name.ifEmpty { p.label }), "poi:${p.id}", s.mine))
            fun info(label: String, value: String?, action: (() -> Unit)? = null) {
                if (value.isNullOrBlank()) return
                val r = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL; setPadding(dp(6), dp(6), dp(6), dp(6))
                    if (action != null) { background = ripple(null); setOnClickListener { action() } }
                }
                r.addView(text(label, 12f, C.DIM))
                r.addView(text(value, 15f, if (action != null) C.ACCENT else C.TEXT))
                views.add(r)
            }
            val addr = listOfNotNull(
                listOfNotNull(tags["addr:street"], tags["addr:housenumber"]).joinToString(" ").ifEmpty { null },
                tags["addr:neighbourhood"] ?: tags["addr:suburb"], tags["addr:district"], tags["addr:city"],
            ).joinToString(", ")
            info(tr("Address", "Adres"), addr)
            info(tr("Opening hours", "Çalışma saatleri"), tags["opening_hours"]?.replace(";", "\n"))
            val phone = tags["phone"] ?: tags["contact:phone"] ?: tags["mobile"] ?: tags["contact:mobile"]
            info(tr("Phone", "Telefon"), phone) {
                // a phone without a dialer app (debloated, tablet) must not crash on the tap
                try { startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:" + phone!!.split(';').first().replace(" ", "")))) }
                catch (_: Exception) { android.widget.Toast.makeText(this, tr("No phone app to call with", "Arama yapacak telefon uygulaması yok"), android.widget.Toast.LENGTH_SHORT).show() }
            }
            val web = tags["website"] ?: tags["contact:website"] ?: tags["url"]
            info(tr("Website", "Web sitesi"), web) { open(web!!) }
            info("Instagram", tags["contact:instagram"]) { open(tags["contact:instagram"]!!.let { if (it.startsWith("http")) it else "https://instagram.com/$it" }) }
            info(tr("Email", "E-posta"), tags["email"] ?: tags["contact:email"])
            info(tr("Cuisine", "Mutfak"), tags["cuisine"]?.split(';')?.joinToString(", ") { Poi.pretty(it) })
            info(tr("Brand / operator", "Marka / işletmeci"), tags["brand"] ?: tags["operator"])
            info(tr("Wheelchair", "Tekerlekli sandalye"), tags["wheelchair"])
            info(tr("Description", "Açıklama"), tags["description"])
            info(tr("Name in English", "İngilizce adı"), tags["name:en"])
            if (rows.isNotEmpty()) {
                views.add(text(tr("Lines within 400 m", "400 m içindeki hatlar"), 14f, C.TEXT, bold = true).apply { setPadding(dp(6), dp(12), dp(6), dp(4)) })
                views.addAll(nearRows(rows, n.sec, p.lat, p.lon))
            }
            body(*views.toTypedArray())
            val x = Geo.mx(p.lon); val y = Geo.my(p.lat)
            showWeb(rows, x, y)
            map.dots = map.dots.dropLast(1) + MapView.Dot(x, y, Poi.color(p.cat), 5.5f, 0xFF000000.toInt())
            if (map.zoom < 15) map.centerOn(p.lat, p.lon, 16.0) else map.invalidate()
        }
    }

    private fun open(url: String) {
        try { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(if (url.startsWith("http")) url else "https://$url"))) } catch (_: Exception) {}
    }

    // ------------------------------------------------------------------ search
    private fun doSearch() {
        val q = search.text.toString().trim()
        if (q.isEmpty()) return
        if (!store.ready) { show(Screen.Welcome, replaceAll = true); return }
        val cur = stack.lastOrNull()
        if (cur is Screen.Search && cur.pack == null) { stack[stack.size - 1] = Screen.Search(q); render() }
        else { resetSearchFilters(); show(Screen.Search(q)) }
    }

    private fun resetSearchFilters() { searchKinds = Store.Kinds.ALL; searchCats = null }

    private fun renderSearch(s: Screen.Search, t: Int) {
        val pack = s.pack?.let { n -> packs().firstOrNull { it.name == n } }
        if (s.pack != null && pack == null) { back(); return } // deleted meanwhile
        val title = pack?.name ?: "“${s.q}”"
        header(title, null)
        loading()
        map.circle = null
        // (while the filters change, the old results stay until the new ones are there)
        if (!map.dimmed) { map.lines = emptyList(); map.dots = emptyList() }
        found = emptyList()
        val near = Geo.lat(map.cy) to Geo.lon(map.cx)
        val view = map.visibleNorm()
        searchedAt = view
        // the visible part as lat0, lon0, lat1, lon1
        val box = doubleArrayOf(Geo.lat(view[3]), Geo.lon(view[0]), Geo.lat(view[1]), Geo.lon(view[2]))
        val kinds = if (pack != null) Store.Kinds.PLACES else searchKinds
        val cats = searchCats
        fun inView(x: Double, y: Double) = x in view[0]..view[2] && y in view[1]..view[3]
        class Found(val hits: List<Store.Hit>, val glowLines: Map<Long, List<List<DoubleArray>>>)
        load(t, {
            val terms = pack?.terms?.map { Text.norm(it) }?.filter { it.isNotEmpty() } ?: listOf(Text.norm(s.q))
            val hits = if (pack != null) store.placeHits(store.placesMatching(terms, true, near, cats, Store.MAX_HITS, light = true), near)
            else store.search(s.q, near, kinds, cats)
            // lines with a stretch inside the visible map glow too
            val gl = LinkedHashMap<Long, List<List<DoubleArray>>>()
            for (h in hits.filter { it.kind == Store.HitKind.LINE }.take(8)) {
                val geoms = store.variantsOfLine(h.id.toInt()).take(2).map { v -> store.geometry(v).map { Pieces.merc(it) } }
                if (geoms.any { g -> g.any { p -> (0 until p.size / 2).any { inView(p[2 * it], p[2 * it + 1]) } } }) gl[h.id] = geoms
            }
            Found(hits, gl)
        }) { f ->
            val hits = f.hits
            // every hit is on the map, all of them, not just the listed ones: pan or zoom out to see the rest
            val glowDots = ArrayList<MapView.Dot>()
            val glowLines = ArrayList<MapView.Line>()
            var onScreen = 0
            val visible = BooleanArray(hits.size)
            hits.forEachIndexed { i, h ->
                if (h.kind == Store.HitKind.LINE) {
                    if (f.glowLines.containsKey(h.id)) { visible[i] = true; f.glowLines[h.id]?.forEach { g -> glowLines.add(MapView.Line(g, h.color, 3f, casing = false, glow = true)) } }
                } else {
                    val x = Geo.mx(h.lon); val y = Geo.my(h.lat)
                    visible[i] = inView(x, y)
                    if (visible[i] && h.kind == Store.HitKind.PLACE) onScreen++
                    glowDots.add(MapView.Dot(x, y, h.color, 4.5f, 0xFF000000.toInt(), glow = true))
                }
            }
            // a kind at the cap may have more matches than were fetched
            val capped = listOf(Store.HitKind.LINE, Store.HitKind.STOP, Store.HitKind.PLACE, Store.HitKind.STREET).any { k -> hits.count { it.kind == k } >= Store.MAX_HITS }
            val count = if (capped) "${hits.size}+" else "${hits.size}"
            header(title, (if (hits.isEmpty()) tr("Nothing found", "Sonuç yok") else tr("$count results", "$count sonuç")) +
                (if (onScreen > 0) tr(" · $onScreen places on screen", " · ekranda $onScreen yer") else "") +
                (if (kinds != Store.Kinds.ALL && pack == null || cats != null) tr(" · filtered", " · filtreli") else ""))
            val views = ArrayList<View>()
            views.add(searchFilters(kinds, cats, pack, s.q))
            if (pack != null && pack.terms.isNotEmpty()) views.add(note(pack.terms.joinToString(" · ")))
            if (hits.isEmpty() && pack != null) views.add(note(tr("No place matches this pack. Edit it to change the names.",
                "Bu pakete uyan yer yok. Adları değiştirmek için paketi düzenleyin.")))
            body(*views.toTypedArray())
            // the rows themselves fill in as the list scrolls: thousands of views at once would stall the sheet
            if (pack == null) {
                OnlineSearch.coordinates(s.q)?.let { (la, lo) ->
                    sheetBody.addView(row(text("⌖", 17f), String.format(java.util.Locale.US, "%.5f, %.5f", la, lo), if (onMap(la, lo)) tr("Go to these coordinates", "Bu koordinatlara git") else tr("Not on a downloaded map", "İndirilen haritaların dışında")) {
                        hideKeyboard(); search.clearFocus(); if (goTo(la, lo, 16.0)) show(Screen.Area(la, lo, 400.0))
                    })
                }
                online?.takeIf { it.q == s.q && it.city == City.id }?.let { o ->
                    sheetBody.addView(text(tr("From OpenStreetMap", "OpenStreetMap'ten") + (o.found?.let { " · ${it.size}" } ?: ""), 13f, C.DIM, bold = true).apply { setPadding(dp(6), dp(10), dp(6), dp(2)) })
                    if (o.found == null) sheetBody.addView(note(o.error ?: tr("Asking OpenStreetMap…", "OpenStreetMap'e soruluyor…")))
                    else if (o.found!!.isEmpty()) sheetBody.addView(note(tr("Nothing found there either.", "Orada da sonuç yok.")))
                    for (x in o.found ?: emptyList()) {
                        glowDots.add(MapView.Dot(Geo.mx(x.lon), Geo.my(x.lat), C.ACCENT, 4.5f, 0xFF000000.toInt(), glow = true))
                        sheetBody.addView(row(View(this).apply { background = oval(C.ACCENT) }, x.name, x.more, leadSize = dp(12)) { hideKeyboard(); search.clearFocus(); if (goTo(x.lat, x.lon, 16.5)) show(Screen.Area(x.lat, x.lon, 400.0)) else toast(tr("Not on a downloaded map", "İndirilen haritaların dışında")) })
                    }
                }
                val want = Text.norm(s.q)
                val own = Places.get(this).all.filter { want in Text.norm(it.name + " " + it.note) }
                for (p in own.take(8)) sheetBody.addView(row(text(p.glyph, 15f), p.name, tr("My place", "Yerim") + p.note.lines().first().let { if (it.isBlank()) "" else " · $it" }) { hideKeyboard(); search.clearFocus(); placePages.open(p) })
                if (Style.fishing) Fishing.get(this)?.let { fg ->
                    for (w in fg.waters.filter { want in Text.norm(it.name) }.take(6)) sheetBody.addView(row(text(fishPages.glyph(w), 15f), w.name, tr("Fishing", "Balıkçılık")) { hideKeyboard(); search.clearFocus(); if (!w.sea) goTo(w.lat, w.lon, 12.5); show(Screen.WaterS(w.id)) })
                    for (x in fg.fish.values.filter { want in Text.norm(it.name) || want in Text.norm(it.other) }.take(6)) sheetBody.addView(row(FishArt.Plate(this, x.id, true), x.name, x.latin) { hideKeyboard(); search.clearFocus(); val (la, lo) = here(); show(Screen.FishS(x.id, la, lo)) })
                }
            }
            var lastKind = -1
            var shown = 0
            fun addRows(n: Int) {
                val end = minOf(hits.size, shown + n)
                for (i in shown until end) {
                    val h = hits[i]
                    if (h.kind != lastKind) {
                        lastKind = h.kind
                        val label = when (h.kind) {
                            Store.HitKind.LINE -> tr("Lines", "Hatlar"); Store.HitKind.STOP -> tr("Stops", "Duraklar")
                            Store.HitKind.PLACE -> tr("Places", "Yerler"); else -> tr("Streets", "Sokaklar")
                        }
                        val k = h.kind
                        val nk = hits.count { it.kind == k }
                        sheetBody.addView(text("$label · $nk", 13f, C.DIM, bold = true).apply { setPadding(dp(6), dp(10), dp(6), dp(2)) })
                    }
                    val lead: View = if (h.badge != null) badge(h.badge, h.color) else View(this).apply { background = oval(h.color) }
                    sheetBody.addView(row(lead, h.title, h.sub + if (visible[i]) tr(" · in view", " · görünümde") else "", leadSize = if (h.badge != null) 0 else dp(12)) {
                        hideKeyboard(); search.clearFocus()
                        pick(h)
                    })
                }
                shown = end
                if (shown >= hits.size) moreRows = null
            }
            addRows(60)
            if (shown < hits.size) moreRows = { addRows(150) }
            else if (pack == null && online?.let { it.q == s.q && it.city == City.id } != true) sheetBody.addView(button(tr("Search online (OpenStreetMap)", "Çevrimiçi ara (OpenStreetMap)"), C.CARD, C.TEXT) { hideKeyboard(); askOnline(s.q) }, lpL(WRAP, WRAP).apply { topMargin = dp(10) })
            map.lines = glowLines
            map.dots = glowDots
            found = hits.filter { it.kind != Store.HitKind.LINE }
        }
    }

    /** What OpenStreetMap answered to a search ([found] null: not yet, or [error]). */
    private class Online(val q: String, val city: String) { var found: List<OnlineSearch.Found>? = null; var error: String? = null }
    private var online: Online? = null

    private fun askOnline(q: String) {
        val o = Online(q, City.id); online = o
        val box = City.d.area
        render()
        kotlin.concurrent.thread(isDaemon = true, name = "online") {
            try { val l = OnlineSearch.ask(this, q, box); main.post { o.found = l } } catch (e: Exception) { main.post { o.error = e.message } }
            main.post { if (!isDestroyed && online === o && (stack.lastOrNull() as? Screen.Search)?.q == q) render() }
        }
    }

    /** The part of the map that was in sight at the last search, and the button for searching again where it is now. */
    private var searchedAt: DoubleArray? = null
    private var searchHere: View? = null
    private fun movedAway(): Boolean {
        val a = searchedAt ?: return false; val b = map.visibleNorm()
        return stack.lastOrNull() is Screen.Search && (kotlin.math.abs((a[0] + a[2]) - (b[0] + b[2])) > .6 * (b[2] - b[0]) || kotlin.math.abs((a[1] + a[3]) - (b[1] + b[3])) > .6 * kotlin.math.abs(b[3] - b[1]))
    }

    // ------------------------------------------------------------------ query packs ("Shops - common": a101, migros, bim, şok)
    private class Pack(val name: String, val terms: List<String>)

    private fun packs(): List<Pack> {
        val prefs = City.prefs(this)
        val raw = prefs.getString("packs", null)
            ?: return listOf(Pack(tr("Shops - common", "Marketler - yaygın"), listOf("a101", "migros", "bim", "şok")))
        val out = ArrayList<Pack>()
        try {
            val arr = org.json.JSONArray(raw)
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                val t = o.getJSONArray("terms")
                out.add(Pack(o.getString("name"), List(t.length()) { t.getString(it) }))
            }
        } catch (_: Exception) {
        }
        return out
    }

    private fun savePacks(l: List<Pack>) {
        val arr = org.json.JSONArray()
        for (p in l) arr.put(org.json.JSONObject().put("name", p.name).put("terms", org.json.JSONArray(p.terms)))
        City.prefs(this).edit().putString("packs", arr.toString()).apply()
    }

    private fun runPack(p: Pack) {
        if (!store.ready) { show(Screen.Welcome, replaceAll = true); return }
        resetSearchFilters()
        if (stack.lastOrNull() is Screen.Search) stack.removeAt(stack.size - 1)
        show(Screen.Search("", p.name))
    }

    /** The list of packs: tap one to search it, long-press to edit or delete. */
    private fun packsDialog() {
        val l = packs()
        val sheet = Sheet(this, C.ACCENT).header(tr("Query packs", "Arama paketleri"), tr("Several searches in one tap. Hold a pack to edit or delete it.", "Tek dokunuşta birkaç arama. Düzenlemek ya da silmek için pakete basılı tutun."))
            .item(Ic.ADD, tr("New pack", "Yeni paket")) { editPack(null) }
        if (l.isNotEmpty()) sheet.section(tr("Your packs", "Paketleriniz"))
        for (p in l) sheet.item(Ic.SEARCH, p.name, sub = p.terms.joinToString(", "), onLong = { packMenu(p) }) { runPack(p) }
        sheet.show()
    }

    private fun packMenu(p: Pack) {
        Sheet(this, C.ACCENT).header(p.name, p.terms.joinToString(", "))
            .item(Ic.SEARCH, tr("Search", "Ara")) { runPack(p) }
            .item(Ic.EDIT, tr("Edit", "Düzenle")) { editPack(p) }
            .item(Ic.DELETE, tr("Delete", "Sil"), danger = true) {
                android.app.AlertDialog.Builder(this).setTitle(tr("Delete “${p.name}”?", "“${p.name}” silinsin mi?"))
                    .setPositiveButton(tr("Delete", "Sil")) { _, _ ->
                        savePacks(packs().filterNot { it.name == p.name })
                        if ((stack.lastOrNull() as? Screen.Search)?.pack == p.name) back()
                    }
                    .setNegativeButton(tr("Cancel", "İptal"), null).show()
            }
            .show()
    }

    /** Create ([old] = null) or change a pack. [add] pre-fills one more name (from "Add to pack"). */
    private fun editPack(old: Pack?, add: String? = null) {
        val name = EditText(this).apply {
            setSingleLine(); hint = tr("Pack name, e.g. Shops - common", "Paket adı, ör. Marketler - yaygın")
            setText(old?.name ?: "")
        }
        val terms = EditText(this).apply {
            hint = tr("One name per line or comma-separated:\na101, migros, bim, şok", "Her satıra bir ad ya da virgülle ayırın:\na101, migros, bim, şok")
            minLines = 3; gravity = Gravity.TOP
            setText(((old?.terms ?: emptyList()) + listOfNotNull(add)).distinct().joinToString("\n"))
        }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(8), dp(20), 0)
            addView(name); addView(terms)
            addView(text(tr("Matches whole words in place names and brands, so “şok” won't find “sokak”.",
                "Yer adlarında ve markalarda tam kelime arar; “şok” “sokak”ı bulmaz."), 12f, C.DIM).apply { setPadding(dp(4), dp(6), dp(4), 0) })
        }
        android.app.AlertDialog.Builder(this).setTitle(if (old == null) tr("New pack", "Yeni paket") else tr("Edit pack", "Paketi düzenle")).setView(box)
            .setPositiveButton(tr("Save", "Kaydet")) { _, _ ->
                val t = terms.text.toString().split(',', '\n').map { it.trim() }.filter { it.isNotEmpty() }.distinct()
                val n = name.text.toString().trim().ifEmpty { t.take(3).joinToString(", ") }
                if (t.isEmpty()) return@setPositiveButton
                val l = packs().toMutableList()
                val at = l.indexOfFirst { it.name == (old?.name ?: n) }.takeIf { it >= 0 }
                l.removeAll { it.name == n || it.name == old?.name }
                l.add((at ?: 0).coerceAtMost(l.size), Pack(n, t))
                savePacks(l)
                runPack(Pack(n, t))
            }
            .setNegativeButton(tr("Cancel", "İptal"), null).show()
        name.requestFocus()
    }

    /** Adds a typed search to a pack (or a new one). */
    private fun addToPack(q: String) {
        val l = packs()
        val sheet = Sheet(this, C.ACCENT).header(tr("Add “$q” to…", "“$q” şuna ekle…"))
            .item(Ic.ADD, tr("New pack", "Yeni paket")) { editPack(null, q) }
        if (l.isNotEmpty()) sheet.section(tr("Your packs", "Paketleriniz"))
        for (p in l) sheet.item(Ic.SEARCH, p.name, sub = p.terms.joinToString(", ")) {
            savePacks(l.map { if (it === p) Pack(p.name, (p.terms + q).distinct()) else it })
            android.widget.Toast.makeText(this, tr("Added to ${p.name}", "${p.name} paketine eklendi"), android.widget.Toast.LENGTH_SHORT).show()
        }
        sheet.show()
    }

    // a getter, so the names follow the language chosen after the activity was created
    private val placeCats get() = listOf(
        Poi.FOOD to tr("Food & drink", "Yeme içme"), Poi.GROCERY to tr("Groceries & bakeries", "Market ve fırınlar"),
        Poi.SHOP to tr("Other shops", "Diğer dükkânlar"), Poi.HEALTH to tr("Health & pharmacies", "Sağlık ve eczaneler"),
        Poi.MONEY to tr("Banks & ATMs", "Banka ve ATM'ler"), Poi.TRANSPORT to tr("Transport & fuel", "Ulaşım ve akaryakıt"),
        Poi.CULTURE to tr("Culture & sights", "Kültür ve gezilecek yerler"), Poi.LODGING to tr("Hotels", "Oteller"),
        Poi.WORSHIP to tr("Places of worship", "İbadet yerleri"), Poi.EDUCATION to tr("Schools & libraries", "Okul ve kütüphaneler"),
        Poi.PUBLIC to tr("Public services", "Kamu hizmetleri"), Poi.LEISURE to tr("Parks & sport", "Park ve spor"),
        Poi.PLACE to tr("Neighbourhoods & towns", "Mahalle ve ilçeler"), Poi.OTHER to tr("Other", "Diğer"),
    )

    /** Toggle chips for what the search looks for, plus a list to pick place types. */
    private fun searchFilters(kinds: Int, cats: Set<Int>?, pack: Pack?, q: String): View {
        val bar = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setPadding(0, dp(2), 0, dp(4)) }
        searchHere = button(tr("Search this area", "Bu bölgede ara"), C.ACCENT, C.ACCENT) { render() }.apply { visibility = View.GONE }
        bar.addView(searchHere, lpL(WRAP, WRAP).apply { rightMargin = dp(6) })
        if (pack != null) {
            bar.addView(button(tr("Edit pack", "Paketi düzenle"), C.CARD, C.TEXT) { editPack(pack) }, lpL(WRAP, WRAP).apply { rightMargin = dp(6) })
        } else {
            for ((label, bit) in listOf(tr("Lines", "Hatlar") to Store.Kinds.LINES, tr("Stops", "Duraklar") to Store.Kinds.STOPS,
                tr("Places", "Yerler") to Store.Kinds.PLACES, tr("Streets", "Sokaklar") to Store.Kinds.STREETS)) {
                val on = kinds and bit != 0
                bar.addView(button(label, if (on) C.ACCENT else C.CARD, if (on) C.ACCENT else C.DIM) {
                    val k = kinds xor bit
                    searchKinds = if (k == 0) Store.Kinds.ALL else k
                    render()
                }, lpL(WRAP, WRAP).apply { rightMargin = dp(6) })
            }
        }
        val placeCats = placeCats
        val n = cats?.size ?: placeCats.size
        bar.addView(button(tr("Place types ($n/${placeCats.size})", "Yer türleri ($n/${placeCats.size})"), if (cats != null) C.ACCENT else C.CARD, if (cats != null) C.ACCENT else C.TEXT) {
            // a bottom sheet like every other menu (was a list dialog); swiping it away changes nothing
            val checked = BooleanArray(placeCats.size) { cats == null || placeCats[it].first in cats }
            val sh = Sheet(this, C.ACCENT).header(tr("Show these places", "Bu yerleri göster"), tr("Switch types on or off, then Apply", "Türleri açıp kapatın, sonra Uygula'ya dokunun"))
                .item(Ic.CHECK, tr("Apply", "Uygula")) {
                    val sel = placeCats.indices.filter { checked[it] }.map { placeCats[it].first }
                    searchCats = if (sel.size == placeCats.size) null else sel.toSet()
                    render()
                }
                .item(Ic.RESTORE, tr("All", "Tümü")) { searchCats = null; render() }
                .section(tr("Place types", "Yer türleri"))
            placeCats.forEachIndexed { i, (_, label) -> sh.toggle(null, label, checked[i]) { on -> checked[i] = on } }
            sh.show()
        }, lpL(WRAP, WRAP).apply { rightMargin = dp(6) })
        if (pack == null && q.isNotBlank()) bar.addView(button(tr("+ Pack", "+ Paket"), C.CARD, C.TEXT) { addToPack(q.trim()) }, lpL(WRAP, WRAP).apply { rightMargin = dp(6) })
        if (pack == null && q.isNotBlank()) bar.addView(button(tr("Search online", "Çevrimiçi ara"), C.CARD, C.TEXT) { hideKeyboard(); askOnline(q) })
        return HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false; addView(bar) }
    }

    // ------------------------------------------------------------------ route finder
    private fun openRoute() {
        if (!store.ready) { show(Screen.Welcome, replaceAll = true); return }
        if (stack.lastOrNull() is Screen.Route) render() else show(Screen.Route)
    }

    /** A tapped point, named after the nearest stop or place. */
    private fun pointNamed(lat: Double, lon: Double): Pt {
        val st = store.stopsNear(lat, lon, 300.0, 1).firstOrNull()
        if (st != null) return Pt(lat, lon, if (st.second < 60) st.first.name else tr("Near ${st.first.name}", "${st.first.name} yakını"))
        val p = store.poisNear(lat, lon, 200.0, 1).firstOrNull()
        if (p != null) return p.first.name.ifEmpty { p.first.label }.let { Pt(lat, lon, tr("Near $it", "$it yakını")) }
        return Pt(lat, lon, tr("Point on map", "Haritada nokta"))
    }

    /** Shows a box (normalised mercator) in the part of the map above the sheet. */
    internal fun fitBox(x0: Double, y0: Double, x1: Double, y1: Double) {
        val pad = 0.15 * maxOf(x1 - x0, y1 - y0, 2e-5)
        sheet.post { updatePads(); map.fit(doubleArrayOf(x0 - pad, y0 - pad, x1 + pad, y1 + pad), 16.0) }
    }

    private fun pick(h: Store.Hit) {
        when (h.kind) {
            Store.HitKind.LINE -> inBg {
                val v = store.variantsOfLine(h.id.toInt()).firstOrNull()
                main.post { if (v != null && !isDestroyed) show(Screen.LineS(v.id, v.stops.firstOrNull() ?: 0)) }
            }
            Store.HitKind.STOP -> { map.centerOn(h.lat, h.lon, maxOf(map.zoom, 16.0)); show(Screen.StopS(h.id.toInt())) }
            Store.HitKind.PLACE -> { map.centerOn(h.lat, h.lon, maxOf(map.zoom, 16.5)); show(Screen.PlaceS(h.id)) }
            else -> {
                map.centerOn(h.lat, h.lon, 16.5)
                show(Screen.Area(h.lat, h.lon, 400.0))
            }
        }
    }

    // ------------------------------------------------------------------ settings & sync
    private var syncText: TextView? = null
    private var syncBar: ProgressBar? = null
    private var syncBtn: TextView? = null
    private var syncErr: TextView? = null

    private fun renderWelcome() {
        header(tr("No offline data yet", "Henüz çevrimdışı veri yok"), tr("${City.localName} works offline after one sync",
            "${City.localName} tek bir eşitlemeden sonra çevrimdışı çalışır"))
        map.circle = null; map.lines = emptyList(); map.dots = emptyList()
        body(
            note(tr("Sync downloads the ${City.name} map, places, metro/tram/ferry lines (OpenStreetMap) and ${busWhat()}. " +
                "It needs Wi-Fi and ${City.downloadSize} of download, and takes 10–60 minutes. After that, everything works offline.",
                "Eşitleme ${City.localName} haritasını, yerleri, metro/tramvay/vapur hatlarını (OpenStreetMap) ve ${busWhatAcc()} " +
                    "indirir. Wi-Fi ve ${City.downloadSize} indirme gerekir; 10–60 dakika sürer. Sonrasında her şey çevrimdışı çalışır.")),
            button(tr("Download now (Wi-Fi)", "Şimdi indir (Wi-Fi)"), C.ACCENT, C.ACCENT) { show(Screen.Settings); startSync() },
        )
    }

    private fun renderSettings() {
        // whose data: every city has its own
        val bar = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setPadding(0, dp(2), 0, dp(6)) }
        data.forEachIndexed { i, d ->
            val on = i == map.active
            bar.addView(chip((if (d.store.ready) "" else "⤓ ") + d.def.label, if (on) C.ACCENT else C.CARD, if (on) C.ACCENT else C.TEXT) { if (!on) { map.activate(i); map.showCard(i) } }, lpL(WRAP, WRAP).apply { rightMargin = dp(6) })
        }
        sheetPinned.addView(HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false; addView(bar) })
        header(tr("Settings", "Ayarlar"), tr("Offline data: ${City.localName}", "Çevrimdışı veri: ${City.localName}"))
        map.circle = null; map.lines = emptyList(); map.dots = emptyList()
        val views = ArrayList<View>()
        val info = text("…", 14f).apply { setPadding(dp(6), dp(4), dp(6), dp(8)) }
        views.add(info)
        inBg {
            val s = if (store.ready) {
                val at = store.meta("synced_at")?.toLongOrNull()
                tr("Last sync: ", "Son eşitleme: ") + (at?.let { Fmt.date(it) } ?: "?") + "\n" +
                    (when (City.bus) {
                        City.Bus.EGO -> tr("EGO timetables read: ", "EGO saatleri okundu: ")
                        City.Bus.IETT -> tr("İETT timetable published: ", "İETT saatlerinin yayın tarihi: ")
                        City.Bus.GTFS -> tr("${City.operator} timetable starts: ", "${City.operator} saatlerinin başlangıcı: ")
                        City.Bus.OSM -> tr("Bus routes read: ", "Otobüs güzergâhları okundu: ")
                    }) +
                    (store.meta("gtfs_date") ?: "?") + "\n" +
                    (egoStats()?.let { it + "\n" } ?: "") +
                    store.counts() + "\n" +
                    tr("Size on phone: ", "Telefondaki boyut: ") + Fmt.mb(store.file.length()) +
                    (store.meta("outskirts_missing")?.toIntOrNull()?.takeIf { it > 0 }
                        ?.let { tr("\n$it outer squares were left out (OpenStreetMap server busy). Sync again later to fill them in.",
                            "\n$it dış kare atlandı (OpenStreetMap sunucusu meşgul). Tamamlamak için daha sonra yeniden eşitleyin.") } ?: "") +
                    if (City.istanbul && !store.hasLand) tr("\nCoastline: not complete in this sync (sea is drawn as land)",
                        "\nKıyı şeridi: bu eşitlemede eksik (deniz kara olarak çizildi)") else ""
            } else tr("No offline data yet.", "Henüz çevrimdışı veri yok.")
            val sit = if (store.ready) store.meta("situational_at")?.toLongOrNull()?.let { at ->
                val checked = store.meta("situational_lines")?.substringBefore('/') ?: "?"
                val newTimes = store.meta("situational_lines")?.substringAfter('/') ?: "?"
                val noticed = store.noticed().size
                tr("Last situational sync: ${Fmt.date(at)} · $checked lines checked, $newTimes routes with new times · $noticed lines with announcements",
                    "Son güncel durum eşitlemesi: ${Fmt.date(at)} · $checked hat denetlendi, $newTimes güzergâhın saati yenilendi · $noticed hatta duyuru var")
            } ?: tr("No situational sync yet.", "Henüz güncel durum eşitlemesi yapılmadı.") else ""
            main.post { info.text = s; sitInfo?.text = sit }
        }
        syncBtn = button("", C.ACCENT, C.ACCENT) {
            if (sync.running) SyncService.stop(this) else startSync()
        }
        views.add(syncBtn!!)
        syncBar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply { max = 1000 }
        views.add(syncBar!!.also { it.layoutParams = lpL(MATCH, dp(16)).apply { topMargin = dp(10) } })
        syncText = text("", 13f, C.DIM).apply { setPadding(dp(6), dp(2), dp(6), dp(2)) }
        views.add(syncText!!)
        syncErr = text("", 13f, C.RED).apply { setPadding(dp(6), dp(2), dp(6), dp(2)) }
        views.add(syncErr!!)
        // situational sync (only where the operator publishes announcements and today's times)
        if (!City.situational) { sitInfo = null; sitBtn = null } else {
        views.add(text(tr("Situational sync", "Güncel durum eşitlemesi"), 15f, bold = true).apply { setPadding(dp(6), dp(14), dp(6), dp(2)) })
        sitInfo = text("", 13f, C.DIM).apply { setPadding(dp(6), 0, dp(6), dp(6)) }
        views.add(sitInfo!!)
        sitBtn = button("", C.CARD) { if (sync.running) SyncService.stop(this) else startSync(situational = true) }
        views.add(sitBtn!!)
        views.add(note(if (City.ankara) tr(
            "Fetches EGO's latest announcements (route changes, new services, stop notices; shown with ⚠ on lines and stops) and reads every bus line's " +
                "current departure times again from ego.gov.tr, without downloading the map. About 660 pages on Wi-Fi; a few minutes.",
            "EGO'nun son duyurularını (güzergâh değişiklikleri, yeni seferler, durak duyuruları; hatlarda ve duraklarda ⚠ ile gösterilir) alır ve " +
                "her otobüs hattının güncel kalkış saatlerini haritayı indirmeden ego.gov.tr'den yeniden okur. Wi-Fi ile yaklaşık 660 sayfa; birkaç dakika.")
        else tr(
            "Fetches İETT's current announcements (cancelled trips, detours, closed roads; shown with ⚠ on the lines) and today's planned " +
                "departure times of every bus line, without downloading the map again. About 800 small requests on Wi-Fi; usually under a minute.",
            "İETT'nin güncel duyurularını (iptal edilen seferler, güzergâh değişiklikleri, kapalı yollar; hatlarda ⚠ ile gösterilir) ve her otobüs " +
                "hattının bugünkü planlı kalkış saatlerini haritayı yeniden indirmeden alır. Wi-Fi ile yaklaşık 800 küçük istek; genelde bir dakikadan kısa.")))
        }
        // line looks
        views.add(text(tr("Lines on the map", "Haritadaki hatlar"), 15f, bold = true).apply { setPadding(dp(6), dp(14), dp(6), dp(2)) })
        views.add(slider(tr("Bus web thickness", "Otobüs ağı kalınlığı"), Style.webWidth, 0.3f, 2f) { Style.webWidth = it })
        views.add(slider(tr("Bus web brightness", "Otobüs ağı parlaklığı"), Style.webAlpha, 0.15f, 2f) { Style.webAlpha = it })
        views.add(slider(tr("Metro, tram and ferry thickness", "Metro, tramvay ve vapur kalınlığı"), Style.railWidth, 0.3f, 2f) { Style.railWidth = it })
        views.add(slider(tr("Selected lines thickness", "Seçili hat kalınlığı"), Style.lineWidth, 0.4f, 2f) { Style.lineWidth = it })
        views.add(note(tr(
            "Full sync runs only on Wi-Fi (never mobile data). It downloads ${City.downloadSize} and takes 10–60 minutes; you can leave the app. " +
                "If it stops, the next sync continues where it left off. Nothing runs in the background otherwise.\n\n",
            "Tam eşitleme yalnızca Wi-Fi ile çalışır (asla mobil veriyle değil). ${City.downloadSize} indirir ve 10–60 dakika sürer; uygulamadan çıkabilirsiniz. " +
                "Durursa bir sonraki eşitleme kaldığı yerden devam eder. Bunun dışında arka planda hiçbir şey çalışmaz.\n\n",
        ) + City.mapSourceText))
        views.add(note(
            if (City.ankara) tr("EGO publishes departure times at the first stop and the trip's length; times at later stops are estimated from them. " +
                "Stops EGO lists without a map position are placed by name near the line, or estimated between their neighbours. On holidays EGO runs the Saturday times.",
                "EGO ilk duraktaki kalkış saatlerini ve sefer süresini yayımlar; sonraki duraklardaki saatler bunlardan tahmin edilir. " +
                    "EGO'nun konumsuz listelediği duraklar adlarına göre hattın yakınına yerleştirilir ya da komşu duraklar arasında tahmin edilir. Bayramlarda EGO cumartesi saatlerini uygular.")
            else if (!City.timetables) tr("${City.operator} publishes no open timetables, so bus lines show their route and stops only. " +
                "The lines are the ones mapped in OpenStreetMap; some may be missing or out of date.",
                "${City.operator} açık saat verisi yayımlamıyor; otobüs hatlarında yalnızca güzergâh ve duraklar görünür. " +
                    "Hatlar OpenStreetMap'te çizilmiş olanlardır; bazıları eksik ya da eski olabilir.")
            else tr("Times at stops after the first are estimated from the first and last stop's scheduled times. Public holidays are not in the timetable.",
                "İlk duraktan sonraki saatler, ilk ve son durağın planlı saatlerinden tahmin edilir. Resmî tatiller saat çizelgesinde yoktur."),
        ))
        views.add(note(
            tr("Map, places, metro, tram and ferry lines © OpenStreetMap contributors (ODbL). ",
                "Harita, yerler, metro, tramvay ve vapur hatları © OpenStreetMap katkıcıları (ODbL). ") + City.busSourceText +
                when { City.istanbul -> tr("\nDolmuş and minibus lines, cameras: İBB Open Data and İBB's public camera pages.", "\nDolmuş ve minibüs hatları, kameralar: İBB Açık Veri ve İBB'nin herkese açık kamera sayfaları.")
                    store.hasDolmus -> tr("\nDolmuş lines: OpenStreetMap; only a few are mapped.", "\nDolmuş hatları: OpenStreetMap; yalnızca birkaçı çizilmiş.")
                    else -> tr("\nDolmuş lines: no open data was found for this city.", "\nDolmuş hatları: bu şehir için açık veri bulunamadı.") } +
                (if (City.istanbul) tr("\nTimes of rail and ferries: Metro İstanbul, Şehir Hatları, İBB Open Data.", "\nRaylı sistem ve vapur saatleri: Metro İstanbul, Şehir Hatları, İBB Açık Veri.") else "") +
                tr("\nSea depth: EMODnet Bathymetry (CC BY 4.0), not for navigation.", "\nDeniz derinliği: EMODnet Bathymetry (CC BY 4.0); seyir için kullanılmaz."),
        ))
        // Hands off to Plain Setup (shared helper, app/plain/update/PlainUpdate.kt).
        views.add(button(app.plain.update.PlainUpdate.label(this), C.CARD) { app.plain.update.PlainUpdate.check(this) })
        // Language (shared helper, app/plain/lang/PlainLang.kt): a dropdown under the row; a change recreates the
        // activity, which then reopens these settings (see onSaveInstanceState / openStore).
        val lang = button(PlainLang.label(), C.CARD) { Sheet.language(this, C.ACCENT) }
        lang.layoutParams = lpL(MATCH, WRAP).apply { topMargin = dp(8) }
        langRow = lang
        views.add(lang)
        body(*views.toTypedArray())
        onSyncChanged()
    }

    /** EGO's placement numbers (written by the sync as "ego_nums"), worded in the current language; older data keeps its English line. */
    private fun egoStats(): String? {
        val n = store.meta("ego_nums")?.split(',')?.mapNotNull { it.toIntOrNull() }?.takeIf { it.size == 9 } ?: return store.meta("ego_stats")
        return tr("${n[0]} of ${n[1]} EGO lines on the map · stops placed by number ${n[2]}, by name ${n[3]}, along the street ${n[4]}, " +
            "estimated ${n[5]}, not found ${n[6]} · ${n[7]} lines drawn along the streets, ${n[8]} from OpenStreetMap routes",
            "${n[0]}/${n[1]} EGO hattı haritada · durak yerleşimi: numarayla ${n[2]}, adla ${n[3]}, sokak boyunca ${n[4]}, " +
                "tahmini ${n[5]}, bulunamayan ${n[6]} · ${n[7]} hat sokaklar boyunca, ${n[8]} hat OpenStreetMap güzergâhlarından çizildi")
    }

    private var sitInfo: TextView? = null
    private var sitBtn: TextView? = null

    /** A labelled slider for a style multiplier; the map is redrawn when it is let go. */
    private fun slider(label: String, value: Float, lo: Float, hi: Float, set: (Float) -> Unit): View {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(6), dp(4), dp(6), dp(4)) }
        val t = text("", 13f, C.TEXT)
        fun label(v: Float) { t.text = tr("$label: ${(v * 100).toInt()} %", "$label: %${(v * 100).toInt()}") }
        label(value)
        col.addView(t)
        col.addView(android.widget.SeekBar(this).apply {
            max = 100
            progress = (((value - lo) / (hi - lo)) * 100).toInt().coerceIn(0, 100)
            setOnSeekBarChangeListener(object : android.widget.SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(sb: android.widget.SeekBar, p: Int, user: Boolean) { label(lo + (hi - lo) * p / 100f) }
                override fun onStartTrackingTouch(sb: android.widget.SeekBar) {}
                override fun onStopTrackingTouch(sb: android.widget.SeekBar) {
                    set(lo + (hi - lo) * sb.progress / 100f)
                    Style.save(prefs)
                    tiles.clear()
                    map.invalidate()
                }
            })
        })
        return col
    }

    private fun startSync(situational: Boolean = false) {
        if (Net.wifi(this) == null) {
            syncErr?.text = tr("Connect to Wi-Fi first. Sync never uses mobile data.", "Önce Wi-Fi'a bağlanın. Eşitleme asla mobil veri kullanmaz.")
            return
        }
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 2)
        }
        SyncService.start(this, situational)
        syncErr?.text = ""
    }

    private fun onSyncChanged() {
        val sit = sync.situational
        syncBtn?.text = if (sync.running && !sit) tr("Stop sync", "Eşitlemeyi durdur")
            else if (store.ready) tr("Full sync (Wi-Fi)", "Tam eşitleme (Wi-Fi)") else tr("Download offline data (Wi-Fi)", "Çevrimdışı veriyi indir (Wi-Fi)")
        sitBtn?.text = if (sync.running && sit) tr("Stop situational sync", "Güncel durum eşitlemesini durdur")
            else tr("Situational sync (Wi-Fi)", "Güncel durum eşitlemesi (Wi-Fi)")
        syncBtn?.isEnabled = !(sync.running && sit)
        sitBtn?.isEnabled = store.ready && !(sync.running && !sit)
        sitBtn?.alpha = if (sitBtn?.isEnabled == true) 1f else 0.4f
        syncBar?.progress = (sync.progress * 1000).toInt()
        syncBar?.visibility = if (sync.running) View.VISIBLE else View.GONE
        syncText?.text = sync.text
        syncErr?.text = sync.error ?: syncErr?.text?.takeIf { !sync.running } ?: ""
    }

    /** Once a second while the app is on the screen: what the syncs (other processes) are doing, and whether one brought new data. */
    private fun lookAtSyncs() {
        data.forEachIndexed { i, d ->
            val s = SyncState.read(this, d.def.id)
            val c = map.cards[i]
            val st = if (s.running) tr("syncing ${(s.progress * 100).toInt()} %", "eşitleniyor %${(s.progress * 100).toInt()}") else ""
            if (c.status != st) { c.status = st; map.invalidate() }
            if (i == map.active && s != sync) { sync = s; onSyncChanged() }
            if (!s.running && d.stamp >= 0 && d.stamp != d.store.file.lastModified()) { d.stamp = d.store.file.lastModified(); openStore(i) }
        }
    }

    // ------------------------------------------------------------------ rows
    internal fun row(lead: View, title: CharSequence, sub: String?, leadSize: Int = 0, subLines: Int = 2, lines: Int = 1, onLong: (() -> Unit)? = null, onClick: () -> Unit): View {
        val r = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(6), dp(5), dp(6), dp(5))
            background = ripple(null)
            setOnClickListener { onClick() }
            if (onLong != null) setOnLongClickListener { onLong(); true }
        }
        if (leadSize > 0) r.addView(lead, lpL(leadSize, leadSize).apply { rightMargin = dp(12); leftMargin = dp(4) })
        else r.addView(lead, lpL(WRAP, WRAP).apply { rightMargin = dp(10) })
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(text(title, 14f, lines = lines))
        if (!sub.isNullOrEmpty()) col.addView(text(sub, 12f, C.DIM, lines = subLines))
        r.addView(col, lpL(0, WRAP, 1f))
        return r
    }

    /** A stop in a line's stop list: a track with a dot, the name and the next time. */
    private fun stopRow(i: Int, n: Int, name: String, time: String, color: Int, focus: Boolean, onClick: () -> Unit): View {
        val r = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(4), 0, dp(6), 0)
            background = ripple(if (focus) outline(dpf(8), 0x99FFD740.toInt()) else null)
            setOnClickListener { onClick() }
        }
        val track = object : View(this) {
            val p = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG)
            override fun onDraw(c: android.graphics.Canvas) {
                val x = width / 2f; val y = height / 2f
                p.color = color; p.strokeWidth = dpf(4)
                c.drawLine(x, if (i == 0) y else 0f, x, if (i == n - 1) y else height.toFloat(), p)
                p.color = 0xFFFFFFFF.toInt(); c.drawCircle(x, y, dpf(if (focus) 5.5f else 4f), p)
                p.color = color; c.drawCircle(x, y, dpf(if (focus) 3.2f else 2f), p)
            }
        }
        r.addView(track, lpL(dp(22), dp(26)))
        r.addView(text(name, 13f, if (focus) C.HIGHLIGHT else C.TEXT, bold = focus, lines = 1).apply { setPadding(dp(8), 0, 0, 0) }, lpL(0, WRAP, 1f))
        if (time.isNotEmpty()) r.addView(text(time, 12f, C.DIM).apply { typeface = Typeface.MONOSPACE })
        return r
    }

}
