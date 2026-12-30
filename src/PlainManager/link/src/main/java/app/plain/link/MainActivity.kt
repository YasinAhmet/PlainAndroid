package app.plain.link

import android.app.Activity
import android.content.Intent
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.provider.Settings
import android.text.format.DateUtils
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import app.plain.hub.Hub
import app.plain.lang.PlainLang
import app.plain.lang.tr
import app.plain.theme.PlainTheme
import kotlin.concurrent.thread

/** The computer: is it connected, keep the connection on, and how to pair it the first time. */
class MainActivity : Activity() {
    private lateinit var body: LinearLayout
    private var busy = false
    private val dp by lazy { resources.displayMetrics.density }
    private fun px(v: Int) = (v * dp).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        PlainLang.init(this)
        super.onCreate(savedInstanceState)
        body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(px(12), px(8), px(12), px(16)) }
        setContentView(Hub.wrap(this, "link", ScrollView(this).apply { addView(body); isVerticalScrollBarEnabled = false; fitsSystemWindows = true }))
        Hub.bar(this)?.apply {
            addView(View(this@MainActivity), LinearLayout.LayoutParams(0, 1, 1f))
            addView(pill(tr("Connect now", "Şimdi bağlan"), true) { connect(true) }, LinearLayout.LayoutParams(WRAP_CONTENT, px(40)).apply { marginEnd = px(4) })
        }
    }

    override fun onResume() { super.onResume(); render(); connect(false) }

    private fun connect(say: Boolean) {
        if (busy) return
        busy = true
        thread {
            val s = try { Link.ensure(applicationContext) } catch (_: Exception) { Link.State.FAILED }
            runOnUiThread {
                busy = false
                if (isDestroyed) return@runOnUiThread
                render()
                if (say) Toast.makeText(this, text(s), Toast.LENGTH_LONG).show()
            }
        }
    }

    private fun text(s: Link.State) = when (s) {
        Link.State.ON, Link.State.TURNED_ON -> tr("Wireless debugging is on: the computer can connect.", "Kablosuz hata ayıklama açık: bilgisayar bağlanabilir.")
        Link.State.OFF -> tr("\"Keep it on\" is off.", "\"Açık tut\" kapalı.")
        Link.State.NOT_PAIRED -> tr("No computer yet: pair it first.", "Henüz bilgisayar yok: önce eşleştir.")
        Link.State.NO_GRANT -> tr("The computer hasn't given the permission yet; it does when it connects.", "Bilgisayar izni henüz vermedi; bağlanınca verir.")
        Link.State.NO_WIFI -> tr("Wi-Fi is off.", "Wi-Fi kapalı.")
        Link.State.AWAY -> tr("The computer isn't reachable on this Wi-Fi.", "Bilgisayara bu Wi-Fi'dan ulaşılamıyor.")
        Link.State.FAILED -> tr("Android refused to turn it on.", "Android açmaya izin vermedi.")
    }

    private fun render() {
        body.removeAllViews()
        val on = Link.wireless(this); val pc = Link.pcName(this); val seen = Link.seenAt(this)
        card(if (pc == null) tr("No computer paired", "Eşleşmiş bilgisayar yok") else pc,
            (if (on) tr("Wireless debugging is on", "Kablosuz hata ayıklama açık") else tr("Wireless debugging is off", "Kablosuz hata ayıklama kapalı")) +
                (if (seen > 0) "\n" + tr("Last connected ", "Son bağlantı: ") + DateUtils.getRelativeTimeSpanString(seen, System.currentTimeMillis(), DateUtils.MINUTE_IN_MILLIS) else ""),
            if (on) GREEN else GREY)
        if (pc != null) {
            val keep = Link.keep(this)
            card(tr("Keep it on at home", "Evde açık tut"),
                tr("Turns wireless debugging back on after a restart, only on your home Wi-Fi and while the computer is on.",
                    "Yeniden başlatınca kablosuz hata ayıklamayı geri açar; yalnızca ev Wi-Fi'ında ve bilgisayar açıkken.") +
                    if (keep && !Link.granted(this)) "\n" + text(Link.State.NO_GRANT) else "", null,
                pill(if (keep) tr("On", "Açık") else tr("Off", "Kapalı"), keep) { Link.setKeep(this, !keep); render(); connect(false) })
            card(tr("Disconnect", "Bağlantıyı kes"), tr("Turns wireless debugging off and leaves it off.", "Kablosuz hata ayıklamayı kapatır ve kapalı bırakır."), null,
                pill(tr("Turn off", "Kapat"), false) { Link.setKeep(this, false); Link.setWireless(this, false); render() })
            card(tr("Forget the computer", "Bilgisayarı unut"),
                tr("To end the pairing too: Wireless debugging → Paired devices.", "Eşleşmeyi de silmek için: Kablosuz hata ayıklama → Eşlenen cihazlar."), null,
                pill(tr("Forget", "Unut"), false) { Link.setWireless(this, false); Link.forget(this); render() })
        }
        card(tr("Pairing", "Eşleştirme"),
            tr("1. Open Developer options → Wireless debugging: turn it on and always allow this network.\n2. Tap \"Pair device with pairing code\".\n3. On the computer: Kontrol Merkezi → Telefonu eşleştir.",
                "1. Geliştirici seçenekleri → Kablosuz hata ayıklama'yı aç, bu ağa her zaman izin ver.\n2. \"Cihazı eşleme koduyla eşle\"ye dokun.\n3. Bilgisayarda: Kontrol Merkezi → Telefonu eşleştir."), null,
            pill(tr("Open", "Aç"), false) {
                try { startActivity(Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS)) }
                catch (_: Exception) { Toast.makeText(this, tr("Turn on Developer options first (About phone → tap Build number 7 times).", "Önce geliştirici seçeneklerini aç (Telefon hakkında → Yapı numarasına 7 kez dokun)."), Toast.LENGTH_LONG).show() }
            })
    }

    private fun card(title: String, sub: String, dot: Int?, end: View? = null) {
        val row = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(px(14), px(12), px(12), px(12)); background = GradientDrawable().apply { setColor(PlainTheme.tone(0xFF1A1A1A.toInt())); cornerRadius = 14 * dp } }
        if (dot != null) row.addView(View(this).apply { background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(dot) } }, LinearLayout.LayoutParams(px(10), px(10)).apply { marginEnd = px(12) })
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(TextView(this).apply { text = title; textSize = 16f; setTypeface(typeface, Typeface.BOLD); setTextColor(PlainTheme.tone(0xFFF2F2F2.toInt())) })
        col.addView(TextView(this).apply { text = sub; textSize = 13.5f; setTextColor(PlainTheme.tone(0xFFB0B0B0.toInt())); setLineSpacing(0f, 1.12f); setPadding(0, px(3), 0, 0) })
        row.addView(col, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        if (end != null) row.addView(end, LinearLayout.LayoutParams(WRAP_CONTENT, px(40)).apply { marginStart = px(10) })
        body.addView(row, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { bottomMargin = px(8) })
    }

    private fun pill(t: String, strong: Boolean, go: () -> Unit) = TextView(this).apply {
        text = t; textSize = 14f; gravity = Gravity.CENTER; isSingleLine = true; setPadding(px(16), 0, px(16), 0); minWidth = px(64)
        setTextColor(if (strong) 0xFF1A1206.toInt() else PlainTheme.tone(0xFFE8E8E8.toInt())); if (strong) setTypeface(typeface, Typeface.BOLD)
        background = GradientDrawable().apply { setColor(if (strong) 0xFFE8A447.toInt() else PlainTheme.tone(0xFF2C2C2C.toInt())); cornerRadius = 20 * dp }
        isClickable = true; isFocusable = true; setOnClickListener { go() }
    }

    private companion object { const val GREEN = 0xFF4CC38A.toInt(); val GREY get() = PlainTheme.tone(0xFF6B6B6B.toInt()) }
}
