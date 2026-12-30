package app.plain.maps

import android.view.Gravity
import android.view.View
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import app.plain.lang.PlainLang
import app.plain.lang.tr
import app.plain.maps.Journeys.Journey
import app.plain.maps.Journeys.Leg
import app.plain.maps.Journeys.Way
import app.plain.maps.MainActivity.Pt
import app.plain.maps.MainActivity.Screen
import app.plain.ui.Sheet
import java.util.Calendar

/** The journey pages: where from and to and when, the ways found on one time axis, and one of them step by step with its forks. The desktop app's are in journeypanel.py. */
class JourneyPages(private val a: MainActivity) {
    /** The two ends, kept while the app runs. */
    var from: Pt? = null
    var to: Pt? = null
    /** 1 = the next map tap sets the start, 2 = the destination. */
    var picking = 0
    /** The lines of a saved journey: that one is listed first. */
    var prefer: String? = null

    /** A search and what it found. */
    class Asked(val net: Journeys.Net, val r: Journeys.Answer, val from: Pt, val to: Pt, val day: Int, val day0: Long, val sec: Int, val mode: Int, val modes: Int, val margin: Int, val rides: Int) {
        val shapes: MutableMap<Leg, List<DoubleArray>> = java.util.Collections.synchronizedMap(java.util.IdentityHashMap())
        fun now() = ((System.currentTimeMillis() - day0) / 1000).toInt()
    }

    fun reset() { from = null; to = null; picking = 0; prefer = null }

    // ------------------------------------------------------------ options
    private val prefs get() = a.getSharedPreferences("app", android.content.Context.MODE_PRIVATE)
    private val kinds = listOf("bus" to setOf(Mode.BUS, Journeys.METROBUS), "rail" to setOf(Mode.METRO, Mode.TRAM, Mode.CABLE, Mode.TRAIN), "ferry" to setOf(Mode.FERRY), "dolmus" to setOf(Mode.DOLMUS))
    private fun kindName(k: String) = when (k) { "bus" -> tr("Bus and metrobüs", "Otobüs ve metrobüs"); "rail" -> tr("Metro, tram and train", "Metro, tramvay ve tren"); "ferry" -> tr("Ferry", "Vapur"); else -> tr("Dolmuş and minibus", "Dolmuş ve minibüs") }
    fun rides(k: String) = prefs.getBoolean("route_$k", true)
    fun allow(k: String, on: Boolean) = prefs.edit().putBoolean("route_$k", on).apply()

    private fun options() {
        val sh = Sheet(a, C.ACCENT).header(tr("Journey options", "Yolculuk seçenekleri")).section(tr("Ride with", "Nelere binilsin"))
        for ((k, _) in kinds) sh.toggle(null, kindName(k), rides(k)) { allow(k, it); again() }
        sh.section(tr("Time to spare at a change", "Aktarmada pay"))
        val m = prefs.getInt("route_margin", 60)
        for ((s, t) in listOf(0 to tr("None: tight changes too", "Yok: sıkışık aktarmalar da olsun"), 60 to tr("1 minute", "1 dakika"), 180 to tr("3 minutes: careful", "3 dakika: ihtiyatlı"))) sh.choice(t, m == s) { prefs.edit().putInt("route_margin", s).apply(); again() }
        sh.section(tr("Changes at most", "En çok aktarma"))
        val r = prefs.getInt("route_rides", 4)
        for (n in 1..4) sh.choice(if (n == 1) tr("None: direct only", "Yok: yalnız aktarmasız") else "${n - 1}", r == n) { prefs.edit().putInt("route_rides", n).apply(); again() }
        sh.show()
    }

    private fun again() { if (a.top() is Screen.Route) a.render() }

    // ------------------------------------------------------------ when
    /** 0 = now, 1 = leave at [whenAt], 2 = arrive by [whenAt]. */
    private var whenMode = 0
    private var whenAt: Calendar = Calendar.getInstance()

    private fun midnight(c: Calendar) = (c.clone() as Calendar).apply { set(Calendar.HOUR_OF_DAY, 0); set(Calendar.MINUTE, 0); set(Calendar.SECOND, 0); set(Calendar.MILLISECOND, 0) }.timeInMillis

    private fun dayName(c: Calendar): String {
        val d = Math.floorDiv(midnight(c) - midnight(Calendar.getInstance()) + 12 * 3600_000L, 86_400_000L).toInt()
        return when (d) { 0 -> tr("Today", "Bugün"); 1 -> tr("Tomorrow", "Yarın"); -1 -> tr("Yesterday", "Dün"); else -> java.text.SimpleDateFormat("EEE d MMM", PlainLang.locale).format(c.time) }
    }

    private fun at(mode: Int, c: Calendar) { whenMode = mode; whenAt = c; prefer = null; if (a.top() is Screen.Route) a.render() else a.show(Screen.Route) }

