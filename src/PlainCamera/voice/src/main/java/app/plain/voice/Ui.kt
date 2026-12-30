package app.plain.voice

import app.plain.theme.PlainTheme
import android.content.Context
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.util.TypedValue
import android.view.Gravity
import android.widget.TextView
import kotlin.math.roundToInt

fun Context.dp(v: Int) = (v * resources.displayMetrics.density).roundToInt()

// OLED palette: black everywhere, thin outlines instead of grey fills, no pure white text
val BG get() = PlainTheme.tone(0xFF000000.toInt())
val TEXT get() = PlainTheme.tone(0xFFE4E4E4.toInt())
val TEXT2 get() = PlainTheme.tone(0xFFA6A6A6.toInt())
val LABEL get() = PlainTheme.tone(0xFF747474.toInt())
val LINE get() = PlainTheme.tone(0xFF222222.toInt())
val BTN_LINE get() = PlainTheme.tone(0xFF333333.toInt())
const val ACCENT = 0xFFE6B422.toInt()
const val REC = 0xFFD84343.toInt()

fun Context.label(t: String, sp: Float = 15f, color: Int = TEXT) = TextView(this).apply {
    text = t
    setTextColor(color)
    setTextSize(TypedValue.COMPLEX_UNIT_SP, sp)
    gravity = Gravity.CENTER
    setPadding(dp(14), dp(8), dp(14), dp(8))
}

fun Context.button(t: String, onClick: () -> Unit) = label(t, 15f).apply {
    background = outline(BTN_LINE, dp(20).toFloat(), dp(1))
    isSingleLine = true
    setOnClickListener { onClick() }
}

fun outline(stroke: Int, radius: Float, width: Int) = GradientDrawable().apply {
    setColor(BG); cornerRadius = radius; setStroke(width, stroke)
}

fun ring(stroke: Int, width: Int) = GradientDrawable().apply {
    shape = GradientDrawable.OVAL; setColor(BG); setStroke(width, stroke)
}
