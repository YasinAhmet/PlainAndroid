package app.plain.maps

import android.content.SharedPreferences

/** Line looks the user can tune in Settings (multipliers of the defaults). */
object Style {
    /** The faint bus web baked into the map. */
    @Volatile var webWidth = 1f
    @Volatile var webAlpha = 1f
    /** Metro, tram and ferry lines in the map. */
    @Volatile var railWidth = 1f
    /** Lines drawn over the map for a selection (nearby lines, a route). */
    @Volatile var lineWidth = 1f

    /** What the map shows besides streets and lines. */
    @Volatile var names = true
    @Volatile var dolmus = true
    /** Sea depth, lakes and fishing spots. */
    @Volatile var fishing = false
    @Volatile var depth: DepthGrid? = null
    @Volatile var lakes: LakeGrid? = null

    fun load(p: SharedPreferences) {
        webWidth = p.getFloat("st_webW", 1f); webAlpha = p.getFloat("st_webA", 1f)
        railWidth = p.getFloat("st_railW", 1f); lineWidth = p.getFloat("st_lineW", 1f)
        names = p.getBoolean("st_names", true); dolmus = p.getBoolean("st_dolmus", true)
    }

    fun save(p: SharedPreferences) {
        p.edit().putFloat("st_webW", webWidth).putFloat("st_webA", webAlpha).putFloat("st_railW", railWidth).putFloat("st_lineW", lineWidth)
            .putBoolean("st_names", names).putBoolean("st_dolmus", dolmus).apply()
    }
}
