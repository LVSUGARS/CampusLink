package com.lvsugars.campuslink

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class CampusProtocolTest {

    @Test
    fun parseJsonp_andAuthStatus() {
        val online = CampusProtocol.parseJsonp("""  dr1003({"result":1,"v46ip":"172.20.1.8"});  """)
        assertTrue(CampusProtocol.isPortalAuthenticated(online))

        val offline = CampusProtocol.parseJsonp("""dr1003({"result":0,"v46ip":"172.20.1.8"})""")
        assertFalse(CampusProtocol.isPortalAuthenticated(offline))
    }

    @Test
    fun carrierSubnet_andLoginPath() {
        assertTrue(CampusProtocol.isCarrierSubnet("172.20.1.5"))
        assertTrue(CampusProtocol.isCarrierSubnet("172.22.1.7"))
        assertFalse(CampusProtocol.isCarrierSubnet("10.1.1.5"))

        val dormPath = CampusProtocol.buildLoginPath(
            user = "20260001",
            password = "pw +#&",
            carrier = Carrier.UNICOM,
            ip = "172.20.1.5",
            mac = "000000000000",
            v = 1234
        )
        assertTrue(dormPath.contains("user_account=20260001%40unicom"))
        assertTrue(dormPath.contains("wlan_user_ip=172.20.1.5"))

        val campusPath = CampusProtocol.buildLoginPath(
            user = "20260001",
            password = "pw",
            carrier = Carrier.CAMPUS,
            ip = "10.1.1.5",
            mac = "000000000000",
            v = 1234
        )
        assertTrue(campusPath.contains("user_account=20260001&"))
    }

    @Test(expected = CampusLoginException::class)
    fun dormSubnet_rejectsPlainCampusTemplate() {
        CampusProtocol.buildLoginPath(
            user = "20260001",
            password = "pw",
            carrier = Carrier.CAMPUS,
            ip = "172.20.10.2",
            mac = "000000000000"
        )
    }

    @Test
    fun classifyRejection_neverEchoesRawServerText() {
        val samples = listOf(
            "密码错误 private-id-9981" to "学号",
            "余额不足 private-id-9981" to "欠费",
            "在线设备数已达上限 private-id-9981" to "上限",
            "unknown raw private-id-9981" to "未提供"
        )
        for ((raw, expected) in samples) {
            val reason = CampusProtocol.classifyRejection(JSONObject().put("msg", raw))
            assertTrue("Expected $expected in $reason", reason.contains(expected))
            assertFalse("Must never echo server text", reason.contains("private-id-9981"))
        }
    }

    @Test
    fun extractIpAndMac_usesHtmlFallbackAndValidatesPrivateIpv4() {
        val (ip, mac) = CampusProtocol.extractIpAndMac(
            JSONObject().put("result", 0),
            "var ss5='172.22.1.9'; var olmac='aa:bb:cc:dd:ee:ff';"
        )
        assertEquals("172.22.1.9", ip)
        assertEquals("aabbccddeeff", mac)
        assertTrue(CampusProtocol.isValidPrivateIpv4(ip))
        assertFalse(CampusProtocol.isValidPrivateIpv4("0.0.0.0"))
        assertFalse(CampusProtocol.isValidPrivateIpv4("8.8.8.8"))
    }

    @Test
    fun credentialFingerprint_differsWhenPasswordChanges() {
        val fp1 = CampusProtocol.credentialFingerprint("20260001", "pass1", Carrier.UNICOM)
        val fp2 = CampusProtocol.credentialFingerprint("20260001", "pass2", Carrier.UNICOM)
        assertEquals(64, fp1.length)
        assertNotEquals(fp1, fp2)
        assertFalse(fp1.contains("pass1"))
    }
}
