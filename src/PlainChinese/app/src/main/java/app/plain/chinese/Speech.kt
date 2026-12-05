package app.plain.chinese

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.os.Handler
import android.os.Looper
import com.k2fsa.sherpa.onnx.FeatureConfig
import com.k2fsa.sherpa.onnx.OfflineModelConfig
import com.k2fsa.sherpa.onnx.OfflineRecognizer
import com.k2fsa.sherpa.onnx.OfflineRecognizerConfig
import com.k2fsa.sherpa.onnx.OfflineTts
import com.k2fsa.sherpa.onnx.OfflineTtsConfig
import com.k2fsa.sherpa.onnx.OfflineTtsMatchaModelConfig
import com.k2fsa.sherpa.onnx.OfflineTtsModelConfig
import com.k2fsa.sherpa.onnx.OfflineZipformerCtcModelConfig
import com.k2fsa.sherpa.onnx.OnlineModelConfig
import com.k2fsa.sherpa.onnx.OnlineRecognizer
import com.k2fsa.sherpa.onnx.OnlineRecognizerConfig
import com.k2fsa.sherpa.onnx.OnlineTransducerModelConfig
import java.util.concurrent.Executors
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.sqrt

/**
 * The offline speech engines (sherpa-onnx, models in assets/models), all on one worker thread:
 *  - [words]: speech -> Chinese text (Zipformer CTC). Like every such model it writes the likeliest sentence, so it
 *    tends to tidy up a learner's slips; the app never relies on it alone.
 *  - [sounds]: speech -> the syllables actually heard, as initials and finals with their times (a WenetSpeech
 *    transducer whose units are pinyin parts, run freely instead of spotting keywords).
 *  - [voice]: text -> speech, one female Mandarin voice (Matcha-TTS trained on the Baker corpus + Vocos).
 * Tones are judged from the pitch itself ([Pitch]), not by these models.
 * Nothing is loaded until first used, and everything is freed a minute after the app leaves the screen.
 */
object Speech {
    private val worker = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private var words: OfflineRecognizer? = null
    private var sounds: OnlineRecognizer? = null
    private var voice: OfflineTts? = null
    @Volatile private var track: AudioTrack? = null
    @Volatile private var speakId = 0
    private lateinit var app: Context

    fun init(ctx: Context) { app = ctx.applicationContext }

    private fun words(): OfflineRecognizer = words ?: OfflineRecognizer(app.assets, OfflineRecognizerConfig(
        featConfig = FeatureConfig(sampleRate = 16000, featureDim = 80),
        modelConfig = OfflineModelConfig(
            zipformerCtc = OfflineZipformerCtcModelConfig(model = "models/asr/model.int8.onnx"),
            tokens = "models/asr/tokens.txt", numThreads = 2),
    )).also { words = it }

    private fun sounds(): OnlineRecognizer = sounds ?: OnlineRecognizer(app.assets, OnlineRecognizerConfig(
        featConfig = FeatureConfig(sampleRate = 16000, featureDim = 80),
        modelConfig = OnlineModelConfig(
            transducer = OnlineTransducerModelConfig(encoder = "models/py/encoder.onnx", decoder = "models/py/decoder.onnx", joiner = "models/py/joiner.onnx"),
            tokens = "models/py/tokens.txt", numThreads = 2),
        enableEndpoint = false, decodingMethod = "greedy_search",
    )).also { sounds = it }

    private fun voice(): OfflineTts = voice ?: OfflineTts(app.assets, OfflineTtsConfig(
        model = OfflineTtsModelConfig(
            matcha = OfflineTtsMatchaModelConfig(acousticModel = "models/tts/model-steps-3.onnx", vocoder = "models/tts/vocos-22khz-univ.onnx",
                lexicon = "models/tts/lexicon.txt", tokens = "models/tts/tokens.txt"),
            numThreads = 2),
        ruleFsts = "models/tts/phone.fst,models/tts/date.fst,models/tts/number.fst",
    )).also { voice = it }

