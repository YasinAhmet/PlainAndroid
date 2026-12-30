package app.plain.link

import android.app.job.JobParameters
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import kotlin.concurrent.thread

/** Every 15 minutes on Wi-Fi: wireless debugging back on when the computer is there. */
class LinkJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        if (!Link.keep(this)) return false
        thread { try { Link.ensure(applicationContext) } catch (_: Exception) {}; jobFinished(params, false) }
        return true
    }
    override fun onStopJob(params: JobParameters) = false
}

/** After a restart or an update of this app. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (!Link.keep(context)) return
        Link.schedule(context)
        val r = goAsync(); val c = context.applicationContext
        thread {
            try {   // Wi-Fi needs a few seconds after a restart; a broadcast may take about ten
                for (i in 0 until 3) { if (Link.ensure(c) != Link.State.NO_WIFI) break; Thread.sleep(2000) }
            } catch (_: Exception) {}
            r.finish()
        }
    }
}

/** `adb shell am broadcast -a app.plain.link.PC --es ip 192.168.1.5 --es name desk` */
class PcReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != "app.plain.link.PC") return
        val ip = intent.getStringExtra("ip")?.takeIf { IP.matches(it) } ?: return
        Link.hello(context, ip, (intent.getStringExtra("name") ?: ip).take(40))
        resultData = if (Link.granted(context)) "ok" else "grant"
    }
    companion object { val IP = Regex("""\d{1,3}(\.\d{1,3}){3}""") }
}
