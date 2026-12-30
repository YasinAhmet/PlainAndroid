package app.plain.media

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.text.format.DateUtils
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import app.localmusic.C
import app.localmusic.Library
import app.localmusic.MATCH
import app.localmusic.WRAP
import app.localmusic.confirm
import app.localmusic.dp
import app.localmusic.lpL
import app.localmusic.outline
import app.localmusic.pill
import app.localmusic.text
import app.localmusic.toast
import app.plain.lang.tr
import app.plain.ui.Sheet

/** Music > menu > Sync with the computer: connecting once with a code, then one button. */
class SyncActivity : Activity() {
    private lateinit var body: LinearLayout
    private val listener: () -> Unit = { show() }
    private var status: TextView? = null
    private var bar: ProgressBar? = null
    private var shape = ""
    private var asking = false

    override fun onCreate(s: Bundle?) {
        super.onCreate(s)
        SyncState.init(this)
        body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(12), dp(20), dp(24)) }
        val scroll = ScrollView(this).apply { setBackgroundColor(C.BG); clipToPadding = false; addView(body) }
        scroll.setOnApplyWindowInsetsListener { v, i ->
            val b = i.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime())
            v.setPadding(b.left, b.top, b.right, b.bottom)
            i
        }
        setContentView(scroll)
        val ask = buildList {
            if (!Library.hasPermission(this@SyncActivity)) add(Library.PERMISSION)
            if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) add(Manifest.permission.POST_NOTIFICATIONS)
        }
        if (s == null && ask.isNotEmpty()) requestPermissions(ask.toTypedArray(), 1)
    }

    override fun onStart() { super.onStart(); SyncState.listen(listener); show() }
    override fun onStop() { SyncState.unlisten(listener); super.onStop() }

    private fun add(v: View, top: Int = 0, w: Int = MATCH) = body.addView(v, lpL(w, WRAP).apply { topMargin = dp(top) })

    private fun show() {
        val pc = SyncState.pc
        val now = "${pc?.fp}|${SyncState.running}|${SyncState.last}|${SyncState.result}|$asking"
        if (now != shape) { shape = now; build(pc) }
        status?.text = SyncState.text
        bar?.apply { isIndeterminate = SyncState.progress < 0; progress = SyncState.progress.coerceAtLeast(0) }
    }

    private fun build(pc: SyncState.Pc?) {
        body.removeAllViews()
        status = null; bar = null
        add(text(tr("Sync with the computer", "Bilgisayarla eşitle"), 24f, bold = true, lines = 2))
        when {
            pc == null -> {
                add(text(tr("1. On the computer, open Plain Media → Phone and switch on “Sync with the phone”.\n2. Press “Connect a phone” there; a code appears.\n3. With the phone on the same Wi-Fi, press the button below.",
                    "1. Bilgisayarda Plain Media → Telefon sayfasını açın ve “Telefonla eşitle”yi etkinleştirin.\n2. Orada “Telefon bağla”ya basın; bir kod çıkar.\n3. Telefon aynı Wi-Fi ağındayken aşağıdaki düğmeye basın."), 15f, C.DIM, lines = 0).apply { setLineSpacing(0f, 1.25f) }, 14)
                if (asking) add(text(tr("Looking for the computer…", "Bilgisayar aranıyor…"), 15f, C.TEXT), 22)
                else {
                    add(pill(tr("Find the computer", "Bilgisayarı bul"), textColor = C.ACCENT, stroke = C.ACCENT) { find() }, 22, WRAP)
                    add(pill(tr("Type its address", "Adresini yaz")) { address() }, 12, WRAP)
                }
            }
            SyncState.running -> {
                add(text(pc.name, 15f, C.DIM), 4)
                bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
                    max = 100
                    progressTintList = android.content.res.ColorStateList.valueOf(C.ACCENT); indeterminateTintList = progressTintList
                }.also { add(it, 22) }
                status = text("", 15f, lines = 3).also { add(it, 8) }
                add(pill(tr("Stop", "Durdur")) { SyncService.cancel(this) }, 18, WRAP)
            }
            else -> {
                add(text(pc.name + if (SyncState.last > 0) tr(" · synced ", " · eşitlendi: ") + DateUtils.getRelativeTimeSpanString(SyncState.last) else "", 15f, C.DIM, lines = 2), 4)
                add(pill(tr("Sync now", "Şimdi eşitle"), textColor = C.ACCENT, stroke = C.ACCENT) { sync() }, 22, WRAP)
                if (SyncState.result.isNotEmpty()) add(text(SyncState.result, 15f, lines = 0).apply {
                    background = outline(dp(14).toFloat()); setPadding(dp(16), dp(14), dp(16), dp(14)); setTextIsSelectable(true)
                }, 18)
                add(pill(tr("Disconnect", "Bağlantıyı kaldır")) {
                    confirm(tr("Disconnect “${pc.name}”?", "“${pc.name}” bağlantısı kaldırılsın mı?"), tr("The songs stay on both sides.", "Şarkılar iki tarafta da kalır."), tr("Disconnect", "Kaldır")) { SyncState.connect(this, null) }
                }, 18, WRAP)
            }
        }
        add(text(tr("Songs only one side has are copied to the other, your own files included, as they are. The same song is not copied twice. Nothing is deleted: a song you delete on one side only comes back with the next sync.\n\nArtists and albums are then listed as YouTube Music names them, so a file of yours joins the album it belongs to. The files themselves are not changed.",
            "Yalnızca bir tarafta olan şarkılar öbürüne kopyalanır; kendi dosyalarınız da olduğu gibi. Aynı şarkı iki kez kopyalanmaz. Hiçbir şey silinmez: tek tarafta sildiğiniz şarkı sonraki eşitlemede geri gelir.\n\nArdından sanatçı ve albümler YouTube Music'teki adlarıyla listelenir; böylece kendi dosyanız ait olduğu albüme girer. Dosyaların kendisi değişmez."),
            13.5f, C.LABEL, lines = 0).apply { setLineSpacing(0f, 1.2f) }, 26)
    }

    private fun sync() {
        if (!Library.hasPermission(this)) { requestPermissions(arrayOf(Library.PERMISSION), 1); return }
        SyncService.start(this)
    }

    private fun find() {
        asking = true; show()
        val app = applicationContext
        Thread {
            val all = SyncNet.find(app)
            runOnUiThread {
                asking = false
                if (isDestroyed) return@runOnUiThread
                show()
                when (all.size) {
                    0 -> confirm(tr("No computer found", "Bilgisayar bulunamadı"), tr("Is Plain Media open on the computer, with “Sync with the phone” on, and is the phone on the same network? Some networks don't let devices look for each other; then type the address the computer shows under the code.",
                        "Bilgisayarda Plain Media açık, “Telefonla eşitle” etkin ve telefon aynı ağda mı? Bazı ağlarda cihazlar birbirini bulamaz; o zaman bilgisayarın kodun altında gösterdiği adresi yazın."), tr("Type the address", "Adresi yaz")) { address() }
                    1 -> code(all[0].host, all[0].port, all[0].name)
                    else -> Sheet(this, C.ACCENT).header(tr("Which computer?", "Hangi bilgisayar?")).apply { for (c in all) item(null, c.name, c.host) { code(c.host, c.port, c.name) } }.show()
                }
            }
        }.start()
    }

    private fun address(): Unit = ask(tr("The computer's address", "Bilgisayarın adresi"), "192.168.1.5", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI) { s ->
        val a = SyncWire.address(s)
        if (a == null) toast(tr("That is not an address", "Bu bir adres değil")) else code(a.first, a.second, a.first)
    }

    private fun code(host: String, port: Int, name: String): Unit = ask(tr("The code “$name” shows", "“$name” ekranındaki kod"), "ABCD-EFGH", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS) { s ->
        val c = SyncWire.code(s)
        if (c == null) { toast(tr("The code has 8 letters and digits", "Kod 8 harf ve rakamdan oluşur")); return@ask }
        val app = applicationContext
        toast(tr("Connecting…", "Bağlanıyor…"))
        Thread {
            var error = ""
            try {
                val open = SyncNet.opener(app)
                val cl = SyncWire.Client(host, port, null, open = open)
                val phone = android.provider.Settings.Global.getString(app.contentResolver, "device_name")?.ifBlank { null } ?: Build.MODEL
                val key = cl.pair(c, phone)
                SyncState.connect(app, SyncState.Pc(cl.hello().ifEmpty { name }, host, port, cl.seen, key))
            } catch (e: SyncWire.Refused) {
                error = if (e.code == 403) tr("Wrong or expired code. Make a new one on the computer if it is gone there.", "Kod yanlış ya da süresi dolmuş. Bilgisayarda kaybolduysa yenisini alın.") else e.message ?: "?"
            } catch (e: Exception) { error = tr("No connection: ", "Bağlanılamadı: ") + (e.message ?: e.javaClass.simpleName) }
            runOnUiThread { if (!isDestroyed) { if (error.isEmpty()) sync() else confirm(tr("Not connected", "Bağlanmadı"), error, tr("Try again", "Yeniden dene")) { code(host, port, name) } } }
        }.start()
    }

    private fun ask(title: String, hint: String, type: Int, cb: (String) -> Unit) {
        val et = EditText(this).apply { this.hint = hint; inputType = type; setSingleLine(); setTextColor(C.TEXT); setHintTextColor(C.FAINT); gravity = Gravity.START }
        val box = LinearLayout(this).apply { setPadding(dp(20), dp(8), dp(20), 0); addView(et, lpL(MATCH, WRAP)) }
        android.app.AlertDialog.Builder(this).setTitle(title).setView(box)
            .setPositiveButton(tr("OK", "Tamam")) { _, _ -> cb(et.text.toString()) }.setNegativeButton(tr("Cancel", "İptal"), null).show()
        et.requestFocus()
    }
}
