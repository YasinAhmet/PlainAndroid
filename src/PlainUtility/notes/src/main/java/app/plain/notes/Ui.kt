package app.plain.notes

import app.plain.theme.PlainTheme
import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Typeface
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.TextView
import kotlin.math.roundToInt

/** OLED palette (see the plain-design skill): black, thin outlines, three greys, one accent. */
object C {
    val BG get() = PlainTheme.tone(0xFF000000.toInt())
    val OUTLINE get() = PlainTheme.tone(0xFF222222.toInt())
    val OUTLINE_BTN get() = PlainTheme.tone(0xFF333333.toInt())
    val TEXT get() = PlainTheme.tone(0xFFE4E4E4.toInt())
    val DIM get() = PlainTheme.tone(0xFFA6A6A6.toInt())
    val LABEL get() = PlainTheme.tone(0xFF747474.toInt())
    val FAINT get() = PlainTheme.tone(0xFF484848.toInt())
    const val RED = 0xFFD46A6A.toInt()
    /** the recording dot and stop button */
    const val REC = 0xFFD84343.toInt()
    /** Plain Utility's violet (UtilityApp.ACCENT). */
    const val ACCENT = 0xFFA594F9.toInt()
}

fun Context.dp(v: Int) = (v * resources.displayMetrics.density).roundToInt()
fun Context.dpf(v: Int) = v * resources.displayMetrics.density

fun Context.text(t: CharSequence, sp: Float, color: Int = C.TEXT, lines: Int = 1, bold: Boolean = false) = TextView(this).apply {
    text = t
    setTextColor(color)
    setTextSize(TypedValue.COMPLEX_UNIT_SP, sp)
    if (bold) setTypeface(typeface, Typeface.BOLD)
    if (lines > 0) { maxLines = lines; ellipsize = TextUtils.TruncateAt.END }
    if (lines == 1) isSingleLine = true
}

/** Black with a 1 dp outline: cards, chips, buttons. Never a fill. */
fun Context.outline(radius: Float, stroke: Int = C.OUTLINE) = GradientDrawable().apply {
    setColor(C.BG); cornerRadius = radius; setStroke(dp(1).coerceAtLeast(1), stroke)
}

fun Context.ring(stroke: Int, width: Int = 1) = GradientDrawable().apply {
    shape = GradientDrawable.OVAL; setColor(C.BG); setStroke(dp(width).coerceAtLeast(1), stroke)
}

fun ripple(bg: Drawable?, mask: Drawable? = null) = RippleDrawable(ColorStateList.valueOf(0x33FFFFFF), bg, mask)

/** An outlined pill button (bold 14 sp); the screen's one primary action passes the accent as text and stroke. */
fun Context.pill(t: String, textColor: Int = C.TEXT, stroke: Int = C.OUTLINE_BTN, onClick: () -> Unit) =
    text(t, 14f, textColor, bold = true).apply {
        gravity = Gravity.CENTER
        minHeight = dp(44)
        setPadding(dp(16), 0, dp(16), 0)
        background = ripple(outline(dpf(22), stroke))
        setOnClickListener { onClick() }
    }

fun View.enable(on: Boolean) { isEnabled = on; alpha = if (on) 1f else 0.35f }

/** Prev / "2 / 5" / Next under a page of a long list. */
fun Context.pager(page: Int, pages: Int, go: (Int) -> Unit): View = android.widget.LinearLayout(this).apply {
    gravity = Gravity.CENTER
    setPadding(dp(16), dp(10), dp(16), dp(10))
    addView(pill(app.plain.lang.tr("‹ Prev", "‹ Önceki")) { go(page - 1) }.apply { enable(page > 0) })
    addView(text("${page + 1} / $pages", 13f, C.LABEL).apply { setPadding(dp(14), 0, dp(14), 0); fontFeatureSettings = "tnum" })
    addView(pill(app.plain.lang.tr("Next ›", "Sonraki ›")) { go(page + 1) }.apply { enable(page < pages - 1) })
}

/** How many pages [size] rows make at [per] a page (at least one). */
fun pageCount(size: Int, per: Int) = if (size <= 0) 1 else (size + per - 1) / per
