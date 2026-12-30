package app.plain.theme

import android.content.Context
import android.content.res.Resources
import android.os.BatteryManager
import android.provider.Settings
import java.util.Locale
import kotlin.math.pow
import kotlin.math.sqrt

/**
 * Roughly what a theme's background costs on an OLED screen, against black, which costs nothing there. A pixel's power goes with
 * the light it gives: the colour's linear light times the brightness. An all-white 6.5" screen at full brightness takes about
 * 2 W more than a black one (published measurements of such phones lie between 1.5 and 2.5 W), and blue is the dearest channel.
 * An estimate, not a measurement; an LCD's backlight burns the same whatever the colour.
 */
object ThemeCost {
    private const val WHITE_WATTS = 2.0
    private const val INCHES = 6.5
    private const val BACKGROUND = 0.9 // of the screen; the rest is text, icons and covers, much the same on every theme
    private const val RED = 0.28
    private const val GREEN = 0.27
    private const val BLUE = 0.45
    private const val VOLTS = 3.85

    /** How much light a colour channel gives, 0..1. */
    private fun light(v: Int): Double = (v / 255.0).let { if (it <= 0.04045) it / 12.92 else ((it + 0.055) / 1.055).pow(2.4) }

    /** Extra watts of background [color] at [brightness] 0..1 on a screen of [inches]. */
    fun watts(color: Int, brightness: Double, inches: Double = INCHES): Double =
        WHITE_WATTS * (inches / INCHES).pow(2) * brightness.coerceIn(0.0, 1.0) * BACKGROUND *
            (RED * light(color ushr 16 and 0xFF) + GREEN * light(color ushr 8 and 0xFF) + BLUE * light(color and 0xFF))

    /** [watts] for an hour as a share (in %) of a battery of [mah]. */
    fun percentPerHour(watts: Double, mah: Double): Double = if (mah > 0) 100 * watts / (mah / 1000 * VOLTS) else 0.0

    /** "0", "0.004", "0.05", "0.12", "4.1": two digits that say something. */
    fun format(p: Double): String = when {
        p <= 0 -> "0"
        p < 0.001 -> "<0.001"
        p < 0.0095 -> "%.3f".format(Locale.US, p)
        p < 0.995 -> "%.2f".format(Locale.US, p)
        else -> "%.1f".format(Locale.US, p)
    }

    // ------------------------------------------------------------------ this phone

    /** The screen's brightness now, 0..1. The setting is linear in light; some makers count further than 255. */
    fun brightness(ctx: Context): Double {
        val v = try { Settings.System.getInt(ctx.contentResolver, Settings.System.SCREEN_BRIGHTNESS) } catch (_: Exception) { return 0.4 }
        val max = try { Resources.getSystem().run { getInteger(getIdentifier("config_screenBrightnessSettingMaximum", "integer", "android")) } } catch (_: Exception) { 255 }
        return (v.toDouble() / maxOf(max, 255)).coerceIn(0.0, 1.0)
    }

    fun inches(ctx: Context): Double {
        val m = ctx.resources.displayMetrics
        val d = try { sqrt((m.widthPixels / m.xdpi).toDouble().pow(2) + (m.heightPixels / m.ydpi).toDouble().pow(2)) } catch (_: Exception) { INCHES }
        return if (d in 4.0..14.0) d else INCHES
    }

    /** What a full battery holds, from the charge counter and the level; 4500 mAh when the phone doesn't say. */
    fun capacityMah(ctx: Context): Double {
        val bm = ctx.getSystemService(BatteryManager::class.java) ?: return 4500.0
        val level = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
        val uah = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CHARGE_COUNTER)
        return if (level in 20..100 && uah > 0) (uah / 10.0 / level).takeIf { it in 500.0..30_000.0 } ?: 4500.0 else 4500.0
    }

    /** Percent of the battery per hour of looking at theme [p], at [brightness]. */
    fun perHour(ctx: Context, p: PlainTheme.Palette, mah: Double = capacityMah(ctx), brightness: Double = brightness(ctx)): Double =
        percentPerHour(watts(p.bg, brightness, inches(ctx)), mah)
}