    private fun whenBar(): View {
        val v = ArrayList<View>()
        fun time() = android.app.TimePickerDialog(a, { _, h, m -> whenAt.set(Calendar.HOUR_OF_DAY, h); whenAt.set(Calendar.MINUTE, m); a.render() }, whenAt.get(Calendar.HOUR_OF_DAY), whenAt.get(Calendar.MINUTE), true).show()
        listOf(tr("Now", "Şimdi"), tr("Leave at", "Kalkış saati"), tr("Arrive by", "Varış saati")).forEachIndexed { i, l ->
            val on = whenMode == i
            v += a.chip(l, if (on) C.ACCENT else C.CARD, if (on) C.ACCENT else C.TEXT) {
                if (whenMode == 0 && i > 0) whenAt = Calendar.getInstance().apply { add(Calendar.MINUTE, if (i == 2) 60 else 0) }
                whenMode = i
                a.render()
                if (i > 0 && !on) time()
            }
        }
        if (whenMode > 0) {
            v += a.chip(dayName(whenAt) + " ▾") { android.app.DatePickerDialog(a, { _, y, m, d -> whenAt.set(y, m, d); a.render() }, whenAt.get(Calendar.YEAR), whenAt.get(Calendar.MONTH), whenAt.get(Calendar.DAY_OF_MONTH)).show() }
            v += a.chip(String.format(java.util.Locale.US, "%02d:%02d ▾", whenAt.get(Calendar.HOUR_OF_DAY), whenAt.get(Calendar.MINUTE))) { time() }
        }
        return strip(v, 6)
    }

    private fun shift(min: Int) = at(if (whenMode == 0) 1 else whenMode, (if (whenMode == 0) Calendar.getInstance() else whenAt.clone() as Calendar).apply { add(Calendar.MINUTE, min) })

    // ------------------------------------------------------------ words
    private fun span(sec: Int): String { val m = maxOf(1, (sec + 30) / 60); return if (m < 60) tr("$m min", "$m dk") else tr("${m / 60} h ${m % 60} min", "${m / 60} sa ${m % 60} dk") }
    private fun about(l: Leg, t: Int) = (if (l.about) "~" else "") + Times.clock(t)
    private fun atDay(t: Int) = Times.clock(t) + if (t >= 86_400) tr(" the next day", " (ertesi gün)") else if (t < 0) tr(" the day before", " (önceki gün)") else ""
    private fun head(j: Journey): String { val e = if (j.sure) "" else "~"; return "$e${Times.clock(j.leave)} → $e${atDay(j.arrive)}" }
    private fun changes(j: Journey) = (j.legs.size - 1).let { if (it == 0) tr("Direct", "Aktarmasız") else tr("$it change${if (it > 1) "s" else ""}", "$it aktarma") }
    private fun onFoot(s: Int) = tr("${span(s)} on foot", "${span(s)} yürüme")
    private fun later(s: Int): String { val m = Math.round(s / 60f); return if (m == 0) tr("no later", "aynı saatte") else if (m > 0) tr("${span(s)} later", "${span(s)} geç") else tr("${span(-s)} sooner", "${span(-s)} erken") }

    private val vague = setOf("Yol üstü", "Minibüs Durağı")
    private val names = java.util.concurrent.ConcurrentHashMap<Pair<Journeys.Net, Int>, String>()
    /** A stop's name; for a dolmuş stop without one, what it is near to. */
    private fun name(n: Journeys.Net, s: Int): String {
        if (n.name[s] !in vague) return n.name[s]
        return names.getOrPut(n to s) { a.store.stopsNear(n.lat[s], n.lon[s], 400.0, 12).firstOrNull { it.first.name !in vague }?.first?.name?.let { tr("near $it", "$it yakını") } ?: n.name[s] }
    }

    /** What missing a ride costs, when that is much. */
    private fun dontMiss(j: Journey, l: Leg): String {
        val t = about(l, l.dep)
        if (l.missed.isEmpty()) return tr("${l.p.title} at $t is the last one", "$t ${l.p.title} son sefer")
        val c = span(l.missed[0].arrive - j.arrive)
        return tr("Don't miss ${l.p.title} at $t: the next way is there $c later", "$t ${l.p.title} kaçmasın: sonraki yol $c geç varır")
    }

    /** How sure the changes are, and what happens otherwise. */
    private fun trust(q: Asked, j: Journey): View {
        val over = q.mode == 2 && j.arrive <= q.sec && j.late > q.sec
        var t = when (j.risk) { 0 -> tr("Safe changes", "Rahat aktarma"); 1 -> tr("Safe changes, but don't miss the last one", "Aktarmalar rahat, ama sonuncuyu kaçırmayın"); 2 -> tr("Changes are a bit tight", "Aktarmalar biraz sıkışık"); else -> tr("A change is likely missed", "Aktarma kaçabilir") }
        if (j.late > j.arrive + 60) t += tr("; if one fails: ${atDay(j.late)}", "; kaçarsa varış ${atDay(j.late)}") + if (over) tr(", too late", ", geç kalırsınız") else ""
        return marked(t, when (j.risk) { 0 -> if (over) AMBER else GREEN; 3 -> C.RED; else -> AMBER })
    }

    // ------------------------------------------------------------ parts
    private fun lp(top: Int = 0) = lpL(MATCH, WRAP).apply { topMargin = a.dp(top) }
    private fun column() = LinearLayout(a).apply { orientation = LinearLayout.VERTICAL }
    private fun line() = LinearLayout(a).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
    private fun dot(color: Int) = View(a).apply { background = android.graphics.drawable.GradientDrawable().apply { shape = android.graphics.drawable.GradientDrawable.OVAL; setColor(color) } }
    private fun strip(v: List<View>, gap: Int) = HorizontalScrollView(a).apply {
        isHorizontalScrollBarEnabled = false
        addView(line().apply { setPadding(0, a.dp(3), 0, a.dp(3)); for (x in v) addView(x, lpL(WRAP, WRAP).apply { rightMargin = a.dp(gap) }) })
    }

    private fun marked(t: String, color: Int) = line().apply {
        addView(dot(color), lpL(a.dp(8), a.dp(8)).apply { rightMargin = a.dp(7) })
        addView(a.text(t, 13f, C.DIM), lpL(0, WRAP, 1f))
    }

