package app.plain.theme

import android.app.Activity
import android.app.Application
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import app.plain.lang.tr
import app.plain.shared.R
import java.io.File
import java.util.WeakHashMap

/**
 * The background colour of every Plain app. Black is the default on purpose: an OLED screen draws nothing there. The others
 * are dark too, and cost little (Plain Manager's Battery tab says how much). Chosen in Plain Manager, which tells the other
 * apps ([ThemeReceiver]); each app keeps its own copy in files/hub/theme, a plain file because some apps have several processes.
 *
 * Every grey in the apps was chosen on black. [tone] keeps its place between background and text on any other theme, so
 * nothing else has to know the themes; on black it returns the colour as it is. XML gets the same colours as ?attr/plainBg and
 * ?attr/plainLine from a style laid over the Activity's theme.
 *
 * Plain Home (not merged) carries a copy of this file and of res/values/plain_theme.xml (only the R import differs).
 */
object PlainTheme {
    class Palette(val id: String, private val en: String, private val trName: String, val bg: Int, val text: Int, internal val style: Int) {
        val label: String get() = tr(en, trName)
    }

    /** A screen in the middle of something that a redraw would end: it keeps its colours until it is opened again. */
    interface Busy { val busyNow: Boolean }

    const val ACTION = "app.plain.action.THEME"
    const val EXTRA_ID = "id"
    private const val TEXT = 0xE4 // the text colour on black: what the greys are measured against

    val all: List<Palette> = listOf(
        Palette("black", "Black", "Siyah", 0xFF000000.toInt(), 0xFFE4E4E4.toInt(), R.style.PlainTheme_Black),
        Palette("charcoal", "Charcoal", "Kömür", 0xFF121212.toInt(), 0xFFE4E4E4.toInt(), R.style.PlainTheme_Charcoal),
        Palette("grey", "Grey", "Gri", 0xFF1E1E20.toInt(), 0xFFE8E8EA.toInt(), R.style.PlainTheme_Grey),
        Palette("slate", "Slate", "Arduvaz", 0xFF1A2128.toInt(), 0xFFE2E9EF.toInt(), R.style.PlainTheme_Slate),
        Palette("night", "Night blue", "Gece mavisi", 0xFF0E1830.toInt(), 0xFFE0E8F6.toInt(), R.style.PlainTheme_Night),
        Palette("forest", "Forest", "Orman", 0xFF11211A.toInt(), 0xFFE1ECE5.toInt(), R.style.PlainTheme_Forest),
        Palette("coffee", "Coffee", "Kahve", 0xFF231A15.toInt(), 0xFFF0E7DE.toInt(), R.style.PlainTheme_Coffee),
        Palette("plum", "Plum", "Mürdüm", 0xFF20172A.toInt(), 0xFFECE4F3.toInt(), R.style.PlainTheme_Plum),
    )

    @Volatile var now: Palette = all[0]
        private set

    fun of(id: String?): Palette? = all.firstOrNull { it.id == id }

    /** [c], a colour chosen on black, on the current theme. Its transparency stays. */
    fun tone(c: Int): Int = tone(c, now)

    fun tone(c: Int, p: Palette): Int {
        fun ch(shift: Int): Int {
            val v = c ushr shift and 0xFF
            val b = p.bg ushr shift and 0xFF
            val t = p.text ushr shift and 0xFF
            return (b + ((t - b) * v + TEXT / 2) / TEXT).coerceIn(0, 255)
        }
        return (c and 0xFF000000.toInt()) or (ch(16) shl 16) or (ch(8) shl 8) or ch(0)
    }

    // ------------------------------------------------------------------ state

    private val applied = WeakHashMap<Activity, String>() // main thread only
    private val resumed = WeakHashMap<Activity, Boolean>()
    private val main by lazy { Handler(Looper.getMainLooper()) } // (unit tests have none)
    private var keep: Set<String> = emptySet()

    private fun file(ctx: Context) = File(File(ctx.filesDir, "hub").apply { mkdirs() }, "theme")

    private fun refresh(ctx: Context) { now = of(try { file(ctx).readText().trim() } catch (_: Exception) { null }) ?: all[0] }

    /** Takes theme [id] for this app and redraws what is on screen. Any thread. */
    fun set(ctx: Context, id: String) {
        val p = of(id) ?: return
        try {
            val f = file(ctx)
            val tmp = File(f.path + ".tmp")
            tmp.writeText(p.id)
            if (!tmp.renameTo(f)) f.writeText(p.id)
        } catch (_: Exception) {}
        now = p
        main.post { resumed.keys.toList().forEach { redraw(it) } }
    }

    /** Call in Application.onCreate, in every process. [keepBlack]: class names of screens that stay black (a viewfinder, a photo). */
    fun setup(app: Application, keepBlack: Set<String> = emptySet()) {
        keep = keepBlack
        refresh(app)
        app.registerActivityLifecycleCallbacks(object : Application.ActivityLifecycleCallbacks {
            override fun onActivityPreCreated(a: Activity, s: Bundle?) = dress(a)
            override fun onActivityCreated(a: Activity, s: Bundle?) { if (Build.VERSION.SDK_INT < 29) dress(a) } // still before setContentView
            override fun onActivityResumed(a: Activity) { resumed[a] = true; refresh(a); redraw(a) }
            override fun onActivityPaused(a: Activity) { resumed.remove(a) }
            override fun onActivityStarted(a: Activity) {}
            override fun onActivityStopped(a: Activity) {}
            override fun onActivitySaveInstanceState(a: Activity, s: Bundle) {}
            override fun onActivityDestroyed(a: Activity) { applied.remove(a) }
        })
    }

    private fun dress(a: Activity) {
        refresh(a)
        applied[a] = now.id
        if (a.javaClass.name !in keep) a.theme.applyStyle(now.style, true)
    }

    private fun redraw(a: Activity) {
        val was = applied[a] ?: return
        if (was == now.id || (a as? Busy)?.busyNow == true) return
        main.post { if (applied[a] == was && was != now.id && !a.isFinishing && !a.isDestroyed) a.recreate() }
    }
}

/**
 * Plain Manager's choice arrives here. Open to other apps, since the Plain apps share no permission; the worst another app
 * can do is pick one of the themes above.
 */
class ThemeReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, i: Intent) {
        val id = i.getStringExtra(PlainTheme.EXTRA_ID)
        if (i.action != PlainTheme.ACTION || PlainTheme.of(id) == null) return
        PlainTheme.set(ctx, id!!)
        if (isOrderedBroadcast) resultCode = Activity.RESULT_OK
    }
}
