package app.plain.link

import app.plain.link.Link.State
import org.junit.Assert.*
import org.junit.Test

class LinkTest {
    private fun d(keep: Boolean = true, on: Boolean = false, granted: Boolean = true, pc: String? = "192.168.1.5", home: String? = "192.168.1.1", gw: String? = "192.168.1.1", answers: Boolean = true) =
        Link.decide(keep, on, granted, pc, home, gw) { answers }

    @Test fun turnsOnOnlyAtHomeWithTheComputerThere() {
        assertNull(d())
        assertEquals(State.AWAY, d(gw = "10.0.0.1"))
        assertEquals(State.AWAY, d(answers = false))
        assertEquals(State.NO_WIFI, d(gw = null))
    }
    @Test fun neverWithoutTheUsersSwitchOrAPairing() {
        assertEquals(State.OFF, d(keep = false))
        assertEquals(State.NOT_PAIRED, d(pc = null))
        assertEquals(State.NO_GRANT, d(granted = false))
        assertEquals(State.ON, d(on = true, keep = false))
    }
    @Test fun doesNotAskTheComputerElsewhere() { Link.decide(true, false, true, "192.168.1.5", "192.168.1.1", "10.0.0.1") { fail("asked"); true } }
    @Test fun addresses() { assertTrue(PcReceiver.IP.matches("192.168.1.5")); assertFalse(PcReceiver.IP.matches("evil.example")) }
}
