package app.plain.home

import android.app.Application
import app.plain.lang.PlainLang
import app.plain.theme.PlainTheme

class HomeApp : Application() {
    override fun onCreate() {
        super.onCreate()
        PlainLang.init(this)
        PlainTheme.setup(this)
    }
}
