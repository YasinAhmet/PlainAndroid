package app.plain.download

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.View
import android.webkit.CookieManager
import android.webkit.WebResourceRequest
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.LinearLayout
import android.widget.TextView
import app.plain.lang.PlainLang
import app.plain.lang.tr
import org.json.JSONArray
import org.json.JSONObject

/**
 * 3.16: manual answer to YouTube's "Sign in to confirm you're not a bot".
 *
 * When every /player client gets the bot check, the app flags it ([pending]) and offers "Confirm": YouTube's own
 * page opens in [BotCheckActivity] (an unmodified WebView, anonymous — signing in is blocked there), the user does
 * whatever the page asks (Google's "unusual traffic" check, cookie consent, or just lets it load) and taps Done.
 * The page's anonymous visitor identity is then kept as a [Pass] and sent with later /player calls:
 *  - visitorData (ytcfg VISITOR_DATA) and ONLY the anonymous cookies in [ANON] (visitor id, Google's abuse
 *    exemption from a solved check, consent). Account cookies ([CookiePolicy.NAMES]) can never be kept here; the
 *    account rule ([AuthRule]) is unchanged.
 *  - sent only to www.youtube.com/youtubei/v1/player (no redirects followed), never to googlevideo or elsewhere.
 * A pass that meets the bot check again is dropped (stale) and the check is offered again. ⋮ → "Forget bot
 * confirmation" ([forget]) drops it by hand.
 */
object BotCheck {
    /** Anonymous cookies worth keeping from the confirmation page. Nothing that identifies an account. */
    val ANON = setOf(
        "VISITOR_INFO1_LIVE", "VISITOR_PRIVACY_METADATA", "YSC", "GOOGLE_ABUSE_EXEMPTION", "__Secure-ROLLOUT_TOKEN",
        "PREF", "SOCS", "CONSENT",
    )
    private const val KEY = "botPass"
    private const val KEY_PENDING = "botPending"
    private const val MAX_AGE = 30L * 24 * 3600 * 1000

    class Pass(val visitorData: String?, val cookies: List<Pair<String, String>>, val time: Long) {
        val cookieHeader: String? get() = cookies.takeIf { it.isNotEmpty() }?.joinToString("; ") { "${it.first}=${it.second}" }
        val empty get() = visitorData.isNullOrEmpty() && cookies.isEmpty()
        override fun toString() = "Pass(${cookies.size} cookies)" // never print values
    }

    fun keep(name: String, value: String) =
        name in ANON && name !in CookiePolicy.NAMES && value.isNotEmpty() && value.length < 4096 && ';' !in value

    /** The anonymous cookies of a CookieManager header ("a=1; b=2"). */
    fun parse(header: String?): List<Pair<String, String>> {
        if (header.isNullOrBlank()) return emptyList()
        val out = LinkedHashMap<String, String>()
        for (part in header.split(';')) {
            val eq = part.indexOf('=')
            if (eq <= 0) continue
            val n = part.substring(0, eq).trim()
            val v = part.substring(eq + 1).trim()
            if (keep(n, v)) out[n] = v
        }
        return out.map { it.key to it.value }
    }

    private val main by lazy { Handler(Looper.getMainLooper()) }
    private val listeners = LinkedHashSet<() -> Unit>()
    @Volatile private var cached: Pass? = null
    @Volatile private var loaded = false
    @Volatile private var pendingMem: Boolean? = null

    /** Bumped on every successful confirmation: screens compare it to retry what failed. */
    @Volatile var gen = 0
        private set

    /** The video the last bot check was met on (the confirmation page opens it). */
    @Volatile var lastVideo: String? = null
        private set

    private fun prefs() = try { Store.prefs } catch (_: Throwable) { null } // unit tests: no Store

