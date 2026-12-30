package app.plain.maps

import android.content.Intent
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import app.plain.lang.tr
import app.plain.maps.MainActivity.Pt
import app.plain.maps.MainActivity.Screen
import java.util.Calendar

/** The user's own places: saving, editing, the list and a place's page. */
class PlacePages(private val a: MainActivity) {
    val places get() = Places.get(a)

    private fun dot(p: Places.Place): View = a.text(p.glyph, 16f).apply {
        gravity = Gravity.CENTER
        background = a.outlineOval(p.color)
        minWidth = a.dp(34); minHeight = a.dp(34); includeFontPadding = false
    }

    /** The place's note, shown wherever the place is open. */
    fun noteCard(p: Places.Place): View {
        val r = LinearLayout(a).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL; setPadding(a.dp(8), a.dp(7), a.dp(8), a.dp(7))
            background = ripple(a.outline(a.dpf(10), p.color))
            layoutParams = lpL(MATCH, WRAP).apply { topMargin = a.dp(4); bottomMargin = a.dp(6) }
            setOnClickListener { edit(p, p.lat, p.lon, p.name, p.ref) }
        }
        r.addView(dot(p), lpL(a.dp(34), a.dp(34)).apply { rightMargin = a.dp(10) })
        val col = LinearLayout(a).apply { orientation = LinearLayout.VERTICAL }
        col.addView(a.text(p.name, 14f, readable(p.color), lines = 1))
        col.addView(a.text(p.note.ifBlank { tr("No note. Tap to add one.", "Not yok. Eklemek için dokunun.") }, 13f, if (p.note.isBlank()) C.DIM else C.TEXT))
        r.addView(col, lpL(0, WRAP, 1f))
        return r
    }

    /** New ([p] = null) or changed. */
    fun edit(p: Places.Place?, lat: Double, lon: Double, name: String, ref: String) {
        var icon = p?.icon ?: "star"
        var color = p?.color ?: Places.COLORS[0]
        val box = LinearLayout(a).apply { orientation = LinearLayout.VERTICAL; setPadding(a.dp(20), a.dp(8), a.dp(20), a.dp(4)) }
        val nameE = EditText(a).apply { hint = tr("Name", "Ad"); setSingleLine(); setText(p?.name ?: name); inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES }
        val noteE = EditText(a).apply {
            hint = tr("Note (shown when you select the place)", "Not (yeri seçince görünür)"); setText(p?.note ?: "")
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            minLines = 2; maxLines = 6; gravity = Gravity.TOP
        }
        box.addView(nameE); box.addView(noteE)
        val icons = ArrayList<Pair<String, TextView>>(); val colors = ArrayList<Pair<Int, View>>()
        fun paint() {
            for ((k, v) in icons) v.background = ripple(a.outline(a.dpf(10), if (k == icon) color else C.OUTLINE))
            for ((k, v) in colors) v.background = ripple(a.outlineOval(if (k == color) 0xFFFFFFFF.toInt() else k, k))
        }
        for (part in Places.ICONS.entries.chunked(6)) {
            val r = LinearLayout(a).apply { orientation = LinearLayout.HORIZONTAL }
            for ((k, g) in part) {
                val v = a.text(g, 20f).apply { gravity = Gravity.CENTER; contentDescription = Places.iconName(k); setOnClickListener { icon = k; paint() } }
                icons.add(k to v)
                r.addView(v, lpL(0, a.dp(44), 1f).apply { setMargins(a.dp(2), a.dp(2), a.dp(2), a.dp(2)) })
            }
            box.addView(r)
        }
        val r = LinearLayout(a).apply { orientation = LinearLayout.HORIZONTAL; setPadding(0, a.dp(8), 0, 0) }
        for (c in Places.COLORS) {
            val v = View(a).apply { setOnClickListener { color = c; paint() } }
            colors.add(c to v)
            r.addView(LinearLayout(a).apply { gravity = Gravity.CENTER; addView(v, lpL(a.dp(28), a.dp(28))) }, lpL(0, WRAP, 1f))
        }
        box.addView(r)
        paint()
        val d = android.app.AlertDialog.Builder(a).setTitle(if (p == null) tr("Save place", "Yeri kaydet") else tr("Edit place", "Yeri düzenle"))
            .setView(ScrollView(a).apply { addView(box) })
            .setPositiveButton(tr("Save", "Kaydet")) { _, _ ->
                val n = Places.Place(p?.id ?: Places.newId(), nameE.text.toString().trim().ifEmpty { name.ifEmpty { tr("Place", "Yer") } }, noteE.text.toString().trim(), icon, color, lat, lon, ref, p?.at ?: System.currentTimeMillis())
                try { places.put(n) } catch (_: Exception) { Toast.makeText(a, tr("Could not save (storage full?)", "Kaydedilemedi (depolama dolu mu?)"), Toast.LENGTH_LONG).show() }
                a.marksChanged()
                if (p == null && ref.isEmpty()) a.show(Screen.Mine(n.id), replaceAll = true) else a.render()
            }
            .setNegativeButton(tr("Cancel", "İptal"), null)
        if (p != null) d.setNeutralButton(tr("Delete", "Sil")) { _, _ -> remove(p) }
        d.show()
    }

    fun remove(p: Places.Place) {
        android.app.AlertDialog.Builder(a).setTitle(tr("Delete “${p.name}”?", "“${p.name}” silinsin mi?"))
            .setPositiveButton(tr("Delete", "Sil")) { _, _ -> try { places.remove(p.id) } catch (_: Exception) {}; a.marksChanged(); a.render() }
            .setNegativeButton(tr("Cancel", "İptal"), null).show()
    }

    /** Opens a saved place: the map goes there when a card has it. */
    fun open(p: Places.Place) {
        val there = a.goTo(p.lat, p.lon, 16.0)
        val city = p.ref.split(':')
        when {
            there && p.ref.startsWith("poi:") -> a.show(Screen.PlaceS(p.ref.drop(4).toLongOrNull() ?: 0, p.id), replaceAll = true)
            there && city.size == 3 && city[0] == "stop" && city[1] == City.id -> a.show(Screen.StopS(city[2].toIntOrNull() ?: 0, p.id), replaceAll = true)
            else -> a.show(Screen.Mine(p.id), replaceAll = true)
        }
    }

    fun render(s: Screen.Mine, t: Int) {
        val p = places.get(s.id) ?: return a.closeSheet()
        a.header(p.name, tr("My place · ", "Yerim · ") + Places.iconName(p.icon))
        a.map.circle = null; a.map.lines = emptyList()
        a.map.dots = emptyList()
        val head = arrayOf(noteCard(p), a.routeButtons(Pt(p.lat, p.lon, p.name)), a.coordinates(p.lat, p.lon),
            LinearLayout(a).apply {
                setPadding(0, 0, 0, a.dp(4))
                addView(a.button(tr("Edit", "Düzenle")) { edit(p, p.lat, p.lon, p.name, p.ref) }, lpL(WRAP, WRAP).apply { rightMargin = a.dp(8) })
                addView(a.button(tr("Delete", "Sil"), C.CARD, C.RED) { remove(p) }, lpL(WRAP, WRAP).apply { rightMargin = a.dp(8) })
                addView(a.button(tr("Share", "Paylaş")) { share(p) }, lpL(WRAP, WRAP))
            })
        a.body(*head)
        a.nearRowsAt(p.lat, p.lon, t) { rows -> a.body(*head, *rows.toTypedArray()) }
    }

    private fun share(p: Places.Place) {
        val at = String.format(java.util.Locale.US, "%.6f,%.6f", p.lat, p.lon)
        val s = p.name + (if (p.note.isNotBlank()) "\n" + p.note else "") + "\nhttps://www.openstreetmap.org/?mlat=${at.substringBefore(',')}&mlon=${at.substringAfter(',')}#map=17/${at.replace(',', '/')}"
        try { a.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, s), null)) } catch (_: Exception) {}
    }

    fun renderAll() {
        val l = places.all
        a.header(tr("My places", "Yerlerim"), if (l.isEmpty()) null else tr("${l.size} places · hold one to edit it", "${l.size} yer · düzenlemek için basılı tutun"))
        a.map.circle = null; a.map.lines = emptyList(); a.map.dots = emptyList()
        val v = ArrayList<View>()
        if (l.isEmpty()) v.add(a.note(tr("Nothing saved yet. Tap the map, a stop or a place, then “☆ Save”. You can add a note, an icon and a colour.",
            "Henüz kayıtlı yer yok. Haritaya, bir durağa ya da yere dokunup “☆ Kaydet” deyin. Not, ikon ve renk ekleyebilirsiniz.")))
        val here = if (a.map.hasMe()) a.map.meLat() to a.map.meLon() else null
        for (p in l) {
            val far = here?.let { Fmt.dist(Geo.dist(it.first, it.second, p.lat, p.lon)) }
            v.add(a.row(dot(p), p.name, listOfNotNull(p.note.lines().first().ifBlank { null }, far).joinToString(" · "), leadSize = a.dp(34), onLong = { edit(p, p.lat, p.lon, p.name, p.ref) }) { open(p) })
        }
        v.add(LinearLayout(a).apply {
            setPadding(0, a.dp(10), 0, 0)
            if (l.isNotEmpty()) addView(a.button(tr("Export", "Dışa aktar")) { a.exportPlaces() }, lpL(WRAP, WRAP).apply { rightMargin = a.dp(8) })
            addView(a.button(tr("Import", "İçe aktar")) { a.importPlaces() }, lpL(WRAP, WRAP))
        })
        v.add(a.note(tr("The file also opens in Plain Maps on the computer, and the other way round.", "Dosya bilgisayardaki Plain Maps'te de açılır; oradan alınan dosya da burada.")))
        a.body(*v.toTypedArray())
    }
}