    /** A colour for every ride: the line's own on rails and water, one of a few for buses. */
    private fun colors(j: Journey) = IntArray(j.legs.size) { i -> val p = j.legs[i].p; if (p.mode == Mode.BUS || p.mode == Mode.DOLMUS) LEGS[i % LEGS.size] else readable(p.color) }

    private fun small(ref: String, color: Int) = a.badge(ref, color).apply { minWidth = a.dp(32); textSize = 12.5f; setPadding(a.dp(6), a.dp(2), a.dp(6), a.dp(2)) }

    private fun lines(j: Journey, first: Int? = null, also: Boolean = true): View {
        val c = colors(j); val v = ArrayList<View>()
        j.legs.forEachIndexed { i, l ->
            if (i > 0) v += a.text("›", 15f, C.DIM)
            v += small(l.p.title, if (i == 0 && first != null) first else c[i])
            if (also && l.also.isNotEmpty()) v += a.text("/ " + l.also.take(3).joinToString(" / ") { it.p.title } + if (l.also.size > 3) " +${l.also.size - 3}" else "", 12.5f, C.DIM)
        }
        return strip(v, 5)
    }

    // ------------------------------------------------------------ first page: from, to, when
    private fun end(label: String, which: Int): View {
        val p = if (which == 1) from else to; val on = picking == which
        fun set(x: Pt) { if (which == 1) from = x else to = x; picking = 0; prefer = null; a.render() }
        val r = line().apply { setPadding(a.dp(6), a.dp(4), 0, a.dp(4)) }
        r.addView(dot(if (which == 1) GREEN else C.RED), lpL(a.dp(12), a.dp(12)).apply { rightMargin = a.dp(10) })
        r.addView(column().apply {
            addView(a.text(label, 12f, C.DIM))
            addView(a.text(if (on) tr("Tap the map…", "Haritaya dokunun…") else p?.name ?: tr("Not set", "Seçilmedi"), 15f, if (on) C.ACCENT else C.TEXT, lines = 1))
        }, lpL(0, WRAP, 1f))
        fun add(v: View) = r.addView(v, lpL(WRAP, WRAP).apply { leftMargin = a.dp(6) })
        add(a.button(tr("Map", "Harita"), if (on) C.ACCENT else C.CARD, if (on) C.ACCENT else C.TEXT) { picking = if (on) 0 else which; a.render() })
        if (a.map.hasMe()) add(a.button(tr("Me", "Ben")) { set(Pt(a.map.meLat(), a.map.meLon(), tr("My location", "Konumum"))) })
        // home, work and the other saved places of this city
        val card = a.map.cards[a.map.active]; val own = Places.get(a).all.filter { card.holds(it.x, it.y) }
        if (own.isNotEmpty()) add(a.button("★", C.CARD, 0xFFFFC107.toInt()) {
            val sh = Sheet(a, C.ACCENT).header(label, tr("From my places", "Yerlerimden"))
            for (o in own) sh.item(null, o.glyph + "  " + o.name, sub = o.note.lines().first().ifBlank { null }) { set(Pt(o.lat, o.lon, o.name)) }
            sh.show()
        })
        return r
    }

    fun route(t: Int) {
        a.header(tr("Route", "Rota"), tr("By public transport, by the clock", "Toplu taşımayla, saatine göre"))
        a.map.circle = null; a.map.lines = emptyList(); a.map.dots = ends()
        val f = from; val g = to
        val v = arrayListOf(end(tr("From", "Nereden"), 1), end(tr("To", "Nereye"), 2), whenBar(), strip(listOf(
            a.button(tr("⇅ Swap", "⇅ Değiştir")) { val x = from; from = to; to = x; prefer = null; a.render() },
            a.button(tr("Options ▾", "Seçenekler ▾")) { options() }, a.button(tr("My routes ▾", "Rotalarım ▾")) { mine() }), 8))
        if (picking != 0) v += a.note(tr("Tap the map to set the ${if (picking == 1) "start" else "destination"}. Pan and zoom first if you like.",
            "${if (picking == 1) "Başlangıcı" else "Varış noktasını"} seçmek için haritaya dokunun. İsterseniz önce kaydırıp yakınlaştırın."))
        if (f == null || g == null) {
            if (picking == 0) v += a.note(tr("Set both ends: pick them on the map, use your last location, or use “Route from/to here” on a stop or place.",
                "İki ucu da seçin: haritadan seçin, son konumunuzu kullanın ya da bir durak veya yerde “Buradan/Buraya rota” düğmesine dokunun."))
            a.load(t, { a.store.network() }) {} // ready by the time both ends are set
            return a.body(*v.toTypedArray())
        }
        val apart = Geo.dist(f.lat, f.lon, g.lat, g.lon)
        if (apart < 250) {
            prefer = null
            return a.body(*v.toTypedArray(), a.note(tr("Start and destination are only ${Fmt.dist(apart)} apart: no line needed.", "Başlangıç ile varış arası yalnızca ${Fmt.dist(apart)}: hat gerekmez.")))
        }
        val finding = a.note(tr("Finding routes…", "Rotalar aranıyor…"))
        a.body(*v.toTypedArray(), finding)
        val wanted = prefer; prefer = null
        val c = if (whenMode == 0) Calendar.getInstance() else whenAt.clone() as Calendar
        val day0 = midnight(c); val sec = ((c.timeInMillis - day0) / 1000).toInt().let { if (whenMode == 0) it else it / 60 * 60 }
        val day = (c.get(Calendar.DAY_OF_WEEK) + 5) % 7; val mode = whenMode
        val modes = kinds.filter { rides(it.first) }.flatMap { it.second }.fold(0) { m, k -> m or (1 shl k) }
        val margin = prefs.getInt("route_margin", 60); val rides = prefs.getInt("route_rides", 4)
        class Found(val q: Asked?)
        a.load(t, {
            val net = a.store.network()
            val r = net?.let { Journeys.plan(it, f.lat, f.lon, g.lat, g.lon, sec, day, mode == 2, modes, margin, rides) }
            Found(if (net == null || r == null || r.journeys.isEmpty()) null else Asked(net, r, f, g, day, day0, sec, mode, modes, margin, rides).also { q -> q.r.journeys.forEach { ready(q, it) } })
        }) { x ->
            a.sheetBody.removeView(finding)
            val q = x.q
            if (q == null) a.sheetBody.addView(a.note(tr("Nothing goes between these places with what is allowed.", "İzin verilenlerle bu iki yer arasında sefer yok.")))
            else ways(q, wanted)
        }
    }