    @Synchronized fun pass(): Pass? {
        if (!loaded) {
            loaded = true
            cached = try {
                prefs()?.getString(KEY, null)?.let { s ->
                    val o = JSONObject(s)
                    val a = o.optJSONArray("c") ?: JSONArray()
                    val c = (0 until a.length()).mapNotNull { i -> a.optJSONArray(i)?.let { it.optString(0) to it.optString(1) } }.filter { keep(it.first, it.second) }
                    Pass(o.optString("v").ifEmpty { null }, c, o.optLong("t"))
                }
            } catch (_: Exception) { null }
        }
        val p = cached ?: return null
        if (System.currentTimeMillis() - p.time > MAX_AGE) { drop(); return null }
        return p
    }

    @Synchronized fun save(p: Pass) {
        cached = p; loaded = true
        val a = JSONArray(); p.cookies.forEach { a.put(JSONArray().put(it.first).put(it.second)) }
        prefs()?.edit()?.putString(KEY, JSONObject().put("v", p.visitorData ?: "").put("c", a).put("t", p.time).toString())?.apply()
    }

    @Synchronized fun drop() {
        cached = null; loaded = true
        prefs()?.edit()?.remove(KEY)?.apply()
    }

    val pending: Boolean get() = pendingMem ?: (prefs()?.getBoolean(KEY_PENDING, false) ?: false).also { pendingMem = it }

    /** Every client met the bot check for [videoId] (background thread). */
    fun flag(videoId: String) {
        lastVideo = videoId
        if (pending) return
        setPending(true)
    }

    /** A /player answer worked: the check is gone. */
    fun cleared() { if (pending) setPending(false) }

    /** The user confirmed and YouTube answers again. */
    fun confirmed() {
        gen++
        setPending(false)
    }

    /** ⋮ → Forget: drop the pass (the next bot check offers confirmation again). */
    fun forget() { drop(); setPending(false) }

    private fun setPending(v: Boolean) {
        pendingMem = v
        prefs()?.edit()?.putBoolean(KEY_PENDING, v)?.apply()
        main.post { listeners.toList().forEach { it() } }
    }

    fun listen(l: () -> Unit) { main.post { listeners += l } }
    fun unlisten(l: () -> Unit) { main.post { listeners -= l } }

    fun open(ctx: Context, videoId: String? = lastVideo) {
        ctx.startActivity(Intent(ctx, BotCheckActivity::class.java).putExtra("v", videoId)
            .apply { if (ctx !is Activity) addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) })
    }

    /** A stored job error that was the bot check (either language). */
    fun isBotText(s: String?) = s != null && ("not a bot" in s || "bot olmadığınızı" in s)

    /** Short text for error lines that can be tapped to confirm. */
    val TAP get() = tr("Tap to confirm on YouTube's page", "YouTube sayfasında doğrulamak için dokunun")
}

/**
 * YouTube's page in Android's WebView as it comes (same hard rule as [SignInActivity]: no user-agent or header
 * changes, nothing hidden). Starts clean, blocks sign-in pages, and on Done keeps only [BotCheck.ANON] cookies and
 * the page's visitorData; then every WebView cookie, storage and cache is wiped. The only scripts are read-only
 * (ytcfg VISITOR_DATA and the page text).
 */
class BotCheckActivity : Activity() {
    private var web: WebView? = null
    private lateinit var statusV: TextView
    private lateinit var doneV: TextView
    private var videoId: String? = null
    private var visitor: String? = null
    private var busy = false
    private var finishing = false
    private var failedLoad = false

