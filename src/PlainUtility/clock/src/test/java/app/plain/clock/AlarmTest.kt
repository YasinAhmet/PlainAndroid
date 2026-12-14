package app.plain.clock

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Calendar

class AlarmTest {
    private fun t(y: Int, mo: Int, d: Int, h: Int, mi: Int, s: Int = 0) =
        Calendar.getInstance().apply { clear(); set(y, mo - 1, d, h, mi, s) }.timeInMillis

    @Test fun encodeRoundTrip() {
        val a = Alarm(5, 7 * 60 + 30, AlarmMath.WEEKDAYS, true, 99, "Work, early")
        assertEquals(listOf(a), Alarm.decodeAll(Alarm.encodeAll(listOf(a))))
        assertEquals(emptyList<Alarm>(), Alarm.decodeAll("rubbish\n\n1,2"))
    }

    @Test fun onceRingsAtTheFirstTimeThenNever() {
        val set = t(2026, 12, 7, 22, 0)                       // a Monday evening
        val a = Alarm(1, 7 * 60, since = set)
        assertEquals(t(2026, 12, 8, 7, 0), AlarmMath.next(a, set))
        assertEquals(0, AlarmMath.next(a, t(2026, 12, 8, 7, 0)))
        // later the same day counts as today
        assertEquals(t(2026, 12, 7, 23, 0), AlarmMath.next(Alarm(1, 23 * 60, since = set), set))
    }

    @Test fun repeatingSkipsOtherDays() {
        val a = Alarm(1, 7 * 60, AlarmMath.WEEKDAYS, since = 0)
        // Friday 11 Dec 2026 08:00 -> Monday 14 Dec 07:00
        assertEquals(t(2026, 12, 14, 7, 0), AlarmMath.next(a, t(2026, 12, 11, 8, 0)))
        assertEquals(0, AlarmMath.next(a.copy(on = false), t(2026, 12, 11, 8, 0)))
    }

    @Test fun checkRingsOnTimeAndTurnsOnceOff() {
        val a = Alarm(1, 7 * 60, since = t(2026, 12, 7, 22, 0))
        val due = t(2026, 12, 8, 7, 0)
        val early = AlarmMath.check(a, a.since, due - 60_000)
        assertFalse(early.ring); assertTrue(early.alarm.on)
        val k = AlarmMath.check(a, a.since, due + 200)
        assertTrue(k.ring); assertFalse(k.missed); assertFalse(k.alarm.on); assertEquals(due, k.due)
    }

    @Test fun checkFoundLateIsMissedAndRepeatingStaysOn() {
        val a = Alarm(1, 7 * 60, AlarmMath.ALL, since = t(2026, 12, 7, 22, 0))
        val k = AlarmMath.check(a, a.since, t(2026, 12, 8, 9, 0))
        assertFalse(k.ring); assertTrue(k.missed); assertTrue(k.alarm.on)
        // looked at already: not again
        val again = AlarmMath.check(a, t(2026, 12, 8, 7, 0), t(2026, 12, 8, 7, 0, 1))
        assertFalse(again.ring); assertFalse(again.missed)
    }

    @Test fun nothingBeforeItWasSet() {
        // set at 08:00 for 07:00 daily, the last look was two days ago: yesterday's 07:00 is not "missed"
        val a = Alarm(1, 7 * 60, AlarmMath.ALL, since = t(2026, 12, 8, 8, 0))
        val k = AlarmMath.check(a, t(2026, 12, 6, 8, 0), t(2026, 12, 8, 8, 0, 5))
        assertFalse(k.ring); assertFalse(k.missed)
    }
}
