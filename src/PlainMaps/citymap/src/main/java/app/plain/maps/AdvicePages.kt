package app.plain.maps

import android.view.Gravity
import android.view.View
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import app.plain.lang.tr
import app.plain.maps.MainActivity.Screen
import java.time.LocalDate
import java.time.LocalTime

/** What to try today and this week: the page for all waters, and the part of it on a water's own page. */
class AdvicePages(private val a: MainActivity) {
    private val hour get() = LocalTime.now(Weather.ZONE).hour
    private var busy = false
    private var failed: String? = null

    private fun title(s: String) = a.text(s, 14f, C.TEXT, bold = true).apply { setPadding(a.dp(6), a.dp(10), a.dp(6), a.dp(4)) }
    private fun percent(n: Int) = tr("$n%", "%$n")
    private fun h(x: Int) = String.format(java.util.Locale.US, "%02d:00", x % 24)
    private fun hours(d: Advice.Day) = "${h(d.from)}–${h(d.to)}"

    fun day(d: LocalDate): String {
        val n = java.time.temporal.ChronoUnit.DAYS.between(Weather.today(), d).toInt()
        return if (n == 0) tr("Today", "Bugün") else if (n == 1) tr("Tomorrow", "Yarın")
            else d.dayOfWeek.getDisplayName(java.time.format.TextStyle.FULL, app.plain.lang.PlainLang.locale).replaceFirstChar { it.titlecase(app.plain.lang.PlainLang.locale) }
    }

    /** The waters on the downloaded maps; without any, the nearest ones. */
    fun waters(g: Fishing): List<Fishing.Water> {
        val (la, lo) = a.here()
        return g.waters.filter { !it.sea && a.onMap(it.lat, it.lon) }.ifEmpty { g.near(la, lo).take(25) }
    }

    /** Fetches the weather; by itself ([asked] false) only once a day and without a word when it fails. */
    fun sync(asked: Boolean) {
        val g = Fishing.get(a) ?: return
        if (busy || !asked && (!Weather.auto(a) || Net.wifi(a) == null)) return
        busy = true; failed = null
        Weather.choose(a, waters(g))
        if (asked) refresh()
        val app = a.applicationContext
        kotlin.concurrent.thread(isDaemon = true, name = "weather") {
            val err = try { if (asked || Weather.data(app)?.day != Weather.today()) Weather.fetch(app); null } catch (e: Exception) { e.message ?: e.javaClass.simpleName }
            a.runOnUiThread { busy = false; if (asked) failed = err; if (!a.isDestroyed) refresh() }
        }
    }

    private fun refresh() { if (a.top().let { it is Screen.Advise || it is Screen.WaterS || it is Screen.Waters }) a.render() }

    /** When the weather is from, and the button to fetch it. */
    private fun bar(): View {
        val d = Weather.data(a)
        val s = failed ?: when {
            busy -> tr("Fetching the weather…", "Hava durumu çekiliyor…")
            d == null -> tr("No weather yet: the advice goes by the season only.", "Hava durumu henüz yok: öneriler yalnızca mevsime göre.")
            else -> tr("Weather of ", "Hava durumu: ") + Fmt.date(d.at) + (if (d.day != Weather.today()) tr(" (old)", " (eski)") else "")
        }
        return LinearLayout(a).apply {
            gravity = Gravity.CENTER_VERTICAL; setPadding(a.dp(6), a.dp(4), a.dp(6), a.dp(4))
            addView(a.text(s, 12.5f, if (failed != null) C.RED else C.DIM), lpL(0, WRAP, 1f))
            addView(a.button(tr("Get weather", "Havayı çek")) { sync(true) }.apply { isEnabled = !busy; alpha = if (busy) .4f else 1f }, lpL(WRAP, WRAP).apply { leftMargin = a.dp(8) })
        }
    }

    private fun sky(s: Advice.Sky?, short: Boolean = false) = if (s == null) "" else "${Weather.glyph(s.code)} ${s.temp}° ${Weather.word(s.code)} · " + tr("wind ", "rüzgâr ") + "${s.wind} km/h ${Weather.wind(s.dir).let { if (short) it.substringBefore(" (") else it }}" +
        (if (s.wave != null) tr(" · waves ", " · dalga ") + String.format(java.util.Locale.US, "%.1f m", s.wave) else "") + (if (s.rain >= .2) tr(" · rain ", " · yağış ") + String.format(java.util.Locale.US, "%.1f mm", s.rain) else "")

    private fun badge(d: Advice.Day): View {
        val c = if (d.danger != null) C.RED else Fishing.color(d.score)
        return LinearLayout(a).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; minimumWidth = a.dp(62)
            addView(a.text(if (d.danger != null) "⚠" else percent(d.score), 15f, c, bold = true).apply { gravity = Gravity.CENTER })
            addView(a.text(if (d.danger != null) tr("don't go", "gitmeyin") else Fishing.word(d.score), 11f, c).apply { gravity = Gravity.CENTER })
        }
    }