    /** What a page of [j] needs from the database: how its rides are drawn, and the names of its stops. */
    private fun ready(q: Asked, j: Journey) {
        for (l in j.legs) {
            q.shapes.getOrPut(l) { a.store.shape(q.net, l.p, l.i, l.j) }
            for (k in l.i..l.j) name(q.net, l.p.stops[k])
            for (w in l.missed + l.early) name(q.net, w.legs[0].board)
        }
    }

    private fun ways(q: Asked, wanted: String?) {
        fun add(v: View, top: Int = 0) = a.sheetBody.addView(v, lp(top))
        if (q.mode > 0 && q.day0 + 1000L * (if (q.mode == 1) q.sec else q.r.journeys.maxOf { it.leave }) < System.currentTimeMillis() - 120_000)
            add(a.note(if (q.mode == 1) tr("This time is in the past.", "Bu saat geçmişte kaldı.") else tr("It is too late to be there by then.", "O saatte orada olmak için geç kalındı."), AMBER))
        var js = q.r.journeys
        if (wanted != null) {
            val m = js.firstOrNull { it.matches(wanted) }
            if (m != null) { if ("saved" !in m.tags) m.tags.add(0, "saved"); js = listOf(m) + (js - m) }
            else wanted.replace(">", " › ").let { add(a.note(tr("The saved lines ($it) are not a good way at this time. These are.", "Kayıtlı hatlar ($it) bu saatte iyi bir yol değil. İyi olanlar bunlar."), AMBER)) }
        }
        val (fa, fb) = q.r.far
        if (fa > 0 || fb > 0) add(a.note(listOfNotNull(if (fa > 0) tr("the start", "başlangıç") else null, if (fb > 0) tr("the end", "varış") else null).joinToString(tr(" and ", " ve ")).let {
            tr("No line stops near $it; the rest is on foot.", "Yakınında durak yok: $it; kalanı yürüyerek.") }))
        val lo = js.minOf { it.leave }; val far = js.maxOf { it.arrive }; val hi = maxOf(far, minOf(js.maxOf { it.late }, far + (far - lo) / 3))
        if (q.mode != 2 && lo > q.sec + 5400) add(a.note(tr("Nothing gets there sooner by leaving earlier: the first way leaves at ${Times.clock(lo)}.", "Daha erken çıkmak daha erken varmayı sağlamıyor: ilk yol ${Times.clock(lo)} çıkışlı."), AMBER))
        add(line().apply {
            addView(a.chip(tr("‹ Earlier", "‹ Önce")) { shift(-20) }); addView(View(a), lpL(0, 1, 1f)); addView(a.chip(tr("Later ›", "Sonra ›")) { shift(20) })
        }, 4)
        add(AxisView(a, lo, hi).apply { setPadding(0, 0, 0, 0) }, 4)
        js.forEachIndexed { i, j -> add(card(q, j, lo, hi, i == 0), if (i == 0) 2 else 6) }
        q.r.last?.let { l -> if (l >= q.sec - 60) add(marked(tr("Last way tonight: leave by ${Times.clock(l)}", "Bu gece son yol: en geç ${Times.clock(l)} çıkış"), if (l - q.sec < 7200) AMBER else GREEN).apply {
            setPadding(a.dp(8), a.dp(10), a.dp(8), a.dp(8)); background = ripple(null)
            setOnClickListener { at(1, Calendar.getInstance().apply { timeInMillis = q.day0 + (l - 1200) * 1000L }) }
        }, 4) }
        if (js.any { !it.sure }) add(a.note(tr("“~”: only how often the line goes is published, or it is an estimate.", "“~”: hattın yalnızca kaç dakikada bir geçtiği yayımlanıyor ya da saat tahmindir.")))
        draw(q, js[0], light = true)
        fit(listOf(q.from, q.to))
    }

