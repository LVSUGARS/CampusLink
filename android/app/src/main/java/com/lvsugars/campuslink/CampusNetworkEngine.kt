package com.lvsugars.campuslink

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import android.os.Build
import android.os.PowerManager
import android.Manifest
import android.content.pm.PackageManager
import androidx.core.content.ContextCompat
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.InetAddress
import java.net.URL
import java.nio.charset.Charset
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.zip.GZIPInputStream
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLHandshakeException
import javax.net.ssl.SSLPeerUnverifiedException

data class WifiSnapshot(
    val connected: Boolean,
    val network: Network?,
    val ssid: String,
    val signalPercent: Int,
    val ipv4: String,
    val gateway: String
)

data class RouteSnapshot(
    val vpnActive: Boolean,
    val proxyActive: Boolean,
    val detail: String
)

data class DiagItem(
    val code: String,
    val title: String,
    val level: String, // ok | info | warn
    val message: String,
    val actionLabel: String? = null,
    val settingsAction: String? = null
)

data class NetworkSnapshot(
    val tone: String = "working", // ok | vpn | working | warn | danger
    val headline: String = "正在检测网络",
    val message: String = "正在获取网络状态…",
    val wifi: WifiSnapshot = WifiSnapshot(false, null, "", 0, "", ""),
    val portalStatus: String = "检测中",
    val internetStatus: String = "检测中",
    val route: RouteSnapshot = RouteSnapshot(false, false, "系统直连"),
    val dnsMs: Int? = null,
    val dnsOk: Boolean? = null,
    val latencyMs: Int? = null,
    val probes: InternetCheck? = null,
    val checkedAt: String = "—",
    val pausedReason: String = "",
    val busy: Boolean = false
)

data class TestLoginResult(
    val ok: Boolean,
    val status: String,
    val message: String
)

data class DnsBenchmarkItem(
    val name: String,
    val ip: String,
    val dohHost: String,
    val ms: Int?
)

class CampusNetworkEngine(private val context: Context) {
    private val appContext = context.applicationContext
    private val cm = appContext.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
    private val wm = appContext.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
    private val store = SecureStore(appContext)
    private val probeMutex = Mutex()

    @Suppress("DEPRECATION")
    fun inspectWifi(): WifiSnapshot {
        val allNetworks = cm.allNetworks
        val wifiNet = allNetworks.firstOrNull { net ->
            val caps = cm.getNetworkCapabilities(net)
            caps != null &&
                caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) &&
                !caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
        } ?: return WifiSnapshot(false, null, "", 0, "", "")

        val linkProps = cm.getLinkProperties(wifiNet)
        val ipv4 = linkProps?.linkAddresses
            ?.mapNotNull { it.address as? Inet4Address }
            ?.firstOrNull { !it.isLoopbackAddress }
            ?.hostAddress
            .orEmpty()
        val gateway = linkProps?.routes
            ?.firstOrNull { it.isDefaultRoute && it.gateway is Inet4Address }
            ?.gateway?.hostAddress
            .orEmpty()

