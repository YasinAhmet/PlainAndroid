package app.plain.chinese

import android.content.Context
import kotlin.math.max
import kotlin.math.min

/** One syllable as it was heard: the sounds (numbered pinyin, the recogniser's guess), when, and the pitch line. */
class HeardSyl(val syl: String, val t0: Float, val t1: Float, val contour: Pitch.Contour?) {
    /** Chances of tones 1-4 judged from the pitch line; null when there was too little voice to tell. */
    var probs: FloatArray? = null
    val base get() = Pinyin.base(syl)
    /** The tone the pitch looked like (1-4), 0 = could not tell. */
    val pitchTone: Int get() = probs?.let { p -> p.indices.maxByOrNull { p[it] }!! + 1 } ?: 0
    val sure: Float get() = probs?.max() ?: 0f
}

enum class Verdict { RIGHT, UNSURE, WRONG, FREE }

/** How one syllable of the target came out. */
class Mark(val want: Pinyin.Spoken, val got: HeardSyl?, val sound: Verdict, val initialOk: Boolean, val finalOk: Boolean, val tone: Verdict)

class Check(val marks: List<Mark>, val rangeKnown: Boolean = true) {
    /** A lone syllable whose sounds could not be confirmed: what the sound recogniser wrote instead ("" if nothing). */
    val loneHeard: String? get() = marks.singleOrNull()?.takeIf { it.sound == Verdict.UNSURE }?.let { it.got?.base ?: "" }
    val wrongSounds get() = marks.count { it.sound == Verdict.WRONG }
    val wrongTones get() = marks.count { it.tone == Verdict.WRONG }
    val unsure get() = marks.count { it.sound == Verdict.UNSURE || (it.sound != Verdict.WRONG && it.tone == Verdict.UNSURE) }
    /** Nothing was clearly wrong (unsure spots are shown, but do not fail the attempt). */
    val passed get() = marks.isNotEmpty() && wrongSounds == 0 && wrongTones == 0
}

/**
 * A recording, analysed: the text the word recogniser wrote, the syllables the sound recogniser heard, and each
 * syllable's pitch line with the tone it looks like.
 */
class Heard(val text: String, val syls: List<HeardSyl>, val range: Pitch.Range?, val seconds: Float, val rangeKnown: Boolean = true) {

    /**
     * Compares the recording with what [target] should sound like. A syllable's sounds are RIGHT when the sound
     * recogniser heard exactly that syllable, UNSURE when only the (more forgiving) word recogniser did, WRONG when
     * neither did. Its tone is judged from the pitch line alone: WRONG only when the pitch clearly looks like another tone.
     */
    fun check(target: List<Pinyin.Spoken>): Check {
        val want = target.filter { it.base != "r" }          // the -r of 儿 merges into the syllable before it
        val a = Pinyin.align(want.map { it.base }, syls.map { it.base })
        val textSyl = Data.segment(text).flatMap { t -> if (t.py.isEmpty()) emptyList() else t.py.split(' ') }.map { Pinyin.base(it) }.filter { it != "r" }
        val b = Pinyin.align(want.map { it.base }, textSyl)
        val marks = want.mapIndexed { i, w ->
            val got = a[i].takeIf { it >= 0 }?.let { syls[it] }
            val byText = b[i] >= 0 && textSyl[b[i]] == w.base
            val (wi, wf) = Pinyin.split(w.base)
            val (gi, gf) = got?.let { Pinyin.split(it.base) } ?: ("?" to "?")
            val same = got?.base == w.base
            // A syllable said alone gives the recognisers nothing to lean on: measured, they mishear a correct one about
            // one time in five. So alone it is never called wrong, only "not sure", and the screen says what was heard.
            val sound = when { same -> Verdict.RIGHT; byText || want.size == 1 -> Verdict.UNSURE; else -> Verdict.WRONG }
            val pt = got?.pitchTone ?: 0
            val tone = when {
                w.ok.size >= 4 -> Verdict.FREE
                got == null || pt == 0 -> Verdict.UNSURE
                pt in w.ok -> Verdict.RIGHT
                // a low third tone often has no rise at all in running speech: do not call that a mistake
                // how high or low this voice goes is not known yet: a level tone could be the 1st or the 3rd, so do not accuse
                !rangeKnown -> Verdict.UNSURE
                got.sure >= SURE -> Verdict.WRONG
                else -> Verdict.UNSURE
            }
            Mark(w, got, sound, same || wi == gi, same || wf == gf, tone)
        }
        return Check(marks, rangeKnown)
    }