    private fun card(q: Asked, j: Journey, lo: Int, hi: Int, first: Boolean): View {
        val v = column().apply { setPadding(a.dp(4), a.dp(8), a.dp(4), a.dp(8)); background = ripple(a.outline(a.dpf(10), if (first) C.ACCENT else C.OUTLINE)); setOnClickListener { a.show(Screen.Legs(q, j)) } }
        fun add(x: View, top: Int = 0) = v.addView(x, lp(top).apply { leftMargin = a.dp(6); rightMargin = a.dp(6) })
        add(line().apply { addView(a.text(head(j), 17f, bold = true), lpL(0, WRAP, 1f)); addView(a.text(span(j.arrive - j.leave), 14f)) })
        v.addView(StripView(a, j, colors(j), lo, hi, if (q.mode == 0) q.now() else null), lp(4))
        add(lines(j), 1)
        val sub = listOf(changes(j), onFoot(j.walk)).joinToString(" · ")
        if (q.mode == 0 && j.legs[0].dep - q.now() < 3600) add(LiveText(a) { it.text = ((j.leave - q.now()) / 60).let { m -> if (m <= 0) tr("leave now", "hemen çıkın") else tr("leave in $m min", "$m dk sonra çıkın") } + " · " + sub }.apply { textSize = 13f; setTextColor(C.DIM) })
        else add(a.text(sub, 13f, C.DIM))
        if (j.legs.size > 1) add(trust(q, j), 3)
        j.legs.firstOrNull { it.last }?.let { add(a.text(dontMiss(j, it), 13f, AMBER), 3) }
        if (j.tags.isNotEmpty()) add(a.text(j.tags.joinToString(" · ") { if (it == "saved") tr("Saved", "Kayıtlı") else Journeys.tagName(it) }, 13f, C.ACCENT, bold = true), 3)
        return v
    }

    // ------------------------------------------------------------ on the map
    private fun ends(): List<MapView.Dot> = listOfNotNull(
        from?.let { MapView.Dot(Geo.mx(it.lon), Geo.my(it.lat), GREEN, 5f, 0xFF000000.toInt()) }, to?.let { MapView.Dot(Geo.mx(it.lon), Geo.my(it.lat), C.RED, 5f, 0xFF000000.toInt()) })

    private fun draw(q: Asked, j: Journey, light: Boolean = false, fork: Way? = null) {
        val n = q.net; val c = colors(j); val out = ArrayList<MapView.Line>()
        if (fork != null) colors(fork.j).let { k -> fork.legs.forEachIndexed { i, l -> q.shapes[l]?.let { out.add(MapView.Line(it, k[i], 4f, dashed = true)) } } }
        j.legs.forEachIndexed { i, l -> q.shapes[l]?.let { out.add(MapView.Line(it, c[i], if (light) 3f else 4.5f)) } }
        val at = arrayListOf(q.from.lat to q.from.lon)
        for (l in j.legs) { at += n.lat[l.board] to n.lon[l.board]; at += n.lat[l.alight] to n.lon[l.alight] }
        at += q.to.lat to q.to.lon
        for (i in at.indices step 2) { val (la, lo) = at[i]; val (lb, lp) = at[i + 1]; if (Geo.dist(la, lo, lb, lp) > 40) out.add(MapView.Line(listOf(doubleArrayOf(Geo.mx(lo), Geo.my(la), Geo.mx(lp), Geo.my(lb))), C.DIM, 3f, casing = false, dashed = true)) }
        a.map.lines = out
        a.map.dots = (if (light) emptyList() else j.legs.flatMapIndexed { i, l -> listOf(l.board, l.alight).map { MapView.Dot(Geo.mx(n.lon[it]), Geo.my(n.lat[it]), 0xFFFFFFFF.toInt(), 3.5f, c[i], name(n, it)) } }) + ends()
    }

    private fun fit(ps: List<Pt>) = a.fitBox(ps.minOf { Geo.mx(it.lon) }, ps.minOf { Geo.my(it.lat) }, ps.maxOf { Geo.mx(it.lon) }, ps.maxOf { Geo.my(it.lat) })

    // ------------------------------------------------------------ one journey, step by step
    fun legs(s: Screen.Legs) {
        val q = s.q; val j = s.j; val c = colors(j)
        a.header(head(j), "${q.from.name} → ${q.to.name}")
        a.map.circle = null
        val v = ArrayList<View>()
        v += StripView(a, j, c, j.leave, maxOf(j.arrive, minOf(j.late, j.arrive + (j.arrive - j.leave) / 2))).apply { layoutParams = lp(2) }
        v += a.text("${span(j.arrive - j.leave)} · ${changes(j)} · ${onFoot(j.walk)}", 13f, C.DIM).apply { setPadding(a.dp(6), a.dp(3), a.dp(6), a.dp(2)) }
        if (j.legs.size > 1) v += trust(q, j).apply { setPadding(a.dp(6), 0, a.dp(6), 0) }
        v += LiveText(a) { it.text = say(q, j); it.visibility = if (it.text.isEmpty()) View.INVISIBLE else View.VISIBLE }.apply { textSize = 15f; setTextColor(C.ACCENT); setTypeface(typeface, android.graphics.Typeface.BOLD); setPadding(a.dp(6), a.dp(6), a.dp(6), a.dp(2)) }
        v += step(q, Times.clock(j.leave), tr("Leave (${onFoot(j.legs[0].walk)})", "Çıkın (${onFoot(j.legs[0].walk)})"), GREEN, j.leave)
        j.legs.forEachIndexed { n, l ->
            if (n > 0) change(q, j, n)?.let { v += it }
            v += ride(q, j, n, l, c[n])
        }
        v += step(q, about(j.legs.last(), j.arrive), tr("There (${onFoot(j.end)})", "Varış (${onFoot(j.end)})"), C.RED, j.arrive)
        if (j.guessed) j.legs.filter { it.kind == Journeys.GUESS }.map { it.p.title }.distinct().joinToString(" · ").let { v += a.note(tr("No times are published for $it: usual hours and gaps for its kind are assumed.", "$it için yayımlanmış saat yok: türünün olağan saatleri ve sıklığı varsayıldı.")) }
        v += a.note(tr("How late vehicles usually are is assumed, not measured. Walking times are from straight lines.", "Araçların olağan gecikmesi ölçüm değil varsayımdır. Yürüme süreleri kuş uçuşu mesafeden hesaplanır."))
        v += strip(listOf(a.button(tr("★ Save to My routes", "★ Rotalarıma kaydet"), C.ACCENT, C.ACCENT) { save(q, j) }, a.button(tr("Share", "Paylaş")) { share(q, j) }), 8)
        a.body(*v.toTypedArray())
        draw(q, j)
        fit(listOf(q.from, q.to) + j.legs.flatMap { listOf(it.board, it.alight) }.map { Pt(q.net.lat[it], q.net.lon[it], "") })
    }