    /** Loads the recognisers ahead of the first recording (the first load takes a second or two). */
    fun warmListening() = worker.execute { try { words(); sounds() } catch (_: Throwable) {} }

    class Raw(val text: String, val syllables: List<Pair<String, Float>>)

    /** Runs both recognisers on a recording (16 kHz). Call from a background thread via [listen]. */
    private fun recognise(x: FloatArray): Raw {
        val w = words()
        val st = w.createStream()
        st.acceptWaveform(x, 16000)
        w.decode(st)
        val text = w.getResult(st).text.filter { Data.isHan(it) }
        st.release()
        val s = sounds()
        val os = s.createStream("")
        os.acceptWaveform(x, 16000)
        os.acceptWaveform(FloatArray(12800), 16000)
        os.inputFinished()
        while (s.isReady(os)) s.decode(os)
        val r = s.getResult(os)
        os.release()
        return Raw(text, Pinyin.fromTokens(r.tokens, r.timestamps))
    }

    /** Analyses a recording off the main thread; [then] gets the result (null if the engines failed) on the main thread. */
    fun listen(x: FloatArray, then: (Heard?) -> Unit) {
        worker.execute {
            val h = try { Heard.from(x, recognise(x)) } catch (_: Throwable) { null }
            main.post { then(h) }
        }
    }

    /**
     * Test builds only: the voice says [text] and the recording of that is analysed like a microphone recording, so
     * all three engines can be checked on a device without a microphone (the emulator).
     */
    fun selfTest(text: String, then: (Heard?) -> Unit) {
        worker.execute {
            val h = try {
                val a = voice().generate(text, 0, 0.9f)
                val n = (a.samples.size.toLong() * 16000 / a.sampleRate).toInt()
                val x = FloatArray(n + 9600)
                for (i in 0 until n) { val p = i * (a.samples.size - 1f) / (n - 1).coerceAtLeast(1); val k = p.toInt(); val k2 = minOf(k + 1, a.samples.size - 1); x[4800 + i] = a.samples[k] + (a.samples[k2] - a.samples[k]) * (p - k) }
                Heard.from(x, recognise(x))
            } catch (t: Throwable) { android.util.Log.e("PlainChinese", "self test", t); null }
            main.post { then(h) }
        }
    }

    /** Says [text] in the Chinese voice. [slow]: about two thirds speed. A new call replaces the one playing. */
    fun speak(text: String, slow: Boolean = false, done: (() -> Unit)? = null) {
        val id = ++speakId
        stopTrack()
        worker.execute {
            if (id != speakId) return@execute
            try {
                val a = voice().generate(text, 0, if (slow) 0.65f else 0.95f)
                if (id != speakId || a.samples.isEmpty()) return@execute
                val pcm = ShortArray(a.samples.size) { (a.samples[it].coerceIn(-1f, 1f) * 32767).toInt().toShort() }
                val t = AudioTrack.Builder()
                    .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                    .setAudioFormat(AudioFormat.Builder().setSampleRate(a.sampleRate).setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                    .setTransferMode(AudioTrack.MODE_STATIC).setBufferSizeInBytes(pcm.size * 2).build()
                t.write(pcm, 0, pcm.size)
                t.notificationMarkerPosition = pcm.size
                t.setPlaybackPositionUpdateListener(object : AudioTrack.OnPlaybackPositionUpdateListener {
                    override fun onMarkerReached(tr: AudioTrack) { if (track === tr) stopTrack(); done?.invoke() }
                    override fun onPeriodicNotification(tr: AudioTrack) {}
                }, main)
                if (id != speakId) { t.release(); return@execute }
                track = t
                t.play()
            } catch (_: Throwable) {
                main.post { done?.invoke() }
            }
        }
    }

    fun stopSpeaking() { speakId++; stopTrack() }

    private fun stopTrack() {
        val t = track ?: return
        track = null
        try { t.pause(); t.flush(); t.release() } catch (_: Throwable) {}
    }

    // ---- freeing the models when the app is not on screen ----
    private var shown = 0
    private val free = Runnable {
        worker.execute {
            try { words?.release(); sounds?.release(); voice?.release() } catch (_: Throwable) {}
            words = null; sounds = null; voice = null
        }
    }

    fun screenShown() { shown++; main.removeCallbacks(free) }
    fun screenHidden() { shown = max(0, shown - 1); if (shown == 0) { stopSpeaking(); main.postDelayed(free, 60_000) } }
}

/**
 * Records from the microphone at 16 kHz until [stop] or until the speaker has been quiet for a moment, then hands over
 * the sound with the silence trimmed off both ends. Nothing is written to storage.
 */
class Recorder(private val onLevel: (Float) -> Unit, private val onDone: (FloatArray?) -> Unit) {
    @Volatile private var running = false
    private val main = Handler(Looper.getMainLooper())