/** Fishing mode's pages: a sea, lake or spot with its fish, a fish, and the list of all waters. */
class FishPages(private val a: MainActivity) {
    private val f get() = Fishing.get(a)
    private val day get() = Calendar.getInstance().let { it.get(Calendar.DAY_OF_MONTH) to it.get(Calendar.MONTH) + 1 }

    private fun closed(x: Fishing.Fish, lat: Double, lon: Double) = day.let { (d, m) -> Fishing.closedOn(Fishing.season(x, lat, lon), d, m) }
    /** How likely it is now and here, 0 … 100 in steps of five; the depth counts if it is known. */
    private fun chance(x: Fishing.Fish, around: List<String>, depth: Float = 0f): Int {
        val (d, m) = day
        return (Fishing.chance(x, d, m, around) * Fishing.depthFit(x, depth) / 5).let { Math.round(it) * 5 }
    }
    private fun percent(n: Int) = tr("$n%", "%$n")
    /** The waters whose numbers count on a page: the tapped point's, or a listed water's own. */
    private fun around(w: Fishing.Water, lat: Double, lon: Double) = if (w.lake) listOf(w.id) else (if (w.sea) listOf(w.id) else emptyList()) + f!!.around(lat, lon).filter { it != w.id && f!!.water(it)?.sea == true }

