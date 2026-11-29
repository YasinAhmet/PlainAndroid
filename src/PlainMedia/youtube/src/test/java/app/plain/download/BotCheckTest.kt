package app.plain.download

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class BotCheckTest {
    @Test fun keepsOnlyAnonymousCookies() {
        val h = "YSC=y1; SID=FAKE_SID; LOGIN_INFO=FAKE:LI=; VISITOR_INFO1_LIVE=v1; __Secure-3PAPISID=FAKE3P; " +
            "GOOGLE_ABUSE_EXEMPTION=ID=a:TM=1:C=r; HSID=FAKE; SAPISID=FAKE; PREF=f6=4; other=x"
        val c = BotCheck.parse(h).toMap()
        assertEquals(setOf("YSC", "VISITOR_INFO1_LIVE", "GOOGLE_ABUSE_EXEMPTION", "PREF"), c.keys)
        assertEquals("ID=a:TM=1:C=r", c["GOOGLE_ABUSE_EXEMPTION"])
        for (n in CookiePolicy.NAMES) assertFalse(n, BotCheck.keep(n, "x"))
        assertTrue(BotCheck.parse(null).isEmpty())
    }

    @Test fun passHeader() {
        val p = BotCheck.Pass("CgtW", listOf("YSC" to "a", "PREF" to "f6=4"), 1L)
        assertEquals("YSC=a; PREF=f6=4", p.cookieHeader)
        assertNull(BotCheck.Pass(null, emptyList(), 1L).cookieHeader)
        assertTrue(BotCheck.Pass(null, emptyList(), 1L).empty)
        assertFalse(p.toString().contains("f6=4")) // values never printed
    }

    @Test fun botAnswerIsFlagged() {
        assertTrue(Yt.classify("LOGIN_REQUIRED", "Sign in to confirm you’re not a bot").bot)
        assertFalse(Yt.classify("LOGIN_REQUIRED", "Sign in to confirm your age").bot)
        assertTrue(BotCheck.isBotText("YouTube asked to confirm you're not a bot"))
        assertTrue(BotCheck.isBotText("YouTube bot olmadığınızı doğrulamanızı istedi"))
        assertFalse(BotCheck.isBotText("Private video"))
    }
}