    private fun line(lead: View, name: String, d: Advice.Day, sub: String, go: () -> Unit): View {
        val r = a.row(lead, name, sub, leadSize = 0, subLines = 4) { go() } as LinearLayout
        r.addView(badge(d), lpL(WRAP, WRAP).apply { leftMargin = a.dp(6) })
        return r
    }

    private fun fish(d: Advice.Day, n: Int) = d.fish.filter { it.second >= maxOf(10, d.fish[0].second / 2) }.ifEmpty { d.fish.take(1) }.take(n).joinToString(", ") { it.first.name.substringBefore(" (") }

    /** The page for a day of the week. */
    fun page(s: Screen.Advise) {
        val g = Fishing.get(a) ?: return a.closeSheet()
        val (la, lo) = a.here()
        val data = Weather.data(a); val today = Weather.today()
        val date = today.plusDays(s.day.toLong())
        a.header(tr("What to try", "Öneriler"), tr("Where, when and for what, by the season and the weather", "Mevsime ve havaya göre nereye, kaçta, hangi balığa"))
        a.map.circle = null; a.map.lines = emptyList(); a.map.dots = emptyList()
        val v = ArrayList<View>()
        v.add(bar())
        v.add(HorizontalScrollView(a).apply {
            isHorizontalScrollBarEnabled = false
            addView(LinearLayout(a).apply {
                for (i in 0 until Weather.DAYS) addView(a.chip(day(today.plusDays(i.toLong())), if (i == s.day) C.ACCENT else C.CARD, if (i == s.day) C.ACCENT else C.TEXT) { s.day = i; a.render() }, lpL(WRAP, WRAP).apply { rightMargin = a.dp(6) })
            })
        })
        val waters = waters(g)
        val now = if (s.day == 0) hour + 1 else 0
        val l = Advice.places(g, waters, date, data, la, lo, now)
        if (l.isEmpty()) v.add(a.note(if (s.day == 0) tr("Nothing more for today. See tomorrow.", "Bugün için geç oldu. Yarına bakın.") else tr("Nothing can be caught here that day.", "O gün burada avlanabilecek balık yok.")))
        else {
            val top = l[0]
            if (top.danger != null) v.add(a.note(tr("Better stay at home: ${top.danger}.", "Bugün evde kalmak daha iyi: ${top.danger}."), C.RED))
            else if (top.score < 30) v.add(a.note(tr("A weak day everywhere; this is the best of it.", "Her yerde zayıf bir gün; en iyileri bunlar.")))
            else {
                val f = top.fish[0].first
                v.add(a.wikiPages.note(tr("Try ${top.water.name} between ${hours(top)}, for ${f.name}. ", "${top.water.name}, ${hours(top)} arası, ${f.name.substringBefore(" (")} denenir. ") + tr("Bait: ", "Yem: ") + f.bait + "." +
                    top.tips.joinToString("") { " $it" }))
            }
            fun rows(name: String, x: List<Advice.Day>) {
                if (x.isEmpty()) return
                v.add(title(name))
                for (d in x) v.add(line(FishArt.Plate(a, d.fish[0].first.id, true), d.water.name, d,
                    (if (d.danger != null) d.danger else "${hours(d)} · ${fish(d, 3)}") + "\n" + Fmt.dist(Geo.dist(la, lo, d.water.lat, d.water.lon)) + (if (d.sky != null && d.danger == null) " · " + sky(d.sky, true) else "")) { open(d.water) })
            }
            rows(tr("By the sea", "Denizde"), l.filter { it.water.spot }.take(5))
            rows(tr("Lakes and reservoirs", "Göl ve barajlarda"), l.filter { it.water.lake }.take(5))
        }
        v.add(title(tr("The best of each day this week", "Bu hafta gün gün en iyisi")))
        for (i in 0 until Weather.DAYS) {
            val d = today.plusDays(i.toLong())
            val b = Advice.places(g, waters, d, data, la, lo, if (i == 0) hour + 1 else 0).firstOrNull() ?: continue
            v.add(line(a.text(if (b.sky != null) Weather.glyph(b.sky.code) else "🎣", 17f).apply { minWidth = a.dp(30); gravity = Gravity.CENTER }, day(d), b, if (b.danger != null) b.danger else "${b.water.name} · ${hours(b)} · ${fish(b, 2)}") { s.day = i; a.render() })
        }
        v.add(auto())
        v.add(a.note(tr("An estimate from rules of thumb: season, feeding hours, wind, rain, pressure and waves. Check the rules of the place and the official storm warnings before you go. Weather: Open-Meteo.com (CC BY 4.0).",
            "Genel kurallardan çıkan bir tahmindir: mevsim, yemlenme saatleri, rüzgâr, yağış, basınç ve dalga. Gitmeden yerin kurallarına ve resmî fırtına uyarılarına bakın. Hava durumu: Open-Meteo.com (CC BY 4.0).")))
        a.body(*v.toTypedArray())
    }

    private fun auto() = LinearLayout(a).apply {
        gravity = Gravity.CENTER_VERTICAL; setPadding(a.dp(6), a.dp(8), a.dp(6), a.dp(2))
        addView(a.text(tr("Get the weather every day on Wi-Fi", "Wi-Fi varken havayı her gün kendisi çeksin"), 14f), lpL(0, WRAP, 1f))
        addView(android.widget.Switch(a).apply {
            isChecked = Weather.auto(a)
            setOnCheckedChangeListener { _, on -> Weather.setAuto(a, on); Weather.schedule(a, on); if (on) sync(false) }
        })
    }

    private fun open(w: Fishing.Water) { a.goTo(w.lat, w.lon, if (w.lake) 12.0 else 13.5); a.show(Screen.WaterS(w.id)) }

    /** The way to the page, on the list of all waters. */
    fun link(): View {
        val g = Fishing.get(a)!!; val (la, lo) = a.here()
        val b = Advice.places(g, waters(g), Weather.today(), Weather.data(a), la, lo, hour + 1).firstOrNull()
        val sub = if (b == null || b.danger != null) tr("Where to go today and this week", "Bugün ve bu hafta nereye gidilir") else tr("Today: ", "Bugün: ") + "${b.water.name} · ${hours(b)} · ${fish(b, 2)}"
        return a.row(a.text("⭐", 17f).apply { gravity = Gravity.CENTER; background = a.outlineOval(C.HIGHLIGHT) }, tr("What to try", "Öneriler"), sub, leadSize = a.dp(34)) { a.show(Screen.Advise()) }
    }

    /** A water's own part: today or the next day it is worth going, and the week. */
    fun of(w: Fishing.Water): List<View> {
        val g = Fishing.get(a) ?: return emptyList()
        if (!Advice.suits(w)) return emptyList()
        val data = Weather.data(a); val today = Weather.today()
        val week = (0 until Weather.DAYS).mapNotNull { Advice.day(g, w, today.plusDays(it.toLong()), data, if (it == 0) hour + 1 else 0) }
        val best = week.filter { it.danger == null }.maxByOrNull { it.score } ?: return emptyList()
        val v = ArrayList<View>()
        v.add(title(tr("What to try here", "Burası için öneri")))
        val f = best.fish[0].first
        v.add(a.wikiPages.note("${day(best.date)} ${hours(best)} · ${fish(best, 3)}" + (if (best.score < 30) tr(" (a weak week)", " (zayıf bir hafta)") else "") + (if (best.sky != null) "\n" + sky(best.sky) else "") +
            "\n" + tr("Bait: ", "Yem: ") + f.bait + "\n" + f.how + best.tips.joinToString("") { "\n$it" }))
        v.add(HorizontalScrollView(a).apply {
            isHorizontalScrollBarEnabled = false
            addView(LinearLayout(a).apply {
                for (d in week) addView(LinearLayout(a).apply {
                    orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; setPadding(a.dp(9), a.dp(6), a.dp(9), a.dp(6))
                    background = a.outline(a.dpf(8), if (d === best) Fishing.color(d.score) else C.LINE)
                    val c = if (d.danger != null) C.RED else Fishing.color(d.score)
                    addView(a.text(day(d.date), 12f, C.DIM).apply { gravity = Gravity.CENTER })
                    addView(a.text((if (d.sky != null) Weather.glyph(d.sky.code) + " " else "") + if (d.danger != null) "⚠" else percent(d.score), 14.5f, c, bold = true).apply { gravity = Gravity.CENTER })
                    addView(a.text(if (d.danger != null) tr("don't go", "gitmeyin") else hours(d), 11f, C.DIM).apply { gravity = Gravity.CENTER })
                }, lpL(WRAP, WRAP).apply { rightMargin = a.dp(6) })
            })
        })
        v.add(bar())
        return v
    }
}
