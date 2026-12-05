package app.plain.chinese

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.app.Application
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import app.plain.hub.Hub
import app.plain.hub.Tab
import app.plain.lang.PlainLang
import app.plain.ui.Ic
import app.plain.ui.Sheet
import app.plain.update.PlainUpdate

/** Plain Chinese: Speak (speech <-> text, word by word), Library (A1-C2 words and sentences) and Quiz. */
class ChineseApp : Application() {
    override fun onCreate() {
        super.onCreate()
        Hub.setup(this, "Plain Chinese", listOf(
            Tab("speak", "Speak", "Konuş", "app.plain.chinese.SpeakActivity"),
            Tab("library", "Library", "Kitaplık", "app.plain.chinese.LibraryActivity"),
            Tab("quiz", "Quiz", "Sınav", "app.plain.chinese.QuizActivity"),
        ), accent = C.ACCENT)
        Speech.init(this)
        VoiceRange.init(this)
    }
}

/** What the three tabs share: language, the engines' lifetime, the microphone and the common menu rows. */
abstract class TabActivity : Activity() {
    val ear by lazy { Ear(this) }
    private var afterMic: (() -> Unit)? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        PlainLang.init(this)
        madeTurkish = PlainLang.turkish
        super.onCreate(savedInstanceState)
    }

    private var madeTurkish = false

    override fun onStart() {
        super.onStart(); Speech.screenShown()
        if (madeTurkish != PlainLang.turkish) recreate()       // the language was changed from another tab
    }

    override fun onStop() { ear.cancel(); Speech.screenHidden(); super.onStop() }

    /** Runs [then] once the microphone may be used (asks the first time). */
    fun withMic(then: () -> Unit) {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) { then(); return }
        afterMic = then
        requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), RC_MIC)
    }

    override fun onRequestPermissionsResult(rc: Int, p: Array<out String>, r: IntArray) {
        if (rc != RC_MIC) return
        val then = afterMic; afterMic = null
        if (r.firstOrNull() == PackageManager.PERMISSION_GRANTED) { then?.invoke(); return }
        AlertDialog.Builder(this)
            .setTitle(tr("Microphone needed", "Mikrofon gerekli"))
            .setMessage(tr("Speaking practice listens through the microphone. The sound is analysed on this phone and never saved or sent anywhere.",
                "Konuşma alıştırması mikrofonla dinler. Ses bu telefonda incelenir; kaydedilmez, hiçbir yere gönderilmez."))
            .setPositiveButton(tr("App settings", "Uygulama ayarları")) { _, _ ->
                try { startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName"))) } catch (_: Exception) {}
            }
            .setNegativeButton(tr("Not now", "Şimdi değil"), null).show()
    }

    /** The rows every tab's ⋮ menu ends with. */
    fun commonRows(s: Sheet): Sheet {
        val slow = Prefs.slow(this)
        return s.section(tr("Settings", "Ayarlar"))
            .toggle(Ic.SPEED, tr("Slow voice", "Yavaş ses"), slow, tr("The voice speaks at about two thirds speed.", "Ses yaklaşık üçte iki hızda konuşur.")) { Prefs.setSlow(this, it) }
            .item(Ic.MIC, tr("Forget my voice range", "Ses aralığımı unut"), tr("Tones are judged against how high and low your voice usually goes. Use this if someone else will practise.",
                "Tonlar sesinizin genelde ne kadar incelip kalınlaştığına göre değerlendirilir. Başka biri çalışacaksa kullanın.")) { VoiceRange.forget(); toast(tr("Forgotten", "Unutuldu")) }
            .item(Ic.LANGUAGE, tr("Language", "Dil"), value = Sheet.languageValue(), more = true, reset = Sheet.languageReset(this)) { Sheet.language(this, C.ACCENT) }
            .item(Ic.UPDATE, tr("Check for updates", "Güncellemeleri denetle"), value = Sheet.version(this)) { PlainUpdate.check(this) }
            .item(Ic.INFO, tr("About and sources", "Hakkında ve kaynaklar")) { about() }
    }

    private fun about() {
        Sheet(this, C.ACCENT).header("Plain Chinese " + Sheet.version(this), tr("Offline Mandarin practice. Nothing leaves this phone.", "İnternetsiz Çince alıştırması. Bu telefondan hiçbir şey çıkmaz."))
            .note(tr("How listening works: one recogniser writes the likeliest Chinese text, a second one reports the syllables it heard, and tones are read from your voice's pitch itself. A sound or tone is marked wrong (red) only when the app is clearly sure; grey means it could not tell. No recogniser is perfect: when in doubt, compare with the voice.",
                "Dinleme nasıl çalışır: bir tanıyıcı en olası Çince metni yazar, ikincisi duyduğu heceleri bildirir, tonlar ise doğrudan sesinizin perdesinden okunur. Bir ses ya da ton yalnızca uygulama açıkça eminse yanlış (kırmızı) sayılır; gri, emin olunamadı demektir. Hiçbir tanıyıcı kusursuz değildir: şüphedeyseniz sesle karşılaştırın."))
            .note(tr("Levels A1-C2 follow HSK 1-6 (the official word lists). Meanings are in English.", "A1-C2 seviyeleri HSK 1-6'yı (resmî kelime listeleri) izler. Anlamlar İngilizcedir."))
            .section(tr("Sources", "Kaynaklar"))
            .note("Dictionary: CC-CEDICT (CC BY-SA 4.0, mdbg.net). Characters, origins and stroke order: Make Me a Hanzi (LGPL; Arphic Public License). " +
                "Word lists: HSK via complete-hsk-vocabulary (MIT). Speech engines: sherpa-onnx (Apache 2.0) with Zipformer models trained on WenetSpeech and others, " +
                "Matcha-TTS voice trained on the Baker corpus (non-commercial use), Vocos vocoder.")
            .show()
    }

    companion object { private const val RC_MIC = 71 }
}

