package app.plain.chinese

import app.plain.theme.PlainTheme
import android.app.Activity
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
import android.view.ViewGroup
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import app.plain.lang.PlainLang
import kotlin.math.max
import kotlin.math.roundToInt

/** OLED palette (see the plain-design skill): black, thin outlines, three greys, one accent. */
object C {
    val BG get() = PlainTheme.tone(0xFF000000.toInt())
    val DIVIDER get() = PlainTheme.tone(0xFF1A1A1A.toInt())
    val OUTLINE get() = PlainTheme.tone(0xFF222222.toInt())
    val OUTLINE_BTN get() = PlainTheme.tone(0xFF333333.toInt())
    val TEXT get() = PlainTheme.tone(0xFFE4E4E4.toInt())
    val DIM get() = PlainTheme.tone(0xFFA6A6A6.toInt())
    val LABEL get() = PlainTheme.tone(0xFF747474.toInt())
    val FAINT get() = PlainTheme.tone(0xFF484848.toInt())
    const val RED = 0xFFD46A6A.toInt()
    const val GREEN = 0xFF6CBF6C.toInt()
    const val REC = 0xFFD84343.toInt()
    /** Plain Chinese's porcelain blue (ChineseApp.ACCENT). */
    const val ACCENT = 0xFF7DB4F0.toInt()
}

const val MATCH = ViewGroup.LayoutParams.MATCH_PARENT
const val WRAP = ViewGroup.LayoutParams.WRAP_CONTENT

fun Context.dp(v: Int) = (v * resources.displayMetrics.density).roundToInt()
fun Context.dpf(v: Float) = v * resources.displayMetrics.density

fun Context.text(t: CharSequence, sp: Float, color: Int = C.TEXT, lines: Int = 1, bold: Boolean = false) = TextView(this).apply {
    text = t
    setTextColor(color)
    setTextSize(TypedValue.COMPLEX_UNIT_SP, sp)
    if (bold) setTypeface(typeface, Typeface.BOLD)
    if (lines > 0) { maxLines = lines; ellipsize = TextUtils.TruncateAt.END }
    if (lines == 1) isSingleLine = true
}

/** A 12 sp caps section heading. */
fun Context.heading(t: String) = text(PlainLang.upper(t), 12f, C.LABEL, bold = true).apply {
    letterSpacing = 0.08f
    setPadding(dp(20), dp(18), dp(20), dp(6))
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
        minHeight = dp(40)
        minWidth = dp(44)
        setPadding(dp(16), 0, dp(16), 0)
        background = ripple(outline(dpf(20f), stroke))
        setOnClickListener { onClick() }
    }

/** A pill that is one of several choices: the chosen one has the accent outline and text. */
fun TextView.choose(on: Boolean) {
    setTextColor(if (on) C.ACCENT else C.DIM)
    background = ripple(context.outline(context.dpf(20f), if (on) C.ACCENT else C.OUTLINE_BTN))
}

/** A 44 dp icon button. */
fun Context.icon(res: Int, desc: String, tint: Int = C.TEXT, onClick: () -> Unit) = ImageView(this).apply {
    setImageResource(res)
    imageTintList = ColorStateList.valueOf(tint)
    contentDescription = desc
    val p = dp(10)
    setPadding(p, p, p, p)
    background = ripple(null, GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(-1) })
    layoutParams = LinearLayout.LayoutParams(dp(44), dp(44))
    setOnClickListener { onClick() }
}

fun ImageView.tint(c: Int) { imageTintList = ColorStateList.valueOf(c) }

fun Context.row(vararg views: View) = LinearLayout(this).apply {
    orientation = LinearLayout.HORIZONTAL
    gravity = Gravity.CENTER_VERTICAL
    views.forEach { addView(it) }
}

fun Context.column(vararg views: View) = LinearLayout(this).apply {
    orientation = LinearLayout.VERTICAL
    views.forEach { addView(it) }
}

fun View.pad(l: Int, t: Int, r: Int, b: Int): View { val c = context; setPadding(c.dp(l), c.dp(t), c.dp(r), c.dp(b)); return this }

fun Activity.toast(s: String) = android.widget.Toast.makeText(this, s, android.widget.Toast.LENGTH_SHORT).show()

/** Lays children out left to right and wraps to a new line when the row is full (chips, syllable columns). */
class Flow(c: Context, private val gapX: Int, private val gapY: Int) : ViewGroup(c) {
    override fun onMeasure(wSpec: Int, hSpec: Int) {
        val maxW = MeasureSpec.getSize(wSpec) - paddingLeft - paddingRight
        var x = 0; var y = 0; var rowH = 0; var widest = 0
        for (i in 0 until childCount) {
            val v = getChildAt(i)
            if (v.visibility == GONE) continue
            v.measure(MeasureSpec.makeMeasureSpec(maxW, MeasureSpec.AT_MOST), MeasureSpec.makeMeasureSpec(0, MeasureSpec.UNSPECIFIED))
            if (x > 0 && x + v.measuredWidth > maxW) { x = 0; y += rowH + gapY; rowH = 0 }
            x += v.measuredWidth + gapX
            rowH = max(rowH, v.measuredHeight)
            widest = max(widest, x - gapX)
        }
        val w = if (MeasureSpec.getMode(wSpec) == MeasureSpec.EXACTLY) MeasureSpec.getSize(wSpec) else widest + paddingLeft + paddingRight
        setMeasuredDimension(w, y + rowH + paddingTop + paddingBottom)
    }

    override fun onLayout(changed: Boolean, l: Int, t: Int, r: Int, b: Int) {
        val maxW = r - l - paddingLeft - paddingRight
        var x = 0; var y = 0; var rowH = 0
        for (i in 0 until childCount) {
            val v = getChildAt(i)
            if (v.visibility == GONE) continue
            if (x > 0 && x + v.measuredWidth > maxW) { x = 0; y += rowH + gapY; rowH = 0 }
            v.layout(paddingLeft + x, paddingTop + y, paddingLeft + x + v.measuredWidth, paddingTop + y + v.measuredHeight)
            x += v.measuredWidth + gapX
            rowH = max(rowH, v.measuredHeight)
        }
    }
}

/** Display names of the library's categories. */
fun catName(key: String): String = when (key) {
    "greet" -> tr("Greetings & basics", "Selamlaşma ve temel")
    "people" -> tr("People & family", "İnsanlar ve aile")
    "time" -> tr("Numbers & time", "Sayılar ve zaman")
    "food" -> tr("Food & drink", "Yiyecek ve içecek")
    "shop" -> tr("Shopping & money", "Alışveriş ve para")
    "move" -> tr("Getting around", "Ulaşım ve yön")
    "home" -> tr("Home & routine", "Ev ve günlük hayat")
    "health" -> tr("Health & body", "Sağlık ve vücut")
    "work" -> tr("Work & study", "İş ve okul")
    "feel" -> tr("Feelings & opinions", "Duygular ve görüşler")
    "travel" -> tr("Travel & weather", "Seyahat ve hava")
    "social" -> tr("Social life & culture", "Sosyal hayat ve kültür")
    "hsk" -> tr("All words of this level", "Bu seviyenin tüm kelimeleri")
    else -> key
}

fun tr(en: String, tr: String): String = app.plain.lang.tr(en, tr)