    private fun lead(s: String, color: Int) = a.text(s, 15f).apply { gravity = Gravity.CENTER; background = a.outlineOval(color) }

    fun glyph(w: Fishing.Water) = when (w.kind) { "sea" -> "🌊"; "lake" -> "🏞️"; else -> "🎣" }

    /** [depth]: at the tapped point, 0 = not known. */
    fun water(s: Screen.WaterS) {
        val w = f?.water(s.id) ?: return a.closeSheet()
        val lat = if (s.lat.isNaN()) w.lat else s.lat; val lon = if (s.lon.isNaN()) w.lon else s.lon
        val kind = when (w.kind) { "sea" -> tr("Sea", "Deniz"); "lake" -> tr("Lake", "Göl"); else -> tr("Fishing spot", "Mera") }
        // a spot's own depth is only told, not counted: one casts from there into deeper water
        val spot = if (w.spot && s.depth <= 0) Style.depth?.at(w.lat, w.lon)?.takeIf { it >= 2 } else null
        a.header(w.name, listOfNotNull(kind, spot?.let { tr("about ${DepthGrid.text(it)} deep there", "orada yaklaşık ${DepthGrid.text(it)} derin") }, if (s.depth > 0) tr("about ${DepthGrid.text(s.depth)} deep here", "burada yaklaşık ${DepthGrid.text(s.depth)} derin") else null,
            if (w.lake && w.deep.isNotEmpty()) (if ('/' in w.deep) tr(w.deep.substringAfter('/'), w.deep.substringBefore('/')) else tr("deepest ${w.deep}", "en derin ${w.deep}")) else null).joinToString(" · "))
        a.map.circle = null; a.map.lines = emptyList()
        a.map.dots = if (s.lat.isNaN()) emptyList() else listOf(MapView.Dot(Geo.mx(lon), Geo.my(lat), C.HIGHLIGHT, 4.5f, 0xFF000000.toInt()))
        val v = ArrayList<View>()
        if (!s.lat.isNaN() || w.spot) v.add(a.routeButtons(Pt(lat, lon, w.name)))
        if (w.about.isNotBlank()) v.add(a.note(w.about, C.TEXT))
        v.addAll(a.advicePages.of(w))
        if (s.depth > 0 && w.lake && Style.lakes?.measured(lat, lon) != true) v.add(a.note(tr("The lake's depth is an estimate from its shape and its known greatest depth.", "Göl derinliği, gölün biçiminden ve bilinen en derin yerinden hesaplanan bir tahmindir.")))
        if (w.sea && !s.lat.isNaN()) f!!.near(lat, lon).filter { it.spot && Geo.dist(lat, lon, it.lat, it.lon) < 15_000 }.take(3).let { l ->
            if (l.isNotEmpty()) { v.add(title(tr("Spots close by", "Yakındaki meralar"))); for (x in l) v.add(waterRow(x, lat, lon)) }
        }
        // what is found now comes first
        val near = around(w, lat, lon)
        val l = w.fish.map { it to chance(it, near, s.depth) }.sortedByDescending { it.second }
        val (shut, open) = l.partition { closed(it.first, lat, lon) }
        if (l.isNotEmpty()) v.add(a.note(tr("The percentage is an estimate for today: how good it is compared with the fish's own best time" + (if (s.depth > 0) ", at this depth." else "."),
            "Yüzde bugün için bir tahmindir: balığın kendi en iyi zamanına göre" + (if (s.depth > 0) " ve bu derinlikte" else "") + " ne kadar bulunduğunu gösterir.")))
        fun group(name: String, g: List<Pair<Fishing.Fish, Int>>) {
            if (g.isEmpty()) return
            v.add(title("$name · ${g.size}"))
            for ((x, n) in g) v.add(row(x, n, lat, lon, s.depth))
        }
        group(tr("Found now", "Şu an bulunur"), open.filter { it.second >= 45 })
        group(tr("Few now", "Şu an az bulunur"), open.filter { it.second in 20..44 })
        group(tr("Not the time or place", "Şu an zamanı ya da yeri değil"), open.filter { it.second < 20 })
        group(tr("Closed season or forbidden", "Av yasağında"), shut)
        if (w.rules.isNotBlank()) { v.add(title(tr("Rules here", "Buradaki kurallar"))); v.add(a.note(w.rules)) }
        v.add(source())
        a.body(*v.toTypedArray())
    }