    /** What to do now, while the journey goes on; empty long before and after it. */
    private fun say(q: Asked, j: Journey): String {
        val now = q.now()
        fun m(t: Int) = maxOf(0, (t - now + 30) / 60)
        if (now < j.leave - 5400 || now > j.arrive + 600) return if (q.mode == 0) "" else (if (q.mode == 2) tr("To be there by ", "En geç varış: ") else tr("Leaving from ", "En erken çıkış: ")) + dayName(Calendar.getInstance().apply { timeInMillis = q.day0 + 43_200_000L }) + " " + Times.clock(q.sec)
        if (now < j.leave) return tr("Leave in ${m(j.leave)} min", "${m(j.leave)} dk sonra çıkın")
        for (l in j.legs) {
            if (now < l.dep) return tr("${l.p.title} leaves ${name(q.net, l.board)} in ${m(l.dep)} min", "${l.p.title} ${m(l.dep)} dk sonra kalkıyor: ${name(q.net, l.board)}")
            if (now < l.arr) return tr("Get off at ${name(q.net, l.alight)} in ${m(l.arr)} min", "${m(l.arr)} dk sonra inin: ${name(q.net, l.alight)}")
        }
        return tr("There in ${m(j.arrive)} min", "${m(j.arrive)} dk sonra varış")
    }

    /** A point of the way: its time, a mark and what to do. Dimmed once it is over. */
    private fun step(q: Asked, clock: String, t: String, color: Int, at: Int, onClick: (() -> Unit)? = null): View = line().apply {
        setPadding(a.dp(4), a.dp(5), a.dp(4), a.dp(5))
        addView(LiveText(a) { alpha = if (q.now() > at + 60) .45f else 1f }.apply { text = clock; textSize = 14.5f; setTextColor(C.TEXT); gravity = Gravity.END; setTypeface(typeface, android.graphics.Typeface.BOLD) }, lpL(a.dp(56), WRAP))
        addView(dot(color), lpL(a.dp(10), a.dp(10)).apply { leftMargin = a.dp(9); rightMargin = a.dp(9) })
        addView(a.text(t, 14f), lpL(0, WRAP, 1f))
        if (onClick != null) { background = ripple(null); setOnClickListener { onClick() } }
    }

    private fun change(q: Asked, j: Journey, n: Int): View? {
        val l = j.legs[n]; val spare = l.spare / 60
        val t = (if (l.walk > 60) tr("${onFoot(l.walk)} to ${name(q.net, l.board)}", "${onFoot(l.walk)}: ${name(q.net, l.board)}") else tr("Change here", "Burada aktarma")) + " · " +
            if (l.about) tr("comes about every ${l.every / 60} min", "yaklaşık ${l.every / 60} dk'da bir") else tr("$spare min to spare", "$spare dk pay")
        val color = if (l.sure >= 85 || l.missed.isNotEmpty() && l.missed[0].arrive <= j.arrive + 600) GREEN else if (l.sure >= 60) AMBER else C.RED
        return marked(t, color).apply { setPadding(a.dp(70), a.dp(7), a.dp(6), a.dp(5)) }
    }

    /** A line of text that opens and closes what is under it. */
    private fun fold(into: LinearLayout, title: String, open: Boolean, fill: (LinearLayout) -> Unit) {
        val inner = column().apply { visibility = View.GONE }
        val t = a.text("", 13f, C.DIM).apply { setPadding(a.dp(6), a.dp(7), a.dp(6), a.dp(7)); background = ripple(null) }
        fun set(on: Boolean) { if (on && inner.childCount == 0) fill(inner); inner.visibility = if (on) View.VISIBLE else View.GONE; t.text = (if (on) "▾ " else "▸ ") + title }
        t.setOnClickListener { set(inner.visibility != View.VISIBLE) }
        set(open)
        into.addView(t, lp()); into.addView(inner, lp())
    }

