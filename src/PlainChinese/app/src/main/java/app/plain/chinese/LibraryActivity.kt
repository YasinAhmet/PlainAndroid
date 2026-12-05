package app.plain.chinese

import android.graphics.drawable.ColorDrawable
import android.os.Bundle
import android.text.Editable
import android.text.InputType
import android.text.TextWatcher
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.inputmethod.EditorInfo
import android.widget.BaseAdapter
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.TextView
import app.plain.hub.Hub
import app.plain.ui.Sheet

/**
 * Library tab: everyday words and sentences by level (A1-C2 = HSK 1-6) and topic, plus each level's full word list.
 * Tap an entry for its breakdown (listen, say it, characters); the speaker reads it at once. The field searches every
 * level by character, pinyin or English.
 */
class LibraryActivity : TabActivity() {
    private sealed class Row {
        class Head(val title: String) : Row()
        class Cat(val key: String, val words: Int, val sentences: Int) : Row()
        class Entry(val item: Data.Item, val showLevel: Boolean) : Row()
        class Note(val text: String) : Row()
    }

    private var level = 1
    private var cat: String? = null
    private var query = ""
    private var rows: List<Row> = emptyList()
    private lateinit var list: ListView
    private lateinit var field: EditText
    private val pills = ArrayList<TextView>()
    private val adapter = Rows()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Hub.gate(this, "library")) { finish(); return }
        level = savedInstanceState?.getInt("level") ?: Prefs.get(this, "lib_level", 1)
        cat = savedInstanceState?.getString("cat")
        list = ListView(this).apply {
            divider = null; selector = ColorDrawable(0); isVerticalScrollBarEnabled = false
            adapter = this@LibraryActivity.adapter
            setPadding(0, dp(4), 0, dp(8)); clipToPadding = false
        }
        val levels = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setPadding(dp(8), dp(6), dp(8), dp(2)) }
        for ((i, name) in Data.LEVELS.withIndex()) {
            val p = pill(name) { pick(i + 1) }.apply { setPadding(0, 0, 0, 0) }
            pills.add(p)
            levels.addView(p, LinearLayout.LayoutParams(0, dp(40), 1f).apply { leftMargin = dp(3); rightMargin = dp(3) })
        }
        val root = column(list.apply { layoutParams = LinearLayout.LayoutParams(MATCH, 0, 1f) }, levels)
        setContentView(Hub.wrap(this, "library", root))
        Hub.titleEnd(this)?.addView(icon(R.drawable.ic_more, tr("Menu", "Menü"), C.DIM) { menu() })
        Hub.bar(this)?.let { bar ->
            field = EditText(this).apply {
                hint = tr("Search: 中文, pinyin or English", "Ara: 中文, pinyin ya da İngilizce")
                setHintTextColor(C.LABEL); setTextColor(C.TEXT); textSize = 15f
                isSingleLine = true
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
                imeOptions = EditorInfo.IME_ACTION_SEARCH
                minHeight = dp(44)
                setPadding(dp(16), dp(10), dp(16), dp(10))
                background = outline(dpf(22f), C.OUTLINE_BTN)
                addTextChangedListener(object : TextWatcher {
                    override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                    override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                    override fun afterTextChanged(s: Editable?) { query = s.toString().trim(); refresh() }
                })
            }
            bar.addView(field, LinearLayout.LayoutParams(0, WRAP, 1f))
        }
        rows = listOf(Row.Note(tr("Loading…", "Yükleniyor…")))
        Data.whenReady(this) { refresh() }
    }

    override fun onSaveInstanceState(out: Bundle) { super.onSaveInstanceState(out); out.putInt("level", level); out.putString("cat", cat) }

    private fun pick(l: Int) {
        level = l
        Prefs.set(this, "lib_level", l)
        if (query.isNotEmpty()) field.setText("") else refresh()
    }

    private fun open(key: String?) { cat = key; refresh(); list.setSelection(0) }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        when {
            query.isNotEmpty() -> field.setText("")
            cat != null -> open(null)
            else -> @Suppress("DEPRECATION") super.onBackPressed()
        }
    }

    private fun refresh() {
        if (!Data.ready) return
        pills.forEachIndexed { i, p -> p.choose(i + 1 == level && query.isEmpty()) }
        val all = Data.library
        val out = ArrayList<Row>()
        when {
            query.isNotEmpty() -> {
                Hub.setTitle(this, tr("Search", "Arama")); Hub.setBack(this) { field.setText("") }
                val q = query.lowercase()
                val plain = q.replace(" ", "")
                val hits = all.filter { it.hanzi.contains(q) || it.en.lowercase().contains(q) || toneless(it).contains(plain) }
                    .distinctBy { it.hanzi }
                    .sortedWith(compareBy({ !(it.hanzi == q || it.en.lowercase() == q) }, { it.level }, { it.sentence }, { it.hanzi.length }))
                if (hits.isEmpty()) out.add(Row.Note(tr("Nothing in the library matches. Type Chinese in the Speak tab to look up any word.", "Kitaplıkta eşleşen yok. Herhangi bir kelimeye bakmak için Konuş sekmesine Çince yazın.")))
                hits.take(300).forEach { out.add(Row.Entry(it, true)) }
            }
            cat == null -> {
                Hub.setTitle(this, null); Hub.setBack(this, null)
                out.add(Row.Head(Data.LEVELS[level - 1] + "  ·  HSK $level"))
                val mine = all.filter { it.level == level }
                for (k in Data.CATS) {
                    val w = mine.count { it.cat == k && !it.sentence }; val s = mine.count { it.cat == k && it.sentence }
                    if (w + s > 0) out.add(Row.Cat(k, w, s))
                }
            }
            else -> {
                Hub.setTitle(this, catName(cat!!)); Hub.setBack(this) { open(null) }
                val mine = all.filter { it.level == level && it.cat == cat }
                val w = mine.filter { !it.sentence }; val s = mine.filter { it.sentence }
                if (s.isNotEmpty()) { out.add(Row.Head(tr("Sentences", "Cümleler"))); s.forEach { out.add(Row.Entry(it, false)) } }
                if (w.isNotEmpty()) { out.add(Row.Head(tr("Words", "Kelimeler"))); w.forEach { out.add(Row.Entry(it, false)) } }
            }
        }
        rows = out
        adapter.notifyDataSetChanged()
    }

    private fun toneless(i: Data.Item) = i.py.filter { it in 'a'..'z' }

    private inner class Rows : BaseAdapter() {
        override fun getCount() = rows.size
        override fun getItem(p: Int) = rows[p]
        override fun getItemId(p: Int) = p.toLong()
        override fun getViewTypeCount() = 4
        override fun getItemViewType(p: Int) = when (rows[p]) { is Row.Head -> 0; is Row.Cat -> 1; is Row.Entry -> 2; is Row.Note -> 3 }
        override fun isEnabled(p: Int) = false

        override fun getView(pos: Int, convert: View?, parent: ViewGroup): View {
            val a = this@LibraryActivity
            return when (val r = rows[pos]) {
                is Row.Head -> ((convert as? TextView) ?: a.heading("")).apply { text = app.plain.lang.PlainLang.upper(r.title) }
                is Row.Note -> ((convert as? TextView) ?: a.text("", 14f, C.LABEL, lines = 0).apply { setPadding(dp(20), dp(24), dp(20), dp(8)) }).apply { text = r.text }
                is Row.Cat -> {
                    val v = (convert as? LinearLayout) ?: a.row(
                        a.column(a.text("", 15.5f, C.TEXT), a.text("", 12.5f, C.LABEL)).apply { layoutParams = LinearLayout.LayoutParams(0, WRAP, 1f) },
                        a.text("›", 18f, C.FAINT),
                    ).apply { minimumHeight = dp(54); setPadding(dp(20), dp(8), dp(20), dp(8)); background = ripple(null, ColorDrawable(-1)) }
                    val col = v.getChildAt(0) as LinearLayout
                    (col.getChildAt(0) as TextView).text = catName(r.key)
                    val parts = ArrayList<String>()
                    if (r.sentences > 0) parts.add(tr("${r.sentences} sentences", "${r.sentences} cümle"))
                    if (r.words > 0) parts.add(tr("${r.words} words", "${r.words} kelime"))
                    (col.getChildAt(1) as TextView).text = parts.joinToString("  ·  ")
                    v.setOnClickListener { open(r.key) }
                    v
                }
                is Row.Entry -> {
                    val v = (convert as? LinearLayout) ?: a.row(
                        a.column(a.text("", 18f, C.TEXT, lines = 3), a.text("", 12.5f, C.DIM, lines = 2), a.text("", 13f, C.LABEL, lines = 2))
                            .apply { layoutParams = LinearLayout.LayoutParams(0, WRAP, 1f) },
                        a.icon(R.drawable.ic_volume, tr("Listen", "Dinle"), C.DIM) {},
                    ).apply { minimumHeight = dp(54); setPadding(dp(20), dp(8), dp(8), dp(8)); background = ripple(null, ColorDrawable(-1)) }
                    val col = v.getChildAt(0) as LinearLayout
                    val i = r.item
                    (col.getChildAt(0) as TextView).text = i.hanzi
                    (col.getChildAt(1) as TextView).text = i.pinyin
                    (col.getChildAt(2) as TextView).text = if (r.showLevel) Data.LEVELS[i.level - 1] + "  ·  " + i.en else i.en
                    v.setOnClickListener { Detail.show(a, i.tokens, i.en) }
                    (v.getChildAt(1) as ImageView).setOnClickListener { Speech.speak(i.hanzi, Prefs.slow(a)) }
                    v
                }
            }
        }
    }

    private fun menu() {
        val s = Sheet(this, C.ACCENT).header(tr("Library", "Kitaplık"), tr("Levels follow HSK 1-6. Each topic has everyday sentences and words; the last row of a level is its full word list.",
            "Seviyeler HSK 1-6'yı izler. Her konuda günlük cümleler ve kelimeler var; seviyenin son satırı tam kelime listesidir."))
        commonRows(s).show()
    }
}