    private fun title(s: String) = a.text(s, 14f, C.TEXT, bold = true).apply { setPadding(a.dp(6), a.dp(10), a.dp(6), a.dp(4)) }

    /** Both names side by side, the app's language first. */
    private fun names(x: Fishing.Fish) = android.text.SpannableString("${x.name} · ${x.other}").apply {
        setSpan(android.text.style.ForegroundColorSpan(C.DIM), x.name.length, length, 0)
    }

    /** The percentage in its colour with the word for it below. */
    private fun badge(big: String, small: String, color: Int) = LinearLayout(a).apply {
        orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; minimumWidth = a.dp(62)
        addView(a.text(big, 15f, color, bold = true).apply { gravity = Gravity.CENTER })
        addView(a.text(small, 11f, color).apply { gravity = Gravity.CENTER })
    }

    private fun row(x: Fishing.Fish, n: Int, lat: Double, lon: Double, depth: Float): View {
        val shut = closed(x, lat, lon)
        val fit = Fishing.depthFit(x, depth)
        val sub = listOf(if (shut && x.closed != "X") tr("closed: ", "yasak: ") + Fishing.dates(Fishing.season(x, lat, lon)) else if (shut) "" else if (fit < .6f) (if (depth < (x.deep.substringBefore('-').toFloatOrNull() ?: 0f)) tr("too shallow here", "burası sığ") else tr("too deep here", "burası derin")) + " (${x.deep.replace('-', '–')} m)"
            else tr("best: ", "en iyi: ") + Fishing.months(x.best), if (x.size.isNotBlank()) tr("min. ${x.size}", "en az ${x.size}") else "").filter { it.isNotEmpty() }.joinToString(" · ")
        val r = a.row(FishArt.Plate(a, x.id, true), names(x), sub, lines = 2) { a.show(Screen.FishS(x.id, lat, lon, depth)) } as LinearLayout
        r.addView(if (shut) badge("⛔", tr("closed", "yasak"), C.RED) else badge(percent(n), Fishing.word(n), Fishing.color(n)), lpL(WRAP, WRAP).apply { leftMargin = a.dp(6) })
        return r
    }

