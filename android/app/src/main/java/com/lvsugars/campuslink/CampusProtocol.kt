package com.lvsugars.campuslink

import org.json.JSONObject
import java.net.Inet4Address
import java.net.InetAddress
import java.net.URLDecoder
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.security.SecureRandom

enum class Carrier(val id: String, val label: String, val suffix: String) {
    UNICOM("联通", "中国联通", "@unicom"),
    CMCC("移动", "中国移动", "@cmcc"),
    CAMPUS("校园网", "普通校园网", "");

    companion object {
        fun fromId(id: String?): Carrier = entries.firstOrNull { it.id == id } ?: UNICOM
    }
}

enum class ThemeMode(val id: String, val label: String) {
    DARK("dark", "深色"),
    LIGHT("light", "浅色"),
    SYSTEM("system", "跟随系统");

    companion object {
        fun fromId(id: String?): ThemeMode = entries.firstOrNull { it.id == id } ?: DARK
    }
}

data class ProbeSpec(
    val id: String,
    val label: String,
    val url: String,
    val expectedCode: Int,
    val expectedBody: String = ""
)

data class ProbeResult(
    val id: String,
    val label: String,
    val state: String, // ok | redirect | abnormal | error
    val detail: String,
    val portalRedirect: Boolean = false
)

data class InternetCheck(
    val ok: Boolean,
    val state: String, // ok | redirect | abnormal | failed
    val used: String,
    val degraded: Boolean,
    val redirect: Boolean,
    val detail: String,
    val results: List<ProbeResult>
)

class CampusLoginException(message: String) : Exception(message)

object CampusProtocol {
    const val PORTAL_HOST = "192.168.138.198"
    const val PORTAL_SIGNATURE = "nanjingtiedao"

    val PROBES: List<ProbeSpec> = listOf(
        ProbeSpec("msft", "微软探测", "http://www.msftconnecttest.com/connecttest.txt", 200, "Microsoft Connect Test"),
        ProbeSpec("miui", "备用探测 1", "http://connect.rom.miui.com/generate_204", 204, ""),
        ProbeSpec("hicloud", "备用探测 2", "http://connectivitycheck.platform.hicloud.com/generate_204", 204, "")
    )

    private val JSONP_REGEX = Regex("""^\s*dr1003\((\{.*\})\);?\s*$""", setOf(RegexOption.DOT_MATCHES_ALL))
    private val IP_REGEX = Regex("""\b(?:v46ip|ss5|v4ip)\s*=\s*['"]([\d.]+)['"]""")
    private val MAC_REGEX = Regex("""\b(?:ss4|olmac)\s*=\s*['"]([a-fA-F\d:-]+)['"]""")
    private val PORTAL_HINT_REGEX = Regex("""192\.168\.138\.198|drcom|eportal|nanjingtiedao""", RegexOption.IGNORE_CASE)
    private val RANDOM = SecureRandom()

    private val CARRIER_RANGES = listOf(
        ipv4ToLong("172.20.0.1")..ipv4ToLong("172.21.63.254"),
        ipv4ToLong("172.21.64.0")..ipv4ToLong("172.21.95.253"),
        ipv4ToLong("172.22.0.1")..ipv4ToLong("172.22.11.254")
    )

    private val REJECTION_RULES = listOf(
        Regex("欠费|余额不足|缴费|insufficient balance|arrears", RegexOption.IGNORE_CASE) to "账户欠费或余额不足，请核对运营商账单",
        Regex("过期|到期|expired", RegexOption.IGNORE_CASE) to "账号或套餐已到期，请核对有效期",
        Regex("并发|设备数|终端数|在线数|连接数|同时在线|用户数已达|too many|simultaneous", RegexOption.IGNORE_CASE) to "在线设备数已达上限，请先下线其他设备",
        Regex("绑定|bind", RegexOption.IGNORE_CASE) to "账号绑定异常，请检查运营商绑定",
        Regex("冻结|禁用|锁定|locked|disabled", RegexOption.IGNORE_CASE) to "账号被锁定或停用，请联系网络中心",
        Regex("密码|不存在|用户名|账号错误|password|invalid user", RegexOption.IGNORE_CASE) to "学号或密码不正确，请核对凭据",
        Regex("运营商|服务类型", RegexOption.IGNORE_CASE) to "服务类型不匹配，请核对运营商"
    )

    fun parseJsonp(raw: String): JSONObject {
        val match = JSONP_REGEX.matchEntire(raw) ?: throw IllegalArgumentException("认证响应异常")
        return JSONObject(match.groupValues[1])
    }

    fun isPortalAuthenticated(statusJson: JSONObject): Boolean {
        val r = statusJson.opt("result")?.toString()
        if (r != "1" && r != "0") throw IllegalArgumentException("认证状态未知")
        return r == "1"
    }

