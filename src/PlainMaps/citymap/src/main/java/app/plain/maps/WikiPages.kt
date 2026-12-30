package app.plain.maps

import android.text.Editable
import android.text.SpannableStringBuilder
import android.text.TextPaint
import android.text.TextUtils
import android.text.TextWatcher
import android.text.method.LinkMovementMethod
import android.text.style.ClickableSpan
import android.view.Gravity
import android.view.View
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.TextView
import app.plain.lang.tr
import app.plain.maps.MainActivity.Screen

/** The fishing guide as a wiki: texts whose highlighted words open a page, the articles on baits, lures, rigs and skills, and their index. */
class WikiPages(private val a: MainActivity) {
    private val f get() = Fishing.get(a)
    private val kinds get() = listOf("fish" to tr("Fish", "Balıklar"), "bait" to tr("Baits", "Yemler"), "lure" to tr("Lures", "Yapay yemler"), "rig" to tr("Rigs", "Takımlar"), "skill" to tr("Skills", "Teknikler"))
    private val guide get() = tr("Fishing guide", "Balıkçılık rehberi")

    /** Opens what a link names: a fish, an article, a group of them, or the index ("guide"). */
    fun open(id: String) {
        val now = a.top()
        if (f?.fish?.containsKey(id) != true) return a.show(Screen.Wiki(id))
        // a fish is judged for the place the pages before it were about
        val (la, lo) = (now as? Screen.FishS)?.let { it.lat to it.lon } ?: a.here()
        a.show(Screen.FishS(id, la, lo, (now as? Screen.FishS)?.depth ?: 0f))
    }

    private inner class Link(val id: String) : ClickableSpan() {
        override fun onClick(v: View) = open(id)
        override fun updateDrawState(p: TextPaint) { p.color = C.ACCENT; p.isUnderlineText = true; p.bgColor = 0x2626C6DA }
    }

    /** [s] with its [[id|words]] as links. */
    fun rich(s: String): CharSequence {
        val out = SpannableStringBuilder(); var at = 0
        for (m in Fishing.LINK.findAll(s)) {
            out.append(s, at, m.range.first)
            val from = out.length
            out.append(m.groupValues[2]).setSpan(Link(m.groupValues[1]), from, out.length, 0)
            at = m.range.last + 1
        }
        return out.append(s, at, s.length)
    }

    fun text(s: String, sp: Float = 14.5f, color: Int = C.TEXT): TextView = a.text(rich(s), sp, color).apply {
        setLineSpacing(0f, 1.18f)
        if ("[[" in s) { movementMethod = LinkMovementMethod.getInstance(); highlightColor = 0x5526C6DA }
    }

    fun note(s: String) = text(s, 13f).apply { setPadding(a.dp(6), a.dp(8), a.dp(6), a.dp(8)) }
    fun title(s: String) = a.text(s, 14f, C.TEXT, bold = true).apply { setPadding(a.dp(6), a.dp(12), a.dp(6), a.dp(4)) }
    fun para(s: String) = text(s).apply { setPadding(a.dp(6), 0, a.dp(6), a.dp(6)) }

    /** "Guide › Baits › Shrimp": where the page stands. */
    fun path(kind: String, name: String) = text("[[guide|${tr("Guide", "Rehber")}]]  ›  [[$kind|${kinds.first { it.first == kind }.second}]]  ›  $name", 12.5f, C.DIM).apply { setPadding(a.dp(6), a.dp(2), a.dp(6), a.dp(8)) }

    /** Lines with a bullet, or a number each. */
    fun list(l: List<String>, numbers: Boolean): List<View> = l.mapIndexed { i, t ->
        LinearLayout(a).apply {
            setPadding(a.dp(6), a.dp(3), a.dp(6), a.dp(3))
            addView(if (numbers) a.text("${i + 1}", 12f, C.ACCENT, bold = true).apply { gravity = Gravity.CENTER; includeFontPadding = false; background = a.outlineOval(C.ACCENT) } else a.text("•", 14.5f, C.DIM),
                if (numbers) lpL(a.dp(22), a.dp(22)).apply { rightMargin = a.dp(9); topMargin = a.dp(1) } else lpL(a.dp(14), WRAP))
            addView(text(t), lpL(0, WRAP, 1f))
        }
    }

    /** The page's sections as buttons that stay above it. */
    fun contents(l: List<Pair<String, View>>) = a.pin(HorizontalScrollView(a).apply {
        isHorizontalScrollBarEnabled = false; setPadding(0, 0, 0, a.dp(4))
        addView(LinearLayout(a).apply { for ((name, v) in l) addView(a.chip(name) { a.scrollTo(v) }, lpL(WRAP, WRAP).apply { rightMargin = a.dp(6) }) })
    })