        var rawSsid = ""
        var signalPercent = 0
        try {
            val caps = cm.getNetworkCapabilities(wifiNet)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                val info = caps?.transportInfo as? android.net.wifi.WifiInfo
                if (info != null) {
                    rawSsid = info.ssid.orEmpty()
                    signalPercent = rssiToPercent(info.rssi)
                }
            }
            if (rawSsid.isBlank() || rawSsid == "<unknown ssid>") {
                val info = wm.connectionInfo
                if (info != null) {
                    rawSsid = info.ssid.orEmpty()
                    if (signalPercent == 0) signalPercent = rssiToPercent(info.rssi)
                }
            }
        } catch (_: SecurityException) {
            // 未授予位置权限时仍可通过校内特征识别校园网
        }

        val cleaned = rawSsid.trim().removeSurrounding("\"")
            .takeUnless { it.equals("<unknown ssid>", ignoreCase = true) || it == "0x" }
            .orEmpty()

        return WifiSnapshot(
            connected = true,
            network = wifiNet,
            ssid = cleaned,
            signalPercent = signalPercent.coerceIn(0, 100),
            ipv4 = ipv4,
            gateway = gateway
        )
    }

    @Suppress("DEPRECATION")
    fun inspectRoute(): RouteSnapshot {
        val vpn = cm.allNetworks.any { net ->
            cm.getNetworkCapabilities(net)?.hasTransport(NetworkCapabilities.TRANSPORT_VPN) == true
        }
        val proxyHost = System.getProperty("http.proxyHost").orEmpty()
        val proxyPort = System.getProperty("http.proxyPort").orEmpty()
        val proxy = proxyHost.isNotBlank() && proxyPort.isNotBlank()
        val detail = when {
            vpn -> "VPN 隧道已开启（校内认证直连 Wi-Fi）"
            proxy -> "系统代理已启用（$proxyHost:$proxyPort）"
            else -> "系统直连"
        }
        return RouteSnapshot(vpnActive = vpn, proxyActive = proxy, detail = detail)
    }

    fun checkDns(): Pair<Boolean, Int?> {
        for (host in listOf("www.msftconnecttest.com", "connect.rom.miui.com")) {
            val started = System.nanoTime()
            try {
                InetAddress.getByName(host)
                val ms = ((System.nanoTime() - started) / 1_000_000L).toInt().coerceAtLeast(1)
                return true to ms
            } catch (_: Exception) {
                continue
            }
        }
        return false to null
    }

    private fun openOnWifi(wifiNetwork: Network, url: URL): HttpURLConnection {
        // 强制走物理 Wi-Fi 网络，绕过手机 VPN/代理访问校内认证网关
        return (wifiNetwork.openConnection(url) as HttpURLConnection).apply {
            connectTimeout = 5000
            readTimeout = 5000
            instanceFollowRedirects = false
            useCaches = false
        }
    }

    fun portalRequest(wifiNetwork: Network, path: String, port: Int = 80, host: String = CampusProtocol.PORTAL_HOST): String {
        val scheme = if (port == 443) "https" else "http"
        val url = URL("$scheme://$host:$port$path")
        val conn = openOnWifi(wifiNetwork, url)
        conn.setRequestProperty("Referer", "$scheme://$host/")
        conn.setRequestProperty("Cache-Control", "no-cache")
        conn.setRequestProperty("User-Agent", "CampusLink-Android/1.1")
        return try {
            val code = conn.responseCode
            if (code != 200) throw IOException("认证服务不可用 (HTTP $code)")
            val stream = conn.inputStream
            val rawBytes = ByteArrayOutputStream().use { out ->
                val buf = ByteArray(8192)
                var total = 0
                while (total < 512_000) {
                    val n = stream.read(buf)
                    if (n <= 0) break
                    out.write(buf, 0, n)
                    total += n
                }
                out.toByteArray()
            }
            val data = if (rawBytes.size >= 2 && rawBytes[0] == 0x1f.toByte() && rawBytes[1] == 0x8b.toByte()) {
                GZIPInputStream(rawBytes.inputStream()).readBytes()
            } else {
                rawBytes
            }
            val utf8 = String(data, Charsets.UTF_8)
            if (utf8.contains('\uFFFD')) {
                runCatching { String(data, Charset.forName("GB18030")) }.getOrDefault(utf8)
            } else {
                utf8
            }
        } finally {
            conn.disconnect()
        }
    }

    fun queryPortalStatus(wifiNetwork: Network, port: Int = 80, host: String = CampusProtocol.PORTAL_HOST): JSONObject {
        val raw = portalRequest(wifiNetwork, CampusProtocol.buildStatusPath(), port, host)
        return CampusProtocol.parseJsonp(raw)
    }

    fun checkPortalHttps(wifiNetwork: Network, host: String = CampusProtocol.PORTAL_HOST): Pair<JSONObject?, String> {
        return try {
            queryPortalStatus(wifiNetwork, 443, host) to "HTTPS 校验通过"
        } catch (_: SSLHandshakeException) {
            null to "HTTPS 证书校验失败"
        } catch (_: SSLPeerUnverifiedException) {
            null to "HTTPS 证书校验失败"
        } catch (_: Exception) {
            null to "HTTPS 认证接口不可用"
        }
    }

    fun verifyCampusSignature(wifiNetwork: Network, port: Int = 80, host: String = CampusProtocol.PORTAL_HOST): Boolean {
        return try {
            portalRequest(wifiNetwork, "/a41.js", port, host).contains(CampusProtocol.PORTAL_SIGNATURE)
        } catch (_: Exception) {
            false
        }
    }

    fun performLogin(wifiNetwork: Network, statusJson: JSONObject, config: CampusConfig): Boolean {
        if (CampusProtocol.isPortalAuthenticated(statusJson)) return true
        val host = config.effectivePortalHost
        val (secureJson, tlsReason) = checkPortalHttps(wifiNetwork, host)
        val activeData = if (secureJson != null) {
            if (CampusProtocol.isPortalAuthenticated(secureJson)) return true
            secureJson
        } else {
            if (!config.allowHttp) {
                throw CampusLoginException("${tlsReason}，未发送密码。请查看「账号与网络」")
            }
            statusJson
        }
        val pagePort = if (secureJson != null) 443 else 80
        var (ip, mac) = CampusProtocol.extractIpAndMac(activeData, null)
        if (!CampusProtocol.isValidPrivateIpv4(ip)) {
            val html = portalRequest(wifiNetwork, "/", pagePort, host)
            val fallback = CampusProtocol.extractIpAndMac(activeData, html)
            ip = fallback.first
            mac = fallback.second
        }
        if (!CampusProtocol.isValidPrivateIpv4(ip)) {
            throw IOException("缺少校内私网地址")
        }
        if (config.campusId == "njts-pukou" && !verifyCampusSignature(wifiNetwork, pagePort, host)) {
            throw IOException("未识别南京铁道职业技术学院认证页")
        }
        val loginPort = if (secureJson != null) 443 else 801
        val loginPath = CampusProtocol.buildLoginPath(
            user = config.user,
            password = config.password,
            carrier = config.carrier,
            ip = ip,
            mac = mac
        )
        val raw = portalRequest(wifiNetwork, loginPath, loginPort, host)
        val res = CampusProtocol.parseJsonp(raw)
        val okFlag = res.opt("result")?.toString()?.lowercase(Locale.ROOT)
        if (okFlag != "1" && okFlag != "ok") {
            throw CampusLoginException(CampusProtocol.classifyRejection(res))
        }
        return true
    }

    fun checkInternet(): Pair<InternetCheck, Int?> {
        val results = mutableListOf<ProbeResult>()
        var measuredMs: Int? = null

        for (spec in CampusProtocol.PROBES) {
            val started = System.nanoTime()
            val single = probeSingle(spec)
            results.add(single)
            if (single.state == "ok") {
                measuredMs = ((System.nanoTime() - started) / 1_000_000L).toInt().coerceAtLeast(1)
                val degraded = results.size > 1
                return InternetCheck(
                    ok = true,
                    state = "ok",
                    used = spec.id,
                    degraded = degraded,
                    redirect = false,
                    detail = if (degraded) "备用外网探测通过（主探测受限）" else "多源外网访问正常",
                    results = results
                ) to measuredMs
            }
        }

        if (results.any { it.state == "redirect" }) {
            val portalHit = results.any { it.portalRedirect }
            return InternetCheck(
                ok = false,
                state = "redirect",
                used = "",
                degraded = false,
                redirect = true,
                detail = if (portalHit) "外网请求被重定向至认证页" else "外网请求被重定向",
                results = results
            ) to null
        }

        if (results.any { it.state == "abnormal" }) {
            return InternetCheck(
                ok = false,
                state = "abnormal",
                used = "",
                degraded = false,
                redirect = false,
                detail = "外网返回异常响应",
                results = results
            ) to null
        }

        return InternetCheck(
            ok = false,
            state = "failed",
            used = "",
            degraded = false,
            redirect = false,
            detail = "主备外网探测均失败",
            results = results
        ) to null
    }

    private fun probeSingle(spec: ProbeSpec): ProbeResult {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(spec.url).openConnection() as HttpURLConnection).apply {
                connectTimeout = 3500
                readTimeout = 3500
                instanceFollowRedirects = false
                useCaches = false
                setRequestProperty("Cache-Control", "no-cache")
                setRequestProperty("User-Agent", "CampusLink-Android/1.1")
            }
            val code = conn.responseCode
            val location = conn.getHeaderField("Location").orEmpty()
            if (code in listOf(301, 302, 303, 307, 308)) {
                val hit = CampusProtocol.isPortalRedirectLocation(location)
                return ProbeResult(spec.id, spec.label, "redirect", if (hit) "重定向至认证页" else "HTTP $code 重定向", hit)
            }
            val body = runCatching {
                val stream = if (code in 200..299) conn.inputStream else conn.errorStream
                stream?.bufferedReader()?.readText()?.take(2048).orEmpty()
            }.getOrDefault("")

            if (code == spec.expectedCode && (spec.expectedBody.isEmpty() || body.trim() == spec.expectedBody)) {
                ProbeResult(spec.id, spec.label, "ok", "访问正常")
            } else if (CampusProtocol.isPortalRedirectBody(body)) {
                ProbeResult(spec.id, spec.label, "redirect", "返回认证页内容", true)
            } else {
                ProbeResult(spec.id, spec.label, "abnormal", "HTTP $code 异常响应")
            }
        } catch (_: Exception) {
            ProbeResult(spec.id, spec.label, "error", "超时或不可达")
        } finally {
            conn?.disconnect()
        }
    }

    private fun isTargetCampusWifi(wifi: WifiSnapshot, config: CampusConfig): Boolean {
        if (!wifi.connected || wifi.network == null) return false
        if (wifi.ssid.isNotBlank()) {
            return wifi.ssid in config.allowedSsids
        }
        // 免定位权限模式：通过校内认证网关特征识别
        return config.allowPortalFingerprint && verifyCampusSignature(wifi.network, 80)
    }

    suspend fun probe(manualRepair: Boolean = false, checkOnly: Boolean = false): NetworkSnapshot =
        withContext(Dispatchers.IO) {
            probeMutex.withLock {
                val config = store.loadConfig()
                if (manualRepair) {
                    store.clearAuthPause()
                }
                val wifi = inspectWifi()
                val route = inspectRoute()
                val nowStr = SimpleDateFormat("HH:mm:ss", Locale.CHINA).format(Date())

                if (!wifi.connected || wifi.network == null) {
                    return@withLock NetworkSnapshot(
                        tone = "danger",
                        headline = "Wi-Fi 未连接",
                        message = "当前未连接到 Wi-Fi。请在系统设置连接 NTY 或宿舍 Wi-Fi 后重试。",
                        wifi = wifi,
                        portalStatus = "未检测",
                        internetStatus = "未检测",
                        route = route,
                        checkedAt = nowStr
                    )
                }

                val allowed = isTargetCampusWifi(wifi, config)
                var portalStatus = if (allowed) "检测中" else "范围外"
                var pausedReason = store.isPausedFor(config).orEmpty()
                var loginNote = ""

                if (allowed) {
                    try {
                        val statusJson = queryPortalStatus(wifi.network, 80)
                        if (CampusProtocol.isPortalAuthenticated(statusJson)) {
                            portalStatus = "已认证"
                            store.clearAuthPause()
                            pausedReason = ""
                        } else {
                            portalStatus = "未认证"
                            val shouldAttempt = !checkOnly &&
                                config.user.isNotBlank() &&
                                config.password.isNotBlank() &&
                                (manualRepair || (config.autoLogin && pausedReason.isEmpty()))
                            if (shouldAttempt) {
                                try {
                                    performLogin(wifi.network, statusJson, config)
                                    val after = queryPortalStatus(wifi.network, 80)
                                    if (CampusProtocol.isPortalAuthenticated(after)) {
                                        portalStatus = "已认证"
                                        store.clearAuthPause()
                                        pausedReason = ""
                                        loginNote = "校园网认证成功"
                                    }
                                } catch (err: CampusLoginException) {
                                    pausedReason = err.message ?: "认证被拒绝"
                                    store.saveAuthPause(config, pausedReason)
                                }
                            }
                        }
                    } catch (_: Exception) {
                        portalStatus = "无法确认"
                    }
                }

                val (net, latencyMs) = checkInternet()
                val (dnsOk, dnsMs) = if (net.ok) (true to null) else checkDns()
                val indeterminate = allowed && portalStatus == "无法确认" && !net.ok && !net.redirect

                val internetStatus = when {
                    net.ok -> "可访问"
                    net.redirect -> "重定向至认证页"
                    indeterminate -> "无法判断"
                    else -> "检测失败"
                }

                val (tone, headline, message) = when {
                    !allowed -> Triple(
                        if (net.ok) "ok" else "warn",
                        if (net.ok) "非校园网 · 已联网" else "当前 Wi-Fi 不在列表",
                        "已连接 ${wifi.ssid.ifBlank { "未知 Wi-Fi" }}，不在允许的校园网列表中，已跳过自动认证。"
                    )
                    portalStatus == "未认证" && config.user.isBlank() -> Triple(
                        "warn",
                        "校园网待认证",
                        "请先在「账号与网络」填写学号和密码，或手动打开校园认证页登录。"
                    )
                    portalStatus == "未认证" && pausedReason.isNotEmpty() -> Triple(
                        "danger",
                        "认证被拒绝（已暂停）",
                        "$pausedReason。重启应用也不会重复提交，请核对账号后重试。"
                    )
                    portalStatus == "未认证" -> Triple(
                        "warn",
                        "校园网待认证",
                        "已连入校园网，但尚未完成认证，点击「立即重连」一键登录。"
                    )
                    indeterminate -> Triple(
                        "warn",
                        "暂时无法判断故障来源",
                        "校内认证接口和外网探测均未取得明确回复。请检查浏览器能否打开网页、VPN 设置或运行链路诊断。"
                    )
                    !net.ok && route.vpnActive -> Triple(
                        "danger",
                        "校内已认证 · VPN 外网异常",
                        "物理 Wi-Fi 校内认证已通过，但当前 VPN 路径外网探测未通过，请检查 VPN 节点或分流规则。"
                    )
                    !net.ok -> Triple(
                        "danger",
                        "外网检测失败",
                        "校内已认证，但多源外网探测未通过。请前往「链路诊断」核对 DNS 与系统网络设置。"
                    )
                    route.vpnActive -> Triple(
                        "vpn",
                        "网络畅通 · VPN 已接管",
                        "物理 Wi-Fi 校内认证正常，系统外网经 VPN 隧道访问顺畅。"
                    )
                    net.degraded -> Triple(
                        "warn",
                        "可以正常上网（探测受限）",
                        "主探测地址暂时不可用，但独立备用外网访问正常，未触发重登。"
                    )
                    else -> Triple(
                        "ok",
                        "全链路已就绪",
                        loginNote.ifBlank { "校园网认证与多源外网检测均正常。" }
                    )
                }

                NetworkSnapshot(
                    tone = tone,
                    headline = headline,
                    message = message,
                    wifi = wifi,
                    portalStatus = portalStatus,
                    internetStatus = internetStatus,
                    route = route,
                    dnsMs = dnsMs,
                    dnsOk = dnsOk,
                    latencyMs = latencyMs,
                    probes = net,
                    checkedAt = nowStr,
                    pausedReason = pausedReason,
                    busy = false
                )
            }
        }

    suspend fun testAutoLogin(draft: CampusConfig): TestLoginResult = withContext(Dispatchers.IO) {
        probeMutex.withLock {
            if (draft.allowedSsids.isEmpty() && !draft.allowPortalFingerprint) {
                return@withLock TestLoginResult(false, "NO_TARGET", "请至少勾选 NTY、填写宿舍 Wi-Fi 或开启免定位内网识别。")
            }
            if (draft.user.contains("@")) {
                return@withLock TestLoginResult(false, "INVALID_USER", "学号无需填写 @ 后缀，程序会按运营商自动适配。")
            }
            if (draft.user.isBlank() && draft.password.isBlank()) {
                return@withLock TestLoginResult(true, "WIFI_ONLY", "当前未填写学号和密码，不会向学校提交凭据。")
            }
            if (draft.user.isBlank() || draft.password.isBlank()) {
                return@withLock TestLoginResult(false, "INCOMPLETE", "请同时填写学号和密码后再测试自动登录。")
            }
            val wifi = inspectWifi()
            if (!wifi.connected || wifi.network == null) {
                return@withLock TestLoginResult(false, "NO_WIFI", "当前未连接 Wi-Fi，请先连接 NTY 或宿舍网络。")
            }
            if (!isTargetCampusWifi(wifi, draft)) {
                return@withLock TestLoginResult(false, "WRONG_WIFI", "当前网络不在信任的校园 Wi-Fi 范围内，已阻止提交。")
            }
            val statusJson = try {
                queryPortalStatus(wifi.network, 80)
            } catch (_: Exception) {
                return@withLock TestLoginResult(false, "PORTAL_UNREACHABLE", "无法连接 192.168.138.198 认证接口，请确认已接入校园网。")
            }
            if (CampusProtocol.isPortalAuthenticated(statusJson)) {
                return@withLock TestLoginResult(
                    false,
                    "ALREADY_ONLINE",
                    "当前已认证，尚未验证新密码。程序不会主动注销现有会话，也不会将在线状态误报为新密码验证成功。"
                )
            }
            val (secureJson, tlsReason) = checkPortalHttps(wifi.network)
            if (secureJson == null && !draft.allowHttp) {
                return@withLock TestLoginResult(false, "HTTPS_BLOCKED", "${tlsReason}，未授权 HTTP 明文登录，已阻止发送密码。")
            }
            return@withLock try {
                performLogin(wifi.network, statusJson, draft)
                val after = queryPortalStatus(wifi.network, 80)
                val authed = CampusProtocol.isPortalAuthenticated(after)
                val (net, _) = checkInternet()
                when {
                    authed && net.ok -> {
                        store.clearAuthPause()
                        TestLoginResult(true, "PASS", "测试自动登录成功：已完成校内认证且多源外网校验通过。")
                    }
                    authed -> TestLoginResult(false, "AUTHED_NO_NET", "校内认证已通过，但外网检测未通过，请核对 DNS 或 VPN。")
                    else -> TestLoginResult(false, "NOT_AUTHED", "提交后学校仍返回未认证，请核对学号、密码和运营商。")
                }
            } catch (e: CampusLoginException) {
                TestLoginResult(false, "REJECTED", e.message ?: "学校拒绝登录")
            } catch (_: Exception) {
                TestLoginResult(false, "ERROR", "登录请求未完成，请确认 Wi-Fi 稳定后重试。")
            }
        }
    }

    suspend fun runDiagnostics(): List<DiagItem> = withContext(Dispatchers.IO) {
        val wifi = inspectWifi()
        val route = inspectRoute()
        val (dnsOk, dnsMs) = checkDns()
        val (net, latency) = checkInternet()
        val pm = appContext.getSystemService(Context.POWER_SERVICE) as PowerManager
        val batteryIgnored = pm.isIgnoringBatteryOptimizations(appContext.packageName)
        val hasLocation = ContextCompat.checkSelfPermission(
            appContext,
            Manifest.permission.ACCESS_FINE_LOCATION
        ) == PackageManager.PERMISSION_GRANTED

        val portalItem = if (wifi.connected && wifi.network != null) {
            try {
                val st = queryPortalStatus(wifi.network, 80)
                if (CampusProtocol.isPortalAuthenticated(st)) {
                    DiagItem("MOD-03 PORTAL", "校内认证状态", "ok", "192.168.138.198 返回已认证")
                } else {
                    DiagItem("MOD-03 PORTAL", "校内认证状态", "warn", "校内接口返回未认证，需要登录")
                }
            } catch (_: Exception) {
                DiagItem("MOD-03 PORTAL", "校内认证状态", "info", "未检测到校内认证网关（可能不在校园网）")
            }
        } else {
            DiagItem("MOD-03 PORTAL", "校内认证状态", "info", "请先连接 Wi-Fi")
        }

        val tlsItem = if (wifi.connected && wifi.network != null) {
            val (secure, reason) = checkPortalHttps(wifi.network)
            DiagItem(
                "MOD-04 TLS",
                "学校 HTTPS 证书",
                if (secure != null) "ok" else "info",
                reason
            )
        } else {
            DiagItem("MOD-04 TLS", "学校 HTTPS 证书", "info", "未连接校园网，跳过检测")
        }

        listOf(
            DiagItem(
                "MOD-01 WIFI",
                "Wi-Fi 物理连接",
                if (wifi.connected) "ok" else "warn",
                if (wifi.connected) "已连接 ${wifi.ssid.ifBlank { "WLAN（未授定位）" }} · 信号 ${wifi.signalPercent}%" else "未连接 Wi-Fi",
                actionLabel = "Wi-Fi 设置",
                settingsAction = "wifi"
            ),
            DiagItem(
                "MOD-02 IPV4",
                "IPv4 地址与网关",
                if (wifi.ipv4.isNotBlank()) "ok" else "warn",
                if (wifi.ipv4.isNotBlank()) "${wifi.ipv4} · 网关 ${wifi.gateway.ifBlank { "未知" }}" else "未获取到有效 IPv4 地址",
                actionLabel = "网络设置",
                settingsAction = "wireless"
            ),
            portalItem,
            tlsItem,
            DiagItem(
                "MOD-05 DNS",
                "系统域名解析",
                if (dnsOk) "ok" else "warn",
                if (dnsOk) "解析正常（${dnsMs ?: 0} ms）" else "域名解析失败，建议核对私人 DNS",
                actionLabel = "网络设置",
                settingsAction = "wireless"
            ),
            DiagItem(
                "MOD-06 ROUTE",
                "VPN 与代理路径",
                if (route.vpnActive || route.proxyActive) "info" else "ok",
                route.detail,
                actionLabel = "VPN 设置",
                settingsAction = "vpn"
            ),
            DiagItem(
                "MOD-07 EGRESS",
                "多源外网连通",
                if (net.ok) (if (net.degraded) "info" else "ok") else "warn",
                if (net.ok) "${net.detail}（${latency ?: 0} ms）" else net.detail
            ),
            DiagItem(
                "MOD-08 SYSTEM",
                "权限与后台保活",
                if (batteryIgnored) "ok" else "info",
                "位置权限：${if (hasLocation) "已授" else "未授（可用内网特征识别）"} · 电池优化：${if (batteryIgnored) "已放行" else "受系统限制"}",
                actionLabel = "放行保活",
                settingsAction = "battery"
            )
        )
    }

    suspend fun benchmarkDns(): List<DnsBenchmarkItem> = withContext(Dispatchers.IO) {
        val presets = listOf(
            Triple("阿里 DNS", "223.5.5.5", "dns.alidns.com"),
            Triple("腾讯 DNSPod", "119.29.29.29", "dot.pub"),
            Triple("114 DNS", "114.114.114.114", "114.114.114.114"),
            Triple("Cloudflare", "1.1.1.1", "1dot1dot1dot1.cloudflare-dns.com")
        )
        presets.map { (name, ip, doh) ->
            DnsBenchmarkItem(name, ip, doh, probeUdpDns(ip))
        }.sortedWith(compareBy({ it.ms == null }, { it.ms ?: Int.MAX_VALUE }))
    }

    private fun probeUdpDns(serverIp: String): Int? {
        val samples = mutableListOf<Int>()
        val query = byteArrayOf(
            0x12, 0x34, 0x01, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x03, 'w'.code.toByte(), 'w'.code.toByte(), 'w'.code.toByte(),
            0x05, 'b'.code.toByte(), 'a'.code.toByte(), 'i'.code.toByte(), 'd'.code.toByte(), 'u'.code.toByte(),
            0x03, 'c'.code.toByte(), 'o'.code.toByte(), 'm'.code.toByte(),
            0x00, 0x00, 0x01, 0x00, 0x01
        )
        repeat(2) {
            try {
                java.net.DatagramSocket().use { sock ->
                    sock.soTimeout = 1200
                    val addr = InetAddress.getByName(serverIp)
                    val start = System.nanoTime()
                    sock.send(java.net.DatagramPacket(query, query.size, addr, 53))
                    val buf = ByteArray(512)
                    val resp = java.net.DatagramPacket(buf, buf.size)
                    sock.receive(resp)
                    if (resp.length >= 12 && buf[0] == 0x12.toByte() && buf[1] == 0x34.toByte()) {
                        samples += ((System.nanoTime() - start) / 1_000_000L).toInt().coerceAtLeast(1)
                    }
                }
            } catch (_: Exception) {
            }
        }
        return if (samples.isEmpty()) null else samples.average().toInt().coerceAtLeast(1)
    }

    private fun rssiToPercent(rssi: Int): Int {
        if (rssi <= -100) return 0
        if (rssi >= -50) return 100
        return 2 * (rssi + 100)
    }
}