    private fun ride(q: Asked, j: Journey, n: Int, l: Leg, color: Int): View {
        val net = q.net
        val v = column().apply { setPadding(a.dp(4), a.dp(7), a.dp(4), a.dp(5)); background = a.outline(a.dpf(10), C.OUTLINE); layoutParams = lp(4) }
        v.addView(line().apply {
            setPadding(a.dp(6), a.dp(2), a.dp(6), a.dp(2)); background = ripple(null)
            addView(a.badge(l.p.title, color), lpL(WRAP, WRAP).apply { rightMargin = a.dp(9) })
            addView(a.text("→ " + name(net, l.p.stops.last()), 14f, lines = 2), lpL(0, WRAP, 1f))
            // the line on the map, its stops and times
            if (l.p.variant != 0) { addView(Icon(a, Icon.FORWARD).apply { this.color = C.DIM }, lpL(a.dp(24), a.dp(24))); setOnClickListener { a.show(Screen.LineS(l.p.variant, net.of[l.board])) } }
        })
        fun stop(s: Int): (() -> Unit)? = net.of[s].let { id -> if (id == 0) null else ({ a.show(Screen.StopS(id)) }) }
        v.addView(step(q, about(l, l.dep), name(net, l.board), color, l.dep, stop(l.board)))
        val calls = l.calls()
        val count = tr("${calls.size - 1} stop${if (calls.size > 2) "s" else ""}, ${span(l.arr - l.dep)}", "${calls.size - 1} durak, ${span(l.arr - l.dep)}")
        if (calls.size > 2) fold(v, count, false) { b -> for ((s, t) in calls.subList(1, calls.size - 1)) b.addView(line().apply {
            setPadding(a.dp(4), a.dp(3), a.dp(4), a.dp(3))
            addView(a.text(about(l, t), 13f, C.DIM).apply { gravity = Gravity.END }, lpL(a.dp(56), WRAP)); addView(a.text(name(net, s), 13f, lines = 1).apply { setPadding(a.dp(28), 0, 0, 0) }, lpL(0, WRAP, 1f))
        }) }
        v.addView(step(q, about(l, l.arr), name(net, l.alight), color, l.arr, stop(l.alight)))
        if (l.also.isNotEmpty()) v.addView(strip(listOf<View>(a.text(tr("or, whichever comes first", "ya da hangisi önce gelirse"), 12.5f, C.DIM)) + l.also.take(12).map { x ->
            small(x.p.title, if (x.p.mode == Mode.BUS || x.p.mode == Mode.DOLMUS) color else readable(x.p.color)).apply { if (x.p.variant != 0) setOnClickListener { a.show(Screen.LineS(x.p.variant, net.of[x.p.stops[x.i]])) } }
        }, 6).apply { setPadding(a.dp(6), 0, 0, 0) })
        forks(v, q, j, n, l, color)
        return v
    }

    /** What to do when one is late for a ride, or early. */
    private fun forks(v: LinearLayout, q: Asked, j: Journey, n: Int, l: Leg, own: Int) {
        if (l.last) v.addView(a.text(dontMiss(j, l), 13f, AMBER).apply { setPadding(a.dp(6), a.dp(3), a.dp(6), a.dp(2)) })
        if (l.missed.isEmpty() && l.early.isEmpty()) return
        // one line, one colour, in the strip and in the rows
        val others = LEGS.filter { it != own }
        val buses = (l.missed + l.early + l.ways).filter { !it.same && it.legs[0].p.mode.let { m -> m == Mode.BUS || m == Mode.DOLMUS } }.map { it.legs[0].p.line }.distinct()
        fun color(w: Way) = if (w.same) own else buses.indexOf(w.legs[0].p.line).let { if (it < 0) readable(w.legs[0].p.color) else others[it % others.size] }
        val best = l.missed.firstOrNull()
        fold(v, tr("If you miss it", "Kaçırırsanız") + (best?.let { ": ${it.legs[0].p.title} ${about(it.legs[0], it.dep)}, ${later(it.arrive - j.arrive)}" } ?: tr(": nothing goes any more", ": başka sefer yok")), n > 0 && j.risk > 1) { b ->
            if (l.ways.size > 1) {
                b.addView(a.text(tr("When do you get to the stop? Drag the handle.", "Durağa kaçta varıyorsunuz? Tutamacı sürükleyin."), 12.5f, C.DIM).apply { setPadding(a.dp(6), a.dp(2), a.dp(6), a.dp(4)) })
                val say = a.text("", 14f).apply { setPadding(a.dp(6), a.dp(2), a.dp(6), a.dp(4)); minLines = 2 }
                fun at(t: Int) { val w = l.best(t); say.text = tr("There at ", "Durakta ") + Times.clock(t) + ": " + if (w == null) tr("nothing more in this hour", "bu saat içinde başka sefer yok") else "${w.legs[0].p.title} ${about(w.legs[0], w.dep)} → ${about(w.legs.last(), w.arrive)}, ${later(w.arrive - j.arrive)}" }
                b.addView(ForkView(a, l, ::color, ::at)); b.addView(say); at(l.at)
            }
            for ((t, ws) in listOf(tr("Missed it", "Kaçırdıysanız") to l.missed, tr("Earlier than planned", "Erken vardıysanız") to l.early)) if (ws.isNotEmpty()) {
                b.addView(a.text(t, 13f, C.DIM, bold = true).apply { setPadding(a.dp(6), a.dp(6), 0, 0) })
                for (w in ws) b.addView(way(q, j, n, w, color(w)))
            }
            b.addView(strip(listOf(a.chip(tr("I missed it: search from this stop", "Kaçırdım: bu duraktan ara")) { fromHere(q, l) }), 6).apply { setPadding(a.dp(6), a.dp(4), 0, a.dp(2)) })
        }
    }

    /** A fork: its rides, when it leaves and is there. A tap takes it, a long press shows it on the map. */
    private fun way(q: Asked, j: Journey, n: Int, w: Way, color: Int): View = column().apply {
        setPadding(a.dp(6), a.dp(4), a.dp(6), a.dp(5)); background = ripple(null)
        val l = w.legs[0]
        val take = View.OnClickListener { a.load(a.token, { Journeys.switch(q.net, j, n, w, q.to.lat, q.to.lon, q.day, q.modes, q.margin, q.rides).also { ready(q, it) } }) { a.show(Screen.Legs(q, it)) } }
        // the badges scroll sideways and would swallow the tap
        addView(line().apply {
            val c = colors(w.j)
            w.legs.forEachIndexed { i, x -> if (i > 0) addView(a.text(" › ", 15f, C.DIM)); addView(small(x.p.title, if (i == 0) color else c[i])) }
        })
        addView(a.text((if (!w.same) "" else if (w.dep > j.legs[n].dep) tr("The next one: ", "Bir sonraki: ") else tr("The one before: ", "Bir önceki: ")) + "${about(l, w.dep)} → ${about(w.legs.last(), w.arrive)} · " +
            (w.back?.let { tr("catches the same $it: nothing lost", "aynı $it seferine yetişir: kayıp yok") } ?: later(w.arrive - j.arrive)), 13f, C.DIM).apply { setPadding(0, a.dp(2), 0, 0) })
        if (l.walk > 120) addView(a.text(tr("from ${name(q.net, l.board)}, ${onFoot(l.walk)}", "${name(q.net, l.board)} durağından, ${onFoot(l.walk)}"), 13f, C.DIM))
        setOnClickListener(take)
        setOnLongClickListener { a.load(a.token, { ready(q, w.j); w }) { draw(q, j, fork = w) }; true }
    }