    private fun picture(id: String): View? = when {
        f!!.fish.containsKey(id) -> FishArt.Plate(a, id, true)
        f!!.wiki[id]?.pic == true -> FishArt.Plate(a, "b_$id", true)
        else -> null
    }

    /** Pages side by side, each with its picture. */
    fun cards(ids: List<String>): View? {
        val l = ids.mapNotNull { i -> (f!!.wiki[i]?.name ?: f!!.fish[i]?.name)?.let { i to it } }
        if (l.isEmpty()) return null
        return HorizontalScrollView(a).apply {
            isHorizontalScrollBarEnabled = false; setPadding(a.dp(4), a.dp(2), 0, a.dp(6))
            addView(LinearLayout(a).apply {
                for ((i, n) in l) addView(LinearLayout(a).apply {
                    orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER_HORIZONTAL; setPadding(a.dp(7), a.dp(7), a.dp(7), a.dp(6))
                    background = ripple(a.outline(a.dpf(10), 0x9926C6DA.toInt())); contentDescription = n
                    setOnClickListener { open(i) }
                    addView(picture(i) ?: a.text("📖", 19f).apply { gravity = Gravity.CENTER }, lpL(a.dp(96), a.dp(46)))
                    addView(a.text(n.substringBefore(" ("), 12f, C.ACCENT, lines = 1).apply { gravity = Gravity.CENTER; setPadding(0, a.dp(4), 0, 0) }, lpL(a.dp(96), WRAP))
                }, lpL(WRAP, WRAP).apply { rightMargin = a.dp(8) })
            })
        }
    }

    /** An article's drawing with its numbers and what they say. */
    fun drawing(id: String): List<View> {
        val marks = FishArt.marks(a, id)
        if (f?.wiki?.get(id)?.pic != true) return emptyList()
        return listOfNotNull(FishArt.Plate(a, "b_$id", false, marks), if (marks.isEmpty()) null else a.note(marks.withIndex().joinToString("\n") { (i, m) -> "${i + 1}  ${m.text}" }, C.TEXT))
    }

    /** How a fish's baits go on the hook: what suits it, the first bait's drawing, and the others to open. */
    fun hooking(x: Fishing.Fish): List<View> {
        if (x.hook.isBlank()) return emptyList()
        val ids = (Fishing.links(x.hook) + Fishing.links(x.bait)).distinct().filter { f!!.wiki[it]?.kind.let { k -> k == "bait" || k == "lure" } }
        val first = ids.firstOrNull { f!!.wiki.getValue(it).pic }
        val v = ArrayList<View>()
        v.add(para(x.hook))
        if (first != null) {
            v.addAll(drawing(first))
            v.add(LinearLayout(a).apply { setPadding(a.dp(4), 0, 0, a.dp(6)); addView(a.button(f!!.wiki.getValue(first).name.substringBefore(" (") + tr(": step by step ›", ": adım adım ›"), C.ACCENT) { open(first) }, lpL(WRAP, WRAP)) })
        }
        return v
    }

    fun page(s: Screen.Wiki) {
        val g = f ?: return a.closeSheet()
        a.map.circle = null; a.map.lines = emptyList(); a.map.dots = emptyList()
        val x = g.wiki[s.id]
        if (x != null) article(x) else if (kinds.any { it.first == s.id }) group(s.id) else index(s)
    }

    private fun article(x: Fishing.Article) {
        val kind = when (x.kind) { "bait" -> tr("Bait", "Yem"); "lure" -> tr("Lure", "Yapay yem"); "rig" -> tr("Rig", "Takım"); else -> tr("Skill", "Teknik") }
        a.header(android.text.SpannableString(if (x.name == x.other) x.name else "${x.name} · ${x.other}").apply { setSpan(android.text.style.ForegroundColorSpan(C.DIM), x.name.length, length, 0) }, kind, lines = 2)
        val (steps, keep) = when (x.kind) {
            "bait" -> tr("Putting it on the hook", "İğneye nasıl takılır?") to tr("Finding and keeping it", "Bulma ve saklama")
            "lure" -> tr("Tying and working it", "Nasıl bağlanır ve oynatılır?") to tr("Choosing one", "Seçerken")
            "rig" -> tr("Setting it up", "Nasıl kurulur?") to tr("When to use it", "Ne zaman kullanılır?")
            else -> tr("Step by step", "Adım adım") to tr("Beware", "Dikkat")
        }
        val v = ArrayList<View>(); val parts = ArrayList<Pair<String, View>>()
        fun part(name: String, short: String) = title(name).also { v.add(it); parts.add(short to it) }
        v.add(path(x.kind, x.name))
        v.add(para(x.about))
        part(steps, tr("How", "Nasıl")); v.addAll(drawing(x.id)); v.addAll(list(x.steps, true))
        part(keep, keep.trimEnd('?')); v.add(para(x.keep))
        if (x.fish.isNotEmpty()) {
            part((if (x.kind == "skill") tr("Fish it concerns", "İlgili balıklar") else tr("Fish it is for", "Hangi balıklar için")) + " · ${x.fish.size}", tr("Fish", "Balıklar"))
            v.addAll(a.fishPages.rows(x.fish))
        }
        cards(x.see)?.let { part(tr("See also", "Ayrıca bakın"), tr("See also", "İlgili")); v.add(it) }
        v.add(a.note(tr("How baits are hooked and rigs are tied is anglers' general knowledge. The drawings are simplified.", "Yem takma ve takım kurma anlatımları genel balıkçılık bilgisidir. Çizimler sadeleştirilmiştir.")))
        contents(parts)
        a.body(*v.toTypedArray())
    }

