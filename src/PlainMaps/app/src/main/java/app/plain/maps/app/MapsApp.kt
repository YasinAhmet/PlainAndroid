package app.plain.maps.app

import android.app.Activity
import android.app.Application
import android.os.Bundle
import android.os.SystemClock
import app.plain.hub.Hub
import app.plain.hub.Tab
import app.plain.maps.City
import app.plain.migrate.Migrate
import app.trekmap.trail.HeatService
import app.trekmap.trail.TrailInit

/**
 * Plain Maps (formerly Plain Istanbul Map): the map with a card per city ([City.all]), Trekking and Heatmap.
 *
 * Processes: the map in the main one, every city's sync in ":<id>" (with [City.id] = that city),
 * Trekking in ":trail" (a recording never shares memory with a big city map), Heatmap and its tracker in ":heat". This runs once in each of them.
 */
class MapsApp : Application() {
    override fun onCreate() {
        super.onCreate()
        val trekking = Tab("trekking", "Trekking", "Trekking", "app.trekmap.trail.MainActivity", ownProcess = true,
            import = Migrate.Spec("app.trekmap.trail", "Plain Trekking",
                "its plans, walked trails, trail photos, offline maps and settings",
                "planlarını, yürünen rotalarını, rota fotoğraflarını, çevrimdışı haritalarını ve ayarlarını",
                prefs = mapOf("app" to TrailInit.PREFS)))
        val heat = Tab("heat", "Heatmap", "Isı haritası", "app.trekmap.trail.HeatActivity", ownProcess = true)
        // one map with a card for every city (it keeps the former Istanbul tab's key, so the launcher still opens it)
        val map = Tab("istanbul", "Map", "Harita", "app.plain.maps.MainActivity")
        Hub.setup(this, "Plain Maps", listOf(map, trekking, heat), accent = 0xFF26C6DA.toInt())
        val proc = Hub.processName()
        val cityProc = City.all.firstOrNull { proc.endsWith(":" + it.id) }
        when {
            cityProc != null -> City.id = cityProc.id
            proc.endsWith(":trail") -> {
                TrailInit.shareAuthority(this)
                // with old Plain Trekking data still to copy, nothing may load the empty state first (see Hub.gate)
                if (!Migrate.needsDecision(this, trekking)) TrailInit.init(this)
            }
            else -> City.id = "istanbul"
        }
        // HiOS may have closed the heatmap's tracker: showing any tab brings it back (nothing happens while it's off)
        registerActivityLifecycleCallbacks(object : ActivityLifecycleCallbacks {
            private var last = 0L
            override fun onActivityResumed(a: Activity) {
                val now = SystemClock.elapsedRealtime()
                if (last != 0L && now - last < 10 * 60_000L) return
                last = now
                HeatService.ensure(a, visible = true)
            }
            override fun onActivityCreated(a: Activity, b: Bundle?) {}
            override fun onActivityStarted(a: Activity) {}
            override fun onActivityPaused(a: Activity) {}
            override fun onActivityStopped(a: Activity) {}
            override fun onActivitySaveInstanceState(a: Activity, b: Bundle) {}
            override fun onActivityDestroyed(a: Activity) {}
        })
    }
}