    val isRunning get() = running

    @SuppressLint("MissingPermission")
    fun start(): Boolean {
        if (running) return true
        val min = AudioRecord.getMinBufferSize(SR, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        if (min <= 0) return false
        val rec = try {
            AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, SR, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, max(min, SR))
        } catch (_: Throwable) { return false }
        if (rec.state != AudioRecord.STATE_INITIALIZED) { rec.release(); return false }
        running = true
        Thread {
            val buf = ShortArray(FRAME)
            val all = ArrayList<ShortArray>()
            val rms = ArrayList<Float>()
            var noise = 0f
            var spoke = 0          // frames of speech so far
            var quiet = 0          // frames of quiet since the last speech
            try {
                rec.startRecording()
                while (running && all.size < MAX_FRAMES) {
                    var got = 0
                    while (got < FRAME && running) { val n = rec.read(buf, got, FRAME - got); if (n <= 0) break; got += n }
                    if (got < FRAME) break
                    var e = 0.0
                    for (v in buf) e += v.toDouble() * v
                    val r = sqrt(e / FRAME).toFloat() / 32768f
                    all.add(buf.copyOf()); rms.add(r)
                    // the room's noise: the quietest level heard, creeping up slowly so it can follow a change
                    noise = if (all.size == 1) r else minOf(max(r, 1e-5f), noise * 1.02f + 1e-6f)
                    val loud = r > max(noise * 3.5f, 0.008f)
                    if (loud) { spoke++; quiet = 0 } else if (spoke >= 3) quiet++
                    main.post { onLevel((r * 12f).coerceIn(0f, 1f)) }
                    if (spoke >= 3 && quiet >= QUIET_FRAMES) break
                    if (spoke < 3 && all.size >= 160) break      // 8 s and nobody spoke: give up, don't hold the mic
                }
            } catch (_: Throwable) {
            } finally {
                try { rec.stop() } catch (_: Throwable) {}
                rec.release()
                running = false
            }
            val out = trim(all, rms, noise)
            main.post { onDone(out) }
        }.start()
        return true
    }

    fun stop() { running = false }

    private fun trim(all: List<ShortArray>, rms: List<Float>, noise: Float): FloatArray? {
        val thr = max(noise * 3f, 0.006f)
        val first = rms.indexOfFirst { it > thr }
        val last = rms.indexOfLast { it > thr }
        if (first < 0 || last - first < 2) return null
        val a = max(0, first - PAD); val b = minOf(all.size - 1, last + PAD)
        val out = FloatArray((b - a + 1) * FRAME)
        var peak = 0f
        for (i in a..b) for (k in 0 until FRAME) { val v = all[i][k] / 32768f; out[(i - a) * FRAME + k] = v; if (abs(v) > peak) peak = abs(v) }
        if (peak > 0f && peak < 0.5f) { val g = minOf(0.5f / peak, 8f); for (i in out.indices) out[i] *= g }     // quiet speakers: bring the level up
        return out
    }

    companion object {
        const val SR = 16000
        private const val FRAME = 800                  // 50 ms
        private const val QUIET_FRAMES = 26            // 1.3 s of quiet after speech ends the recording
        private const val MAX_FRAMES = 20 * 20         // 20 s at most
        private const val PAD = 5                      // keep 250 ms around the speech
    }
}
