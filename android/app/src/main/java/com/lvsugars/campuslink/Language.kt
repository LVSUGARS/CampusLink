package com.lvsugars.campuslink

import android.content.Context
import androidx.compose.runtime.Composable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import org.json.JSONObject

// Display only. Keep network states, carrier IDs and stored credentials in their original form.
internal class Language private constructor(private val context: Context) {
    private val prefs = context.getSharedPreferences("appearance", Context.MODE_PRIVATE)
    var english by mutableStateOf(prefs.getBoolean("english", false))
        private set

    private val strings by lazy {
        JSONObject(context.assets.open("en.json").bufferedReader().use { it.readText() })
    }

    fun select(enabled: Boolean) {
        prefs.edit().putBoolean("english", enabled).apply()
        english = enabled
    }

    fun text(source: String): String = if (english) translate(source, strings) else source

    companion object {
        @Volatile private var instance: Language? = null
        fun of(context: Context): Language = instance ?: synchronized(this) {
            instance ?: Language(context.applicationContext).also { instance = it }
        }

        private val signal = Regex("""已连接 (.+) · 信号 (\d+%)""")
        private val http = Regex("""(HTTP \d+) (.+)""")
        private val duration = Regex("""(解析正常|域名解析正常)（(.+)）""")
        private val checks = Regex("""(\d+) 项需要核对""")
        private val untrusted = Regex("""已连接 (.+)，不在允许的校园网列表中，已跳过自动认证。""")
        private const val pause = "。重启应用也不会重复提交，请核对账号后重试。"
        private const val insecure = "，未授权 HTTP 明文登录，已阻止发送密码。"
        private const val tlsError = "，未发送密码。请查看「账号与网络」"

        internal fun translate(s: String, catalog: JSONObject): String {
            if (catalog.has(s)) return catalog.getString(s)
            if (s.none { it in '一'..'鿿' }) return s
            fun part(value: String) = translate(value, catalog)
            signal.matchEntire(s)?.destructured?.let { (name, percent) ->
                return "Connected to " + (if (name == "WLAN（未授定位）") part(name) else name) + " · Signal $percent"
            }
            untrusted.matchEntire(s)?.destructured?.let { (name) ->
                return "Connected to " + (if (name == "未知 Wi-Fi") part(name) else name) + ". Network not trusted. Auto sign-in skipped."
            }
            checks.matchEntire(s)?.destructured?.let { (n) ->
                return when (n) {
                    "0" -> "All checks passed"
                    "1" -> "1 item to review"
                    else -> "$n items to review"
                }
            }
            duration.matchEntire(s)?.let { return "DNS lookup passed (" + it.groupValues[2] + ")" }
            http.matchEntire(s)?.destructured?.let { (code, message) -> return code + " " + part(message) }
            return when {
                '\n' in s -> s.lines().joinToString("\n", transform = ::part)
                " · " in s -> {
                    // A network event can have a two-part headline followed by its message.
                    val fields = s.split(" · ", limit = 3)
                    val headline = fields.take(2).joinToString(" · ")
                    if (fields.size == 3 && catalog.has(headline)) {
                        part(headline) + " · " + part(fields.last().trim())
                    } else {
                        part(fields.first().trim()) + " · " + part(s.substringAfter(" · ").trim())
                    }
                }
                s.startsWith("切换主题，当前为") -> "Change theme. Current theme: " + part(s.substringAfter("当前为"))
                s.startsWith("测试自动登录：[") -> "Sign-in test · " + part(s.substringAfter("] "))
                s.startsWith("HTTPS 检测：") -> "HTTPS test · " + part(s.substringAfter("："))
                s.startsWith("系统代理已启用（") -> "System proxy (" + s.substringAfter("（").removeSuffix("）") + ")"
                s.startsWith("认证服务不可用 (") -> "Sign-in unavailable (" + s.substringAfter("(")
                s.startsWith("网关 ") -> "Gateway " + part(s.substringAfter(" "))
                s.startsWith("检测于 ") -> "Checked at " + s.substringAfter(" ")
                s.startsWith("延迟 ") -> "Latency " + s.substringAfter(" ")
                s.startsWith("位置权限：") -> "Location access: " + part(s.substringAfter("："))
                s.startsWith("电池优化：") -> "Battery optimization: " + part(s.substringAfter("："))
                s.endsWith(pause) -> part(s.removeSuffix(pause)) + ". Retries stay paused after restart. Check your account and retry."
                s.endsWith(insecure) -> part(s.removeSuffix(insecure)) + ". HTTP is disabled. No password was sent."
                s.endsWith(tlsError) -> part(s.removeSuffix(tlsError)) + ". No password was sent. See Account & Wi-Fi."
                else -> s
            }
        }
    }
}

internal val LocalLanguage = compositionLocalOf<Language> { error("Language provider missing") }

@Composable
internal fun ui(text: String) = LocalLanguage.current.text(text)