object Prefs {
    private fun p(a: Activity) = a.getSharedPreferences("app", Activity.MODE_PRIVATE)
    fun slow(a: Activity) = p(a).getBoolean("slow", false)
    fun setSlow(a: Activity, v: Boolean) = p(a).edit().putBoolean("slow", v).apply()
    fun get(a: Activity, k: String, d: Int) = p(a).getInt(k, d)
    fun set(a: Activity, k: String, v: Int) = p(a).edit().putInt(k, v).apply()
    fun getS(a: Activity, k: String, d: String) = p(a).getString(k, d) ?: d
    fun setS(a: Activity, k: String, v: String) = p(a).edit().putString(k, v).apply()
}

/**
 * The microphone, one recording at a time: tap to start, tap again (or stop talking) to end; then the recording is
 * analysed and the result handed back.
 */
class Ear(private val a: TabActivity) {
    enum class State { IDLE, RECORDING, THINKING }
    var state = State.IDLE; private set
    private var rec: Recorder? = null
    private var run = 0

    /** [onState]: the state changed, or (while recording) a new sound level 0-1. [onResult]: the analysis, null if nothing was said. */
    fun toggle(onState: (State, Float) -> Unit, onResult: (Heard?) -> Unit) {
        when (state) {
            State.RECORDING -> rec?.stop()
            State.THINKING -> {}
            State.IDLE -> a.withMic {
                if (state != State.IDLE) return@withMic
                val id = ++run
                Speech.stopSpeaking()
                Speech.warmListening()
                val r = Recorder({ lv -> if (id == run && state == State.RECORDING) onState(State.RECORDING, lv) }) { samples ->
                    if (id != run) return@Recorder
                    if (samples == null) { state = State.IDLE; onState(state, 0f); onResult(null); return@Recorder }
                    state = State.THINKING; onState(state, 0f)
                    Speech.listen(samples) { h ->
                        if (id != run) return@listen
                        state = State.IDLE; onState(state, 0f); onResult(h)
                    }
                }
                if (!r.start()) { a.toast(tr("The microphone is busy.", "Mikrofon meşgul.")); return@withMic }
                rec = r
                state = State.RECORDING; onState(state, 0f)
            }
        }
    }

    /** Stops and drops whatever is going on (leaving the screen, starting something else). */
    fun cancel() { run++; rec?.stop(); rec = null; state = State.IDLE }
}
