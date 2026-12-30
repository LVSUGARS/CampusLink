package com.lvsugars.campuslink

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.File

class LanguageTest {
    private val catalog = JSONObject(File("../../locales/en.json").readText())
    private fun en(s: String) = Language.translate(s, catalog)

    @Test fun translatesHeadlinesAndCounts() {
        assertEquals("Connected to campus", en("校园网已连接"))
        assertEquals("All checks passed", en("0 项需要核对"))
        assertEquals("1 item to review", en("1 项需要核对"))
        assertEquals("2 items to review", en("2 项需要核对"))
    }

    @Test fun keepsWifiNamesIntact() {
        assertEquals("Connected to 校园网 · Signal 73%", en("已连接 校园网 · 信号 73%"))
        assertEquals("Dorm-5G", en("Dorm-5G"))
    }

    @Test fun translatesComposedMessages() {
        assertEquals("Online off campus · Connected to Dorm-5G. Network not trusted. Auto sign-in skipped.",
            en("非校园网 · 已联网 · 已连接 Dorm-5G，不在允许的校园网列表中，已跳过自动认证。"))
        assertEquals("China Unicom · HTTPS only", en("中国联通 · 仅 HTTPS"))
        assertEquals("DNS lookup passed (8 ms)", en("解析正常（8 ms）"))
        assertEquals("HTTPS certificate verification failed. HTTP is disabled. No password was sent.",
            en("HTTPS 证书校验失败，未授权 HTTP 明文登录，已阻止发送密码。"))
    }
}