    /** Fish of the guide by how good they are now, for the place in the middle of the map. */
    fun rows(ids: List<String>): List<View> {
        val (lat, lon) = a.here(); val near = f!!.around(lat, lon)
        return ids.mapNotNull { f!!.fish[it] }.map { it to chance(it, near) }.sortedWith(compareBy({ closed(it.first, lat, lon) }, { -it.second })).map { (x, n) -> row(x, n, lat, lon, 0f) }
    }

    fun fish(s: Screen.FishS) {
        val x = f?.fish?.get(s.id) ?: return a.closeSheet()
        a.header(names(x), x.latin, lines = 2)
        val v = ArrayList<View>(); val parts = ArrayList<Pair<String, View>>()
        v.add(a.wikiPages.path("fish", x.name.substringBefore(" (")))
        val season = Fishing.season(x, s.lat, s.lon)
        val shut = closed(x, s.lat, s.lon)
        val near = f!!.around(s.lat, s.lon)
        val n = chance(x, near, s.depth)
        val look = FishArt.look(a, x.id)
        v.add(FishArt.Plate(a, x.id, false, look?.marks ?: emptyList()))
        if (look != null) {
            v.add(a.note(look.marks.withIndex().joinToString("\n") { (i, m) -> "${i + 1}  ${m.text}" }, C.TEXT))
            v.add(a.note(look.note))
        }
        v.add(LinearLayout(a).apply {
            gravity = Gravity.CENTER_VERTICAL; setPadding(a.dp(6), a.dp(6), a.dp(6), a.dp(2))
            addView(a.text(tr("Found through the year", "Yıl içinde bulunma durumu"), 14f, C.TEXT, bold = true), lpL(0, WRAP, 1f))
            addView(if (shut) badge("⛔", tr("closed", "yasak"), C.RED) else badge(percent(n), Fishing.word(n) + tr(" now", ""), Fishing.color(n)))
        })
        v.add(FishArt.Months(a, IntArray(12) { Fishing.chance(x, 15, it + 1, near) }, BooleanArray(12) { Fishing.closedOn(season, 15, it + 1) }, day.second))
        if (x.swing > 0) v.add(a.note(tr("Changes a lot from year to year: between 2014 and 2025 the best year brought ${x.swing} times as much to İstanbul's fish market as the worst.", "Yıldan yıla çok değişir: 2014–2025 arasında İstanbul balık haline en iyi yılda en kötü yılın ${x.swing} katı geldi.")))
        if (!shut && Fishing.depthFit(x, s.depth) < .6f) v.add(a.note(tr("The month is counted together with the depth you tapped (${DepthGrid.text(s.depth)}), which does not suit it.", "Yüzdede dokunduğunuz yerin derinliği de (${DepthGrid.text(s.depth)}) hesaba katıldı; bu balık için uygun değil.")))
        fun info(k: String, value: String, color: Int = C.TEXT) {
            if (value.isBlank()) return
            v.add(LinearLayout(a).apply {
                orientation = LinearLayout.VERTICAL; setPadding(a.dp(6), a.dp(5), a.dp(6), a.dp(5))
                addView(a.text(k, 12f, C.DIM)); addView(a.wikiPages.text(value, 14.5f, color))
            })
        }
        when {
            x.closed == "X" -> info(tr("Rule", "Kural"), tr("Fishing for this species is forbidden all year.", "Bu türün avlanması yıl boyu yasaktır."), C.RED)
            season.isNotEmpty() -> info(tr("Closed season", "Av yasağı"), Fishing.dates(season) + if (shut) tr(" · closed now", " · şu anda yasak") else tr(" · open now", " · şu anda serbest"), if (shut) C.RED else C.TEXT)
            else -> info(tr("Closed season", "Av yasağı"), tr("None in the communiqué for amateurs", "Amatör tebliğinde yok"))
        }
        info(tr("Smallest size allowed", "En küçük boy"), x.size)
        info(tr("Daily limit", "Günlük sınır"), x.most)
        if (look != null) info(tr("Usual length", "Olağan boyu"), tr("${look.usual} cm, at most about ${look.most} cm", "${look.usual} cm, en çok yaklaşık ${look.most} cm"))
        info(tr("Best months", "En iyi aylar"), Fishing.months(x.best))
        info(tr("Depth it is found at", "Bulunduğu derinlik"), x.deep.replace('-', '–') + " m")
        fun head(k: String, short: String) = title(k).let { v.add(it); parts.add(short to it) }
        fun part(k: String, short: String, value: String) { head(k, short); v.add(a.wikiPages.para(value)) }
        part(tr("How it lives", "Davranışı"), tr("Life", "Davranış"), x.life)
        if (x.sought) {
            part(tr("Bait", "Yem"), tr("Bait", "Yem"), x.bait)
            a.wikiPages.cards(Fishing.links(x.bait))?.let { v.add(it) }
            part(tr("Why these baits", "Neden bu yemler?"), tr("Why", "Neden"), x.why)
            val hook = a.wikiPages.hooking(x)
            if (hook.isNotEmpty()) { head(tr("Putting the bait on", "Yem nasıl takılır?"), tr("Hooking", "Takma")); v.addAll(hook) }
            head(tr("Catching it", "Avlanması"), tr("Catching", "Av"))
            info(tr("Gear", "Ekipman"), x.gear)
            info(tr("How", "Nasıl avlanır"), x.how)
        } else {
            part(tr("What it eats", "Ne yer?"), tr("Food", "Beslenme"), x.why)
            info(tr("Beware", "Dikkat"), x.how)
        }
        head(tr("Tips", "Tüyolar"), tr("Tips", "Tüyolar"))
        v.addAll(a.wikiPages.list(x.tips, false))
        val at = f!!.watersOf(x).sortedBy { Geo.dist(s.lat, s.lon, it.lat, it.lon) }
        if (at.isNotEmpty()) {
            head(tr("Where · ${at.size}", "Nerede · ${at.size}"), tr("Where", "Nerede"))
            for (w in at.take(12)) v.add(waterRow(w, s.lat, s.lon))
        }
        v.add(source())
        a.wikiPages.contents(parts)
        a.body(*v.toTypedArray())
    }