    fun ipv4ToLong(ip: String): Long {
        val parts = ip.split(".")
        if (parts.size != 4) return -1L
        var value = 0L
        for (p in parts) {
            val n = p.toIntOrNull() ?: return -1L
            if (n !in 0..255) return -1L
            value = (value shl 8) or n.toLong()
        }
        return value
    }

    fun isValidPrivateIpv4(ip: String): Boolean {
        if (ip.isBlank() || ip == "0.0.0.0") return false
        val num = ipv4ToLong(ip)
        if (num < 0) return false
        return try {
            val addr = InetAddress.getByName(ip)
            addr is Inet4Address && addr.isSiteLocalAddress
        } catch (_: Exception) {
            false
        }
    }

    fun isCarrierSubnet(ip: String): Boolean {
        val num = ipv4ToLong(ip)
        if (num < 0) return false
        return CARRIER_RANGES.any { num in it }
    }

    fun extractIpAndMac(statusJson: JSONObject, fallbackHtml: String? = null): Pair<String, String> {
        var ip = listOf("v46ip", "ss5", "v4ip")
            .map { statusJson.optString(it, "") }
            .firstOrNull { it.isNotBlank() && it != "0.0.0.0" }
            .orEmpty()
        var mac = listOf("ss4", "olmac")
            .map { statusJson.optString(it, "") }
            .firstOrNull { it.isNotBlank() }
            .orEmpty()

        if ((ip.isBlank() || ip == "0.0.0.0") && !fallbackHtml.isNullOrBlank()) {
            IP_REGEX.find(fallbackHtml)?.let { ip = it.groupValues[1] }
            MAC_REGEX.find(fallbackHtml)?.let { mac = it.groupValues[1] }
        }
        val cleanMac = mac.replace(":", "").replace("-", "").ifBlank { "000000000000" }
        return ip to cleanMac
    }

    fun classifyRejection(resultJson: JSONObject): String {
        val joined = listOf("msg", "message", "error", "error_msg")
            .mapNotNull { key -> resultJson.opt(key)?.toString() }
            .joinToString(" ")
        val decoded = try {
            URLDecoder.decode(joined, StandardCharsets.UTF_8.name())
        } catch (_: Exception) {
            joined
        }
        for ((regex, reason) in REJECTION_RULES) {
            if (regex.containsMatchIn(decoded)) return reason
        }
        return "学校拒绝登录，未提供可识别的原因，请用学校网页核对"
    }

    fun buildStatusPath(v: Int = RANDOM.nextInt(10000) + 500): String =
        "/drcom/chkstatus?callback=dr1003&v=$v"

    fun buildLoginPath(
        user: String,
        password: String,
        carrier: Carrier,
        ip: String,
        mac: String,
        v: Int = RANDOM.nextInt(10000) + 500
    ): String {
        val needsCarrier = isCarrierSubnet(ip)
        val suffix = if (needsCarrier) carrier.suffix else ""
        if (needsCarrier && suffix.isEmpty()) {
            throw CampusLoginException("宿舍网络需要选择联通或移动")
        }
        val account = user + suffix
        val params = listOf(
            "c" to "Portal",
            "a" to "login",
            "callback" to "dr1003",
            "login_method" to "1",
            "user_account" to account,
            "user_password" to password,
            "wlan_user_ip" to ip,
            "wlan_user_ipv6" to "",
            "wlan_user_mac" to mac,
            "wlan_ac_ip" to "",
            "wlan_ac_name" to "",
            "jsVersion" to "3.3.3",
            "v" to v.toString()
        )
        val query = params.joinToString("&") { (k, value) ->
            "${percentEncode(k)}=${percentEncode(value)}"
        }
        return "/eportal/?$query"
    }

    fun isPortalRedirectBody(body: String): Boolean {
        return PORTAL_HINT_REGEX.containsMatchIn(body) ||
            body.contains("http-equiv=\"refresh\"", ignoreCase = true) ||
            body.contains("http-equiv='refresh'", ignoreCase = true)
    }

    fun isPortalRedirectLocation(location: String): Boolean =
        PORTAL_HINT_REGEX.containsMatchIn(location)

    fun credentialFingerprint(user: String, password: String, carrier: Carrier): String {
        val raw = "$user\u0000$password\u0000${carrier.id}"
        val digest = MessageDigest.getInstance("SHA-256").digest(raw.toByteArray(StandardCharsets.UTF_8))
        return digest.joinToString("") { "%02x".format(it) }
    }

    private fun percentEncode(value: String): String =
        URLEncoder.encode(value, StandardCharsets.UTF_8.name()).replace("+", "%20")
}