    private fun row(x: Fishing.Article) = a.row(picture(x.id) ?: a.text("📖", 19f).apply { gravity = Gravity.CENTER; minWidth = a.dp(70) }, x.name, Fishing.plain(x.about)) { open(x.id) }

    private fun group(kind: String) {
        val l = if (kind == "fish") a.fishPages.rows(f!!.fish.keys.toList()) else f!!.wiki.values.filter { it.kind == kind }.sortedWith(compareBy(java.text.Collator.getInstance()) { it.name }).map(::row)
        a.header(kinds.first { it.first == kind }.second, tr("${l.size} pages", "${l.size} madde"))
        a.body(text("[[guide|${tr("Guide", "Rehber")}]]  ›  ${kinds.first { it.first == kind }.second}", 12.5f, C.DIM).apply { setPadding(a.dp(6), a.dp(2), a.dp(6), a.dp(8)) }, *l.toTypedArray())
    }

    private fun index(s: Screen.Wiki) {
        val g = f!!
        a.header(guide, tr("${g.fish.size + g.wiki.size} pages · highlighted words are links", "${g.fish.size + g.wiki.size} madde · renkli sözcükler bağlantıdır"))
        val found = LinearLayout(a).apply { orientation = LinearLayout.VERTICAL }
        fun fill() {
            found.removeAllViews()
            val words = Text.norm(s.query).split(' ').filter { it.isNotEmpty() }
            if (words.isEmpty()) {
                for ((k, name) in kinds) {
                    val ids = if (k == "fish") listOf("cipura", "levrek", "lufer", "sazan", "turna", "kalamar") else g.wiki.values.filter { it.kind == k }.map { it.id }
                    val n = if (k == "fish") g.fish.size else ids.size
                    found.addView(LinearLayout(a).apply {
                        gravity = Gravity.CENTER_VERTICAL; background = ripple(null); setOnClickListener { open(k) }
                        addView(title("$name · $n"), lpL(0, WRAP, 1f))
                        addView(a.text(tr("all ›", "tümü ›"), 13f, C.ACCENT).apply { setPadding(a.dp(10), a.dp(10), a.dp(6), a.dp(4)) })
                    })
                    cards(ids)?.let { found.addView(it) }
                }
                return
            }
            fun hit(vararg n: String) = (" " + Text.norm(n.joinToString(" "))).let { t -> words.all { " $it" in t || " ${Fishing.soft(it)}" in t } }
            val fish = g.fish.values.filter { hit(it.name, it.other, it.latin) }.map { it.id }
            // names first, then pages that only speak of it
            val pages = g.wiki.values.filter { hit(it.name, it.other) }.let { l -> l + g.wiki.values.filter { it !in l && hit(Fishing.plain(it.about + " " + it.steps.joinToString(" "))) } }
            if (fish.isEmpty() && pages.isEmpty()) found.addView(a.note(tr("Nothing found.", "Bir şey bulunamadı.")))
            for (v in pages.map(::row) + a.fishPages.rows(fish)) found.addView(v)
        }
        val box = EditText(a).apply {
            hint = tr("Search the guide", "Rehberde ara"); setSingleLine(); textSize = 14.5f; setTextColor(C.TEXT); setHintTextColor(C.DIM); setText(s.query); ellipsize = TextUtils.TruncateAt.END
            background = a.outline(a.dpf(18), C.LINE); setPadding(a.dp(14), a.dp(8), a.dp(14), a.dp(8))
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(t: CharSequence?, x: Int, y: Int, z: Int) {}
                override fun onTextChanged(t: CharSequence?, x: Int, y: Int, z: Int) {}
                override fun afterTextChanged(t: Editable) { if (t.toString() != s.query) { s.query = t.toString(); fill() } }
            })
        }
        fill()
        a.body(box, found)
    }
}
