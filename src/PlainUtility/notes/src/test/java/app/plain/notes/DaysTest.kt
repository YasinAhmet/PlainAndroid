package app.plain.notes

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.util.Calendar

class DaysTest {
    private fun t(y: Int, mo: Int, d: Int, h: Int = 0, mi: Int = 0) =
        Calendar.getInstance().apply { clear(); set(y, mo - 1, d, h, mi) }.timeInMillis

    private val AT = 9 * 60
    private val bday = Day(1, "Mum's birthday", month = 3, day = 6, year = 2027, created = 0)

    @Test fun jsonRoundTrip() {
        val l = listOf(bday, bday.copy(id = 2, yearly = false))
        assertEquals(l, Days.parse(Days.encode(l)))
        assertNull(Days.parse("nope"))
    }

    @Test fun nextComesEveryYearAndTodayCounts() {
        assertEquals(t(2027, 3, 6), CalMath.next(bday, t(2026, 12, 6, 15)))
        assertEquals(t(2027, 3, 6), CalMath.next(bday, t(2027, 3, 6, 23, 59)))
        assertEquals(t(2028, 3, 6), CalMath.next(bday, t(2027, 3, 7)))
        val once = bday.copy(yearly = false)
        assertNull(CalMath.next(once, t(2027, 3, 7)))
    }

    @Test fun leapDayFallsOnThe28th() {
        val d = Day(1, "x", month = 2, day = 29, year = 2028, created = 0)
        assertEquals(t(2027, 2, 28), CalMath.next(d, t(2026, 12, 6)))
        assertEquals(t(2028, 2, 29), CalMath.next(d, t(2027, 3, 1)))
    }

    @Test fun remindersAMonthAWeekADayBeforeAndOnTheDay() {
        val hits = CalMath.reminders(bday, t(2026, 12, 6), CalMath.ALL, AT).filter { it.date == t(2027, 3, 6) }
        assertEquals(listOf(t(2027, 2, 6, 9), t(2027, 2, 27, 9), t(2027, 3, 5, 9), t(2027, 3, 6, 9)), hits.map { it.at })
        assertEquals(listOf(CalMath.MONTH, CalMath.WEEK, CalMath.DAY, CalMath.TODAY), hits.map { it.kind })
        // only the asked three
        assertEquals(3, CalMath.reminders(bday, t(2026, 12, 6), CalMath.ASKED, AT).count { it.date == t(2027, 3, 6) })
    }

    @Test fun monthBeforeAJanuaryDayIsInDecember() {
        val d = Day(1, "x", month = 1, day = 10, year = 2027, created = 0)
        assertEquals(t(2026, 12, 10, 9), CalMath.nextReminder(d, t(2026, 12, 6), CalMath.ALL, AT)!!.at)
        assertEquals(t(2027, 1, 3, 9), CalMath.nextReminder(d, t(2026, 12, 10, 9), CalMath.ALL, AT)!!.at)
    }

    @Test fun dueOnceAndLateButNotAfterTheDay() {
        // on time
        assertEquals(CalMath.WEEK, CalMath.due(bday, t(2027, 2, 20), t(2027, 2, 27, 9), CalMath.ALL, AT)!!.kind)
        // already looked at
        assertNull(CalMath.due(bday, t(2027, 2, 27, 9), t(2027, 2, 27, 10), CalMath.ALL, AT))
        // the phone was off from the 26th to the 6th: one reminder, the latest
        assertEquals(CalMath.TODAY, CalMath.due(bday, t(2027, 2, 26), t(2027, 3, 6, 12), CalMath.ALL, AT)!!.kind)
        // off until after the day: nothing
        assertNull(CalMath.due(bday, t(2027, 2, 28), t(2027, 3, 8), CalMath.ALL, AT))
    }

    @Test fun labels() {
        assertEquals("Today", CalMath.leftLabel(t(2027, 3, 6), t(2027, 3, 6, 9)))
        assertEquals("Tomorrow", CalMath.leftLabel(t(2027, 3, 6), t(2027, 3, 5, 9)))
        assertEquals("In a week", CalMath.leftLabel(t(2027, 3, 6), t(2027, 2, 27, 9), CalMath.WEEK))
        assertEquals("In a month", CalMath.leftLabel(t(2027, 3, 6), t(2027, 2, 6, 9), CalMath.MONTH))
        assertEquals("In 28 days", CalMath.leftLabel(t(2027, 3, 6), t(2027, 2, 6, 9)))
        assertEquals(89, CalMath.daysLeft(t(2027, 3, 6), t(2026, 12, 7, 18)))
    }
}