    /** The ride is gone and one stands at its stop: now, or when it is planned for. */
    private fun fromHere(q: Asked, l: Leg) {
        from = Pt(q.net.lat[l.board], q.net.lon[l.board], name(q.net, l.board)); to = q.to
        at(if (q.mode == 0) 0 else 1, Calendar.getInstance().apply { if (q.mode != 0) timeInMillis = q.day0 + (l.dep + 60) * 1000L })
    }

    private fun share(q: Asked, j: Journey) {
        val t = StringBuilder("${q.from.name} → ${q.to.name}, ${head(j)}")
        for (l in j.legs) t.append("\n${about(l, l.dep)} ${name(q.net, l.board)}: ${l.p.title} → ${name(q.net, l.p.stops.last())}" + (if (l.also.isEmpty()) "" else tr(" (or ", " (ya da ") + l.also.take(6).joinToString(", ") { it.p.title } + ")") + "\n${about(l, l.arr)} ${name(q.net, l.alight)}")
        a.startActivity(android.content.Intent.createChooser(android.content.Intent(android.content.Intent.ACTION_SEND).setType("text/plain").putExtra(android.content.Intent.EXTRA_TEXT, t.toString()), null))
    }

    // ------------------------------------------------------------ saved routes
    private class Fav(val name: String, val a: Pt, val b: Pt, val lines: String)

    private fun favs(): MutableList<Fav> {
        val out = ArrayList<Fav>()
        try {
            val arr = org.json.JSONArray(City.prefs(a).getString("routes", "[]"))
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                fun pt(k: String) = o.getJSONObject(k).let { Pt(it.getDouble("lat"), it.getDouble("lon"), it.optString("name")) }
                out.add(Fav(o.getString("name"), pt("a"), pt("b"), o.optString("lines")))
            }
        } catch (_: Exception) {
        }
        return out
    }

    private fun saveFavs(l: List<Fav>) {
        val arr = org.json.JSONArray()
        for (f in l) {
            fun pt(p: Pt) = org.json.JSONObject().put("lat", p.lat).put("lon", p.lon).put("name", p.name)
            arr.put(org.json.JSONObject().put("name", f.name).put("a", pt(f.a)).put("b", pt(f.b)).put("lines", f.lines))
        }
        City.prefs(a).edit().putString("routes", arr.toString()).apply()
    }

    private fun save(q: Asked, j: Journey) {
        val et = EditText(a).apply { setText("${q.from.name} → ${q.to.name}"); setSingleLine(); selectAll() }
        val box = FrameLayout(a).apply { setPadding(a.dp(20), a.dp(8), a.dp(20), 0); addView(et) }
        android.app.AlertDialog.Builder(a).setTitle(tr("Save route", "Rotayı kaydet") + " (${j.key.replace(">", " › ")})").setView(box)
            .setPositiveButton(tr("Save", "Kaydet")) { _, _ ->
                val name = et.text.toString().trim().ifEmpty { "${q.from.name} → ${q.to.name}" }
                saveFavs(listOf(Fav(name, q.from, q.to, j.key)) + favs().filter { it.name != name })
                a.toast(tr("Saved to My routes", "Rotalarıma kaydedildi"))
            }
            .setNegativeButton(tr("Cancel", "İptal"), null).show()
    }

    fun mine() {
        val l = favs()
        if (l.isEmpty()) return a.toast(tr("No saved routes yet. Open a route and tap “Save to My routes”.", "Henüz kayıtlı rota yok. Bir rotayı açıp “Rotalarıma kaydet” düğmesine dokunun."))
        val sheet = Sheet(a, C.ACCENT).header(tr("My routes", "Rotalarım"), tr("Hold a route to delete it", "Silmek için rotaya basılı tutun"))
        for (f in l) sheet.item(null, f.name, sub = f.lines.replace(">", " › "), onLong = {
            android.app.AlertDialog.Builder(a).setTitle(tr("Delete “${f.name}”?", "“${f.name}” silinsin mi?"))
                .setPositiveButton(tr("Delete", "Sil")) { _, _ -> saveFavs(favs().filterNot { it.name == f.name }) }
                .setNegativeButton(tr("Cancel", "İptal"), null).show()
        }) { from = f.a; to = f.b; prefer = f.lines; picking = 0; if (a.top() is Screen.Route) a.render() else a.show(Screen.Route) }
        sheet.show()
    }

    private companion object {
        const val GREEN = 0xFF66BB6A.toInt()
        val LEGS = intArrayOf(0xFFFFD740.toInt(), 0xFF40C4FF.toInt(), 0xFFFF80AB.toInt(), 0xFF69F0AE.toInt(), 0xFFB388FF.toInt())
    }
}