    companion object {
        /**
         * How sure the pitch reading must be before a tone is called wrong. Measured on voices the network never heard
         * (tools/eval/cal_tone.py): at 0.9 a correctly said tone is called wrong about 1 time in 80, and roughly a
         * quarter of really wrong tones are caught; at 0.75 it accused a correct tone 1 time in 14. The rest stay grey
         * and the learner compares the two lines.
         */
        const val SURE = 0.9f

        fun from(x: FloatArray, raw: Speech.Raw): Heard {
            val f0 = Pitch.track(x)
            val end = x.size / 16000f
            val starts = raw.syllables
            var list = starts.mapIndexed { k, (syl, t) ->
                val t0 = max(0f, t - 0.06f)
                val t1 = if (k + 1 < starts.size) starts[k + 1].second - 0.02f else min(end, t + 0.7f)
                HeardSyl(syl, t0, t1, Pitch.contour(f0, t0, t1))
            }
            // a "syllable" with no voice in it at either end of the recording was noise, not speech
            while (list.isNotEmpty() && list.first().contour == null) list = list.drop(1)
            while (list.isNotEmpty() && list.last().contour == null) list = list.dropLast(1)
            val own = Pitch.range(f0)
            val long = list.size >= 4 && own != null
            val known = long || VoiceRange.known
            val range = if (long) own!!.also { VoiceRange.learn(it) } else VoiceRange.blend(own)
            if (range != null) for ((k, s) in list.withIndex()) {
                val c = s.contour ?: continue
                val prev = list.getOrNull(k - 1)?.contour?.pts?.last()
                val next = list.getOrNull(k + 1)?.contour?.pts?.first()
                s.probs = Pitch.tones(Pitch.features(c, range, prev, next, k == list.size - 1))
            }
            return Heard(raw.text, list, range, end, known)
        }
    }
}

/**
 * The speaker's usual pitch range, remembered between recordings: a single word does not show how high or low a voice
 * can go, so short recordings are judged against the range learnt from the longer ones.
 */
object VoiceRange {
    private var med = Float.NaN; private var lo = 0f; private var hi = 0f
    private var ctx: Context? = null

    val known get() = !med.isNaN()

    fun init(c: Context) {
        ctx = c.applicationContext
        val p = c.getSharedPreferences("voice", Context.MODE_PRIVATE)
        if (p.contains("med")) { med = p.getFloat("med", 0f); lo = p.getFloat("lo", 0f); hi = p.getFloat("hi", 0f) }
    }

    fun learn(r: Pitch.Range) {
        if (med.isNaN()) { med = r.med; lo = r.lo; hi = r.hi }
        else { med += (r.med - med) * 0.2f; lo += (r.lo - lo) * 0.2f; hi += (r.hi - hi) * 0.2f }
        ctx?.getSharedPreferences("voice", Context.MODE_PRIVATE)?.edit()?.putFloat("med", med)?.putFloat("lo", lo)?.putFloat("hi", hi)?.apply()
    }

    /** The remembered range, widened to include what this recording showed; the recording's own range if nothing is remembered. */
    fun blend(own: Pitch.Range?): Pitch.Range? {
        if (med.isNaN()) return own
        if (own == null) return Pitch.Range(med, lo, hi)
        // a remembered range that does not fit this voice at all (someone else is speaking): trust the recording
        if (own.med > hi + 4f || own.med < lo - 4f) return own
        return Pitch.Range(med, min(lo, own.lo), max(hi, own.hi))
    }

    fun forget() { med = Float.NaN; ctx?.getSharedPreferences("voice", Context.MODE_PRIVATE)?.edit()?.clear()?.apply() }
}
