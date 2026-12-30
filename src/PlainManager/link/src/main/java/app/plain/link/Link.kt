package app.plain.link

import android.Manifest
import android.app.job.JobInfo
import android.app.job.JobScheduler
import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.provider.Settings
import java.net.Inet4Address
import java.net.InetAddress

/**
 * The connection to the user's computer. The computer does everything over Android's own wireless debugging (paired once,
 * encrypted); Android switches that off after a restart or when Wi-Fi drops. This turns it back on, but only at home:
 * on the Wi-Fi whose router the computer was last seen behind, and while that computer answers. No server, no data sent.
 */
object Link {
    private const val JOB = 7301
    private const val ADB_WIFI = "adb_wifi_enabled"     // Settings.Global (hidden constant, Android 11+)

    enum class State { ON, TURNED_ON, NO_GRANT, NOT_PAIRED, NO_WIFI, AWAY, FAILED, OFF }

    data class Net(val ip: String, val gateway: String)

    private fun prefs(c: Context) = c.getSharedPreferences("link", Context.MODE_PRIVATE)
    fun keep(c: Context) = prefs(c).getBoolean("keep", false)
    fun pcName(c: Context): String? = prefs(c).getString("name", null)
    fun pcIp(c: Context): String? = prefs(c).getString("ip", null)
    fun seenAt(c: Context) = prefs(c).getLong("seen", 0L)

    fun setKeep(c: Context, on: Boolean) {
        prefs(c).edit().putBoolean("keep", on).apply()
        if (on) schedule(c) else c.getSystemService(JobScheduler::class.java)?.cancel(JOB)
    }

    /** Forget the computer: nothing turns wireless debugging on any more (the pairing itself is removed in Developer options). */
    fun forget(c: Context) { setKeep(c, false); prefs(c).edit().clear().apply() }

    /** The computer said hello over adb. The first time this also switches "keep it on" on. */
    fun hello(c: Context, ip: String, name: String) {
        val first = pcIp(c) == null
        val e = prefs(c).edit().putString("ip", ip).putString("name", name).putLong("seen", System.currentTimeMillis())
        net(c)?.let { e.putString("gateway", it.gateway) }
        e.apply()
        if (first) setKeep(c, true) else if (keep(c)) schedule(c)
    }

    fun granted(c: Context) = c.checkSelfPermission(Manifest.permission.WRITE_SECURE_SETTINGS) == PackageManager.PERMISSION_GRANTED
    fun wireless(c: Context) = try { Settings.Global.getInt(c.contentResolver, ADB_WIFI, 0) == 1 } catch (_: Exception) { false }
    fun setWireless(c: Context, on: Boolean) =
        try { Settings.Global.putInt(c.contentResolver, ADB_WIFI, if (on) 1 else 0) } catch (_: SecurityException) { false }

    /** This phone's IPv4 address and router on Wi-Fi, or null. */
    fun net(c: Context): Net? {
        val cm = c.getSystemService(ConnectivityManager::class.java) ?: return null
        @Suppress("DEPRECATION")
        for (n in cm.allNetworks) {   // (not only the active one: mobile data can be the default while Wi-Fi is on)
            if (cm.getNetworkCapabilities(n)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) != true) continue
            val lp = cm.getLinkProperties(n) ?: continue
            val ip = lp.linkAddresses.map { it.address }.firstOrNull { it is Inet4Address }?.hostAddress ?: continue
            val gw = lp.routes.firstOrNull { it.isDefaultRoute && it.gateway is Inet4Address }?.gateway?.hostAddress ?: continue
            return Net(ip, gw)
        }
        return null
    }

    /** What to do, apart from the phone (tested): null = turn it on now. */
    fun decide(keep: Boolean, on: Boolean, granted: Boolean, pcIp: String?, homeGateway: String?, gateway: String?, answers: () -> Boolean): State? = when {
        on -> State.ON
        !keep -> State.OFF
        pcIp == null || homeGateway == null -> State.NOT_PAIRED
        !granted -> State.NO_GRANT
        gateway == null -> State.NO_WIFI
        gateway != homeGateway || !answers() -> State.AWAY
        else -> null
    }

    /** Turns wireless debugging on when it should be. Not on the main thread (it asks the computer). */
    fun ensure(c: Context): State = decide(keep(c), wireless(c), granted(c), pcIp(c), prefs(c).getString("gateway", null), net(c)?.gateway) {
        try { InetAddress.getByName(pcIp(c)).isReachable(1500) } catch (_: Exception) { false }
    } ?: if (setWireless(c, true)) State.TURNED_ON else State.FAILED

    fun schedule(c: Context) {
        if (!keep(c)) return
        val js = c.getSystemService(JobScheduler::class.java) ?: return
        if (js.getPendingJob(JOB) != null) return
        js.schedule(JobInfo.Builder(JOB, ComponentName(c, LinkJob::class.java))
            .setRequiredNetwork(NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build())
            .setPeriodic(15 * 60_000L).setPersisted(true).build())
    }
}