    private fun isYt(host: String) = host == "youtube.com" || host.endsWith(".youtube.com")
    private fun isGoogle(host: String) = host == "google.com" || host == "www.google.com" || host == "consent.google.com"

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        PlainLang.init(this)
        super.onCreate(savedInstanceState)
        Store.init(this)
        videoId = intent.getStringExtra("v")
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(C.BG) }
        root.setOnApplyWindowInsetsListener { v, ins ->
            @Suppress("DEPRECATION")
            v.setPadding(0, ins.systemWindowInsetTop, 0, ins.systemWindowInsetBottom); ins
        }
        val bar = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(dp(4), dp(4), dp(12), dp(4)) }
        bar.addView(icon(R.drawable.yt_ic_close, desc = tr("Cancel", "İptal")) { close() })
        statusV = text(tr("Loading YouTube's page… do what it asks, then tap Done", "YouTube sayfası yükleniyor… istediğini yapın, sonra Tamam'a dokunun"), 13f, C.DIM, lines = 3)
        bar.addView(statusV, lpL(0, WRAP, 1f))
        doneV = pill(tr("Done", "Tamam"), C.ACCENT, C.ACCENT) { done() }
        bar.addView(doneV)
        root.addView(bar, lpL(MATCH, WRAP))
        root.addView(View(this).apply { setBackgroundColor(C.LINE) }, lpL(MATCH, dp(1)))

        // start clean: anonymous, nothing left from a sign-in or an earlier check
        CookieManager.getInstance().removeAllCookies(null)
        WebStorage.getInstance().deleteAllData()

        val w = WebView(this)
        web = w
        w.settings.javaScriptEnabled = true // YouTube's page and Google's check need it
        w.settings.domStorageEnabled = true
        w.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val u = request.url
                if (u.scheme != "https") return true // no intents / other apps
                val host = u.host.orEmpty().lowercase()
                if (host == "accounts.google.com" || u.path.orEmpty().startsWith("/signin") || u.path.orEmpty().startsWith("/ServiceLogin")) {
                    say(tr("Signing in isn't used here: this confirmation stays anonymous.", "Burada oturum açılmaz: bu doğrulama anonim kalır."), true)
                    return true
                }
                return !(isYt(host) || isGoogle(host))
            }

            override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) {
                failedLoad = false
                if (!busy) say(tr("Loading…", "Yükleniyor…"))
            }

            override fun onPageFinished(view: WebView, url: String) { if (!failedLoad) inspect(view, url) }

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: android.webkit.WebResourceError) {
                if (!request.isForMainFrame) return
                failedLoad = true
                say(tr("Couldn't load YouTube's page (${error.description}). Check the connection, then close and try again.",
                    "YouTube sayfası yüklenemedi (${error.description}). Bağlantıyı kontrol edin, sonra kapatıp yeniden deneyin."), true)
            }
        }
        root.addView(w, lpL(MATCH, 0, 1f))
        setContentView(root)
        w.loadUrl(videoId?.let { "https://m.youtube.com/watch?v=$it" } ?: "https://m.youtube.com/")
    }

    private fun say(s: String, error: Boolean = false) {
        statusV.text = s
        statusV.setTextColor(if (error) C.RED else C.DIM)
    }

    /** Read-only look at the page: visitorData, and whether YouTube's own page shows the bot check too. */
    private fun inspect(view: WebView, url: String) {
        if (finishing || busy) return
        val u = Uri.parse(url)
        val host = u.host.orEmpty().lowercase()
        if (isGoogle(host) && u.path.orEmpty().startsWith("/sorry")) {
            say(tr("Complete Google's check on the page, then tap Done", "Sayfadaki Google kontrolünü tamamlayın, sonra Tamam'a dokunun"))
            return
        }
        if (!isYt(host)) return
        view.evaluateJavascript(READ) { r -> if (!finishing && !busy) read(r) }
    }

    private fun read(r: String?) {
        val o = try { JSONObject(JSONObject("{\"x\":$r}").getString("x")) } catch (_: Exception) { null } ?: return
        o.optString("v").ifEmpty { null }?.let { visitor = it }
        val t = o.optString("t").lowercase()
        if ("not a bot" in t || "confirm you" in t && "bot" in t) {
            say(tr("YouTube's own page asks to sign in too. Playing the video here, waiting a while or another network may help; then tap Done.",
                "YouTube'un kendi sayfası da oturum açmayı istiyor. Videoyu burada oynatmak, biraz beklemek veya başka bir ağ işe yarayabilir; sonra Tamam'a dokunun."), true)
        } else {
            say(tr("Page loaded. If it asks for anything, answer it; then tap Done.", "Sayfa yüklendi. Bir şey sorarsa yanıtlayın; sonra Tamam'a dokunun."))
        }
    }

    private fun done() {
        if (busy || finishing) return
        val w = web ?: return
        busy = true
        doneV.isEnabled = false
        say(tr("Checking with YouTube…", "YouTube ile kontrol ediliyor…"))
        w.evaluateJavascript(READ) { r ->
            read(r)
            val cm = CookieManager.getInstance()
            val cookies = LinkedHashMap<String, String>()
            for (site in listOf("https://www.youtube.com", "https://m.youtube.com")) BotCheck.parse(cm.getCookie(site)).forEach { cookies[it.first] = it.second }
            val pass = BotCheck.Pass(visitor, cookies.map { it.key to it.value }, System.currentTimeMillis())
            if (pass.empty) {
                busy = false; doneV.isEnabled = true
                say(tr("Nothing from YouTube yet — wait for the page to load, then tap Done.", "YouTube'dan henüz bir şey yok — sayfanın yüklenmesini bekleyin, sonra Tamam'a dokunun."), true)
                return@evaluateJavascript
            }
            BotCheck.save(pass)
            val id = videoId
            Thread {
                val err: Throwable? = if (id == null) null else try {
                    InnerTube.info(id, Net.network(this, Store.wifiOnly), order = Clients.ORDER); null
                } catch (e: Throwable) { e }
                runOnUiThread { checked(err) }
            }.start()
        }
    }

    private fun checked(e: Throwable?) {
        if (isDestroyed) return
        if (e is YtError && e.bot) {
            busy = false; doneV.isEnabled = true
            say(tr("YouTube still asks. Try playing the video on this page (or wait a few minutes), then tap Done again — or close.",
                "YouTube hâlâ soruyor. Videoyu bu sayfada oynatmayı deneyin (ya da birkaç dakika bekleyin), sonra yeniden Tamam'a dokunun — ya da kapatın."), true)
            return
        }
        if (e != null && e !is YtError) { // network: the pass is kept, try again
            busy = false; doneV.isEnabled = true
            say(tr("Couldn't check: ${e.message ?: e.javaClass.simpleName}. Tap Done to try again.", "Kontrol edilemedi: ${e.message ?: e.javaClass.simpleName}. Yeniden denemek için Tamam'a dokunun."), true)
            return
        }
        BotCheck.confirmed()
        toast(if (e == null) tr("Confirmed — retrying", "Doğrulandı — yeniden deneniyor")
            else tr("Confirmed. This video: ${e.message ?: e.javaClass.simpleName}", "Doğrulandı. Bu video: ${e.message ?: e.javaClass.simpleName}"))
        close()
    }

    private fun close() {
        finishing = true
        wipe()
        finish()
    }

    /** Everything the page stored goes: cookies (all sites), DOM storage, cache, history, form data. */
    private fun wipe() {
        web?.let { w -> w.stopLoading(); w.clearCache(true); w.clearHistory(); w.clearFormData() }
        CookieManager.getInstance().apply { removeAllCookies(null); flush() }
        WebStorage.getInstance().deleteAllData()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        val w = web
        if (w != null && w.canGoBack() && !finishing && !busy) w.goBack() else close()
    }

    override fun onDestroy() {
        if (!finishing) wipe()
        web?.let { (it.parent as? android.view.ViewGroup)?.removeView(it); it.destroy() }
        web = null
        super.onDestroy()
    }

    private companion object {
        // read-only: the page's visitorData and the start of its text
        const val READ = "JSON.stringify({v: (window.ytcfg && ytcfg.get && ytcfg.get('VISITOR_DATA')) || '', " +
            "t: ((document.body && document.body.innerText) || '').slice(0, 3000)})"
    }
}
