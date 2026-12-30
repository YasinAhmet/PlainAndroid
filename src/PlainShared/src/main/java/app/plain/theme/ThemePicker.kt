package app.plain.theme

import android.app.Activity
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.TextView
import app.plain.lang.tr
import app.plain.ui.Sheet

/** Plain Manager's theme choice, and handing it to the other Plain apps. */
object ThemePicker {
    private val APPS = listOf("app.plain.home", "app.plain.download", "app.plain.maps", "app.plain.camera", "app.plain.utility", "app.plain.chinese")

    /** The themes as a sheet, each with what it costs. */
    fun show(a: Activity, accent: Int) {
        val mah = ThemeCost.capacityMah(a)
        val s = Sheet(a, accent).header(tr("Theme", "Tema"), tr("For every Plain app. Black uses the least battery.", "Bütün Plain uygulamaları için. En az pili siyah harcar."))
        for (row in PlainTheme.all.chunked(4)) s.view(LinearLayout(a).apply {
            setPadding(px(a, 12), px(a, 10), px(a, 12), px(a, 2))
            for (p in row) addView(swatch(a, p, accent, tr("+${ThemeCost.format(ThemeCost.perHour(a, p, mah, 1.0))} %/h", "+%${ThemeCost.format(ThemeCost.perHour(a, p, mah, 1.0))}/sa")) { s.dismiss(); choose(a, p) },
                LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        })
        s.note(tr("Extra battery per hour with an app open, against black, at full brightness; less when the screen is dimmer. An estimate for OLED screens; the camera's viewfinder, photos and videos stay on black.",
            "Uygulama açıkken saatte harcanan fazladan pil; siyaha göre, tam parlaklıkta; ekran kısıldıkça azalır. OLED ekranlar için tahmindir. Kamera vizörü, fotoğraf ve videolar siyah kalır."))
        s.show()
    }

    fun choose(a: Activity, p: PlainTheme.Palette) {
        if (p.id == PlainTheme.now.id) return
        PlainTheme.set(a, p.id) // redraws this screen
        push(a.applicationContext)
    }

    /** One theme: its background with a line of its text on it. */
    private fun swatch(a: Activity, p: PlainTheme.Palette, accent: Int, cost: String, onTap: () -> Unit): View = LinearLayout(a).apply {
        val on = p.id == PlainTheme.now.id
        orientation = LinearLayout.VERTICAL
        gravity = Gravity.CENTER_HORIZONTAL
        setPadding(px(a, 4), px(a, 4), px(a, 4), px(a, 8))
        background = RippleDrawable(ColorStateList.valueOf(0x22FFFFFF), null, GradientDrawable().apply { setColor(-1); cornerRadius = px(a, 14).toFloat() })
        fun line(s: String, sp: Float, color: Int, bold: Boolean = false) = TextView(a).apply { text = s; textSize = sp; setTextColor(color); gravity = Gravity.CENTER; isSingleLine = true; if (bold) setTypeface(typeface, Typeface.BOLD) }
        addView(line("Aa", 18f, p.text, true).apply {
            background = GradientDrawable().apply {
                setColor(p.bg); cornerRadius = px(a, 14).toFloat()
                setStroke(px(a, if (on) 2 else 1), if (on) accent else PlainTheme.tone(0xFF484848.toInt()))
            }
        }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, px(a, 56)))
        addView(line(p.label, 12.5f, if (on) accent else Sheet.TEXT, on).apply { setPadding(0, px(a, 6), 0, 0) })
        addView(line(cost, 11f, Sheet.LABEL))
        contentDescription = "${p.label}, $cost"
        isSelected = on
        setOnClickListener { onTap() }
    }

    private fun px(a: Activity, v: Int) = (v * a.resources.displayMetrics.density + 0.5f).toInt()

    /**
     * Hands the theme to every installed Plain app that doesn't have it yet. An app confirms; one that is too old to know
     * themes doesn't, and is asked again the next time. Remembered by install time: a newly installed app starts black.
     */
    fun push(ctx: Context) {
        val app = ctx.applicationContext
        val prefs = app.getSharedPreferences("theme_push", Context.MODE_PRIVATE)
        val id = PlainTheme.now.id
        val dev = if (app.packageName.endsWith(".dev")) ".dev" else ""
        for (pkg in APPS.map { it + dev }) {
            val born = try { app.packageManager.getPackageInfo(pkg, 0).firstInstallTime } catch (_: PackageManager.NameNotFoundException) { continue }
            val want = "$id|$born"
            val had = prefs.getString(pkg, null)
            if (had == want || id == PlainTheme.all[0].id && had?.endsWith("|$born") != true) continue // black already
            val i = Intent(PlainTheme.ACTION).setClassName(pkg, ThemeReceiver::class.java.name).putExtra(PlainTheme.EXTRA_ID, id)
                .addFlags(Intent.FLAG_INCLUDE_STOPPED_PACKAGES or Intent.FLAG_RECEIVER_FOREGROUND)
            app.sendOrderedBroadcast(i, null, object : BroadcastReceiver() {
                override fun onReceive(c: Context, i: Intent) { if (resultCode == Activity.RESULT_OK) prefs.edit().putString(pkg, want).apply() }
            }, null, Activity.RESULT_CANCELED, null, null)
        }
    }
}