    private fun waterRow(w: Fishing.Water, lat: Double, lon: Double) = a.row(lead(glyph(w), 0xFF2F9DB0.toInt()), w.name,
        (if (w.sea) "" else Fmt.dist(Geo.dist(lat, lon, w.lat, w.lon)) + " · ") + w.fish.filter { !closed(it, w.lat, w.lon) }.sortedByDescending { chance(it, around(w, w.lat, w.lon)) }.take(4).joinToString(", ") { it.name } + if (w.fish.size > 4) "…" else "", leadSize = a.dp(32)) {
        if (!w.sea && a.goTo(w.lat, w.lon, if (w.lake) 12.0 else 13.5)) a.show(Screen.WaterS(w.id)) else a.show(Screen.WaterS(w.id))
    }

    /** All waters: seas, then spots and lakes by distance. */
    fun all() {
        val g = f ?: return a.closeSheet()
        a.header(tr("Fishing", "Balıkçılık"), tr("Tap the sea, a lake or an icon on the map, or pick here", "Haritada denize, göle ya da bir ikona dokunun ya da buradan seçin"))
        a.map.circle = null; a.map.lines = emptyList(); a.map.dots = emptyList()
        val (lat, lon) = a.here()
        val v = ArrayList<View>()
        val near = g.near(lat, lon)
        v.add(a.advicePages.link())
        v.add(a.row(a.text("📖", 16f).apply { gravity = Gravity.CENTER; background = a.outlineOval(C.ACCENT) }, tr("Fishing guide", "Balıkçılık rehberi"),
            tr("${g.fish.size} fish, ${g.wiki.size} articles: baits and how to hook them, lures, rigs, skills", "${g.fish.size} balık, ${g.wiki.size} madde: yemler ve nasıl takıldıkları, yapay yemler, takımlar, teknikler"), leadSize = a.dp(34)) { a.show(Screen.Wiki("guide")) })
        val around = g.around(lat, lon)
        val best = g.fish.values.map { it to chance(it, around) }.filter { it.second >= 70 && !closed(it.first, lat, lon) }.sortedByDescending { it.second }
        if (best.isNotEmpty()) {
            v.add(title(tr("At their best now", "Şu an en iyi zamanı olanlar") + " · ${best.size}"))
            for ((x, n) in best.take(4)) v.add(row(x, n, lat, lon, 0f))
            if (best.size > 4) {
                val more = LinearLayout(a).apply { orientation = LinearLayout.VERTICAL }
                more.addView(a.button(tr("${best.size - 4} more", "${best.size - 4} tane daha")) { more.removeAllViews(); for ((x, n) in best.drop(4)) more.addView(row(x, n, lat, lon, 0f)) }, lpL(WRAP, WRAP))
                v.add(more)
            }
        }
        v.add(title(tr("Seas", "Denizler"))); for (w in g.waters.filter { it.sea }) v.add(waterRow(w, lat, lon))
        v.add(title(tr("Spots, nearest first", "Meralar, en yakından"))); for (w in near.filter { it.spot }) v.add(waterRow(w, lat, lon))
        v.add(title(tr("Lakes, nearest first", "Göller, en yakından"))); for (w in near.filter { it.lake }) v.add(waterRow(w, lat, lon))
        v.add(source())
        a.body(*v.toTypedArray())
    }

    private fun source() = a.note(tr(
        "Sizes, limits and closed seasons: amateur fishing communiqué 6/2 (no. 2024/21, changed by 2026/26 on 16 September 2026). Rules change: check the current communiqué before you fish. " +
            "Which fish live where, months, percentages, gear, tips and how baits are hooked are general knowledge, not a survey. How the fish live and what they eat: after FishBase and Wikipedia. Lake depths are estimates; sea depth: EMODnet Bathymetry. Not for navigation. The fish are drawings: don't rely on them alone to tell venomous or protected species.",
        "Boy, adet ve yasak dönemler: 6/2 numaralı Amatör Amaçlı Su Ürünleri Avcılığı Tebliği (2024/21; 16.09.2026 tarihli 2026/26 değişikliğiyle). Kurallar değişir; ava çıkmadan güncel tebliğe bakın. " +
            "Hangi balığın nerede olduğu, aylar, yüzdeler, ekipman, tüyolar ve yem takma anlatımları genel bilgidir, ölçüm değildir. Balıkların davranışı ve beslenmesi: FishBase ve Vikipedi'den derlendi. Göl derinlikleri tahmindir; deniz derinliği: EMODnet Bathymetry. Seyir için kullanılmaz. Balık görselleri çizimdir: zehirli ya da korunan türleri ayırırken yalnızca onlara güvenmeyin."))
}
