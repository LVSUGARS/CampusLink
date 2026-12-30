package com.lvsugars.campuslink

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.nio.charset.StandardCharsets
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

data class CampusConfig(
    val user: String = "",
    val password: String = "",
    val carrier: Carrier = Carrier.UNICOM,
    val campusId: String = "njts-pukou",
    val portalHost: String = CampusProtocol.PORTAL_HOST,
    val allowNty: Boolean = true,
    val dormWifi: String = "",
    val allowPortalFingerprint: Boolean = true,
    val allowHttp: Boolean = false,
    val autoLogin: Boolean = true,
    val guardianEnabled: Boolean = false,
    val notifyOnFailure: Boolean = true,
    val themeMode: ThemeMode = ThemeMode.SYSTEM
) {
    val dormList: List<String>
        get() = parseWifiList(dormWifi).filterNot { it == "NTY" }

    val allowedSsids: List<String>
        get() = buildList {
            if (allowNty) add("NTY")
            dormList.forEach { if (it !in this && size < 12) add(it) }
        }

    fun networkError(): String? = when {
        campusId != "njts-pukou" && portalHost.trim() != effectivePortalHost -> "仅支持私网 IP 或 .edu.cn 校内域名"
        allowedSsids.isEmpty() && !allowPortalFingerprint -> "请至少指定一个校园 Wi-Fi 或启用免定位特征识别"
        else -> null
    }

    fun accountError(): String? = when {
        '@' in user -> "学号无需填写 @ 后缀"
        user.isBlank() != password.isBlank() -> "请同时填写学号和密码，或两项均留空"
        else -> null
    }

    val effectivePortalHost: String
        get() {
            if (campusId == "njts-pukou") return CampusProtocol.PORTAL_HOST
            val cleaned = portalHost.trim()
            if (cleaned.isEmpty() || cleaned.any { it in "/:\\?#@ \t\r\n" }) return CampusProtocol.PORTAL_HOST
            return if (CampusProtocol.isValidPrivateIpv4(cleaned) || cleaned.endsWith(".edu.cn", true) || cleaned.endsWith(".local", true)) {
                cleaned
            } else {
                CampusProtocol.PORTAL_HOST
            }
        }

    companion object {
        private val WIFI_SPLIT = Regex("[,，、;\\n\\r]+")
        fun parseWifiList(raw: String): List<String> =
            raw.split(WIFI_SPLIT).map { it.trim() }.filter { it.isNotEmpty() && it.length <= 32 }.distinct().take(12)
    }
}

data class OutageRecord(
    val startEpochSec: Long,
    val endEpochSec: Long,
    val reason: String,
    val result: String
)

data class AuthPauseState(
    val fingerprint: String,
    val reason: String
)

class SecureStore(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    fun needsSetup() = !prefs.contains(KEY_CONFIG_BLOB) && !prefs.getBoolean("setup_skipped", false)

    fun skipSetup() {
        prefs.edit().putBoolean("setup_skipped", true).apply()
    }

    fun loadConfig(): CampusConfig {
        val blob = prefs.getString(KEY_CONFIG_BLOB, null) ?: return CampusConfig()
        return try {
            val json = JSONObject(decrypt(blob))
            CampusConfig(
                user = json.optString("user", ""),
                password = json.optString("password", ""),
                carrier = Carrier.fromId(json.optString("carrier", Carrier.UNICOM.id)),
                campusId = json.optString("campusId", "njts-pukou"),
                portalHost = json.optString("portalHost", CampusProtocol.PORTAL_HOST),
                allowNty = json.optBoolean("allowNty", true),
                dormWifi = json.optString("dormWifi", ""),
                allowPortalFingerprint = json.optBoolean("allowPortalFingerprint", true),
                allowHttp = json.optBoolean("allowHttp", false),
                autoLogin = json.optBoolean("autoLogin", true),
                guardianEnabled = json.optBoolean("guardianEnabled", false),
                notifyOnFailure = json.optBoolean("notifyOnFailure", true),
                themeMode = ThemeMode.fromId(json.optString("themeMode", ThemeMode.DARK.id))
            )
        } catch (_: Exception) {
            CampusConfig()
        }
    }

    fun saveConfig(config: CampusConfig) {
        val json = JSONObject().apply {
            put("user", config.user)
            put("password", config.password)
            put("carrier", config.carrier.id)
            put("campusId", config.campusId)
            put("portalHost", config.portalHost)
            put("allowNty", config.allowNty)
            put("dormWifi", config.dormWifi)
            put("allowPortalFingerprint", config.allowPortalFingerprint)
            put("allowHttp", config.allowHttp)
            put("autoLogin", config.autoLogin)
            put("guardianEnabled", config.guardianEnabled)
            put("notifyOnFailure", config.notifyOnFailure)
            put("themeMode", config.themeMode.id)
        }
        prefs.edit().putString(KEY_CONFIG_BLOB, encrypt(json.toString())).apply()
    }

    fun loadAuthPause(): AuthPauseState? {
        val fp = prefs.getString(KEY_PAUSE_FP, null) ?: return null
        val reason = prefs.getString(KEY_PAUSE_REASON, null) ?: return null
        return AuthPauseState(fp, reason)
    }

    fun saveAuthPause(config: CampusConfig, reason: String) {
        if (config.user.isBlank()) return
        val fp = CampusProtocol.credentialFingerprint(config.user, config.password, config.carrier)
        prefs.edit()
            .putString(KEY_PAUSE_FP, fp)
            .putString(KEY_PAUSE_REASON, reason)
            .apply()
    }

    fun clearAuthPause() {
        prefs.edit().remove(KEY_PAUSE_FP).remove(KEY_PAUSE_REASON).apply()
    }

    fun isPausedFor(config: CampusConfig): String? {
        if (config.user.isBlank()) return null
        val saved = loadAuthPause() ?: return null
        val fp = CampusProtocol.credentialFingerprint(config.user, config.password, config.carrier)
        return if (saved.fingerprint == fp) saved.reason else null
    }

    fun loadOutages(nowSec: Long = System.currentTimeMillis() / 1000L): List<OutageRecord> {
        val raw = prefs.getString(KEY_OUTAGES, null) ?: return emptyList()
        val cutoff = nowSec - 30L * 86400L
        return try {
            val arr = JSONArray(raw)
            buildList {
                for (i in 0 until arr.length()) {
                    val obj = arr.getJSONObject(i)
                    val end = obj.optLong("end", 0L)
                    if (end >= cutoff) {
                        add(
                            OutageRecord(
                                startEpochSec = obj.optLong("start", end),
                                endEpochSec = end,
                                reason = obj.optString("reason", "连接中断"),
                                result = obj.optString("result", "已恢复")
                            )
                        )
                    }
                }
            }.take(50)
        } catch (_: Exception) {
            emptyList()
        }
    }

    fun appendOutage(record: OutageRecord) {
        val nowSec = System.currentTimeMillis() / 1000L
        val existing = loadOutages(nowSec)
        val merged = (listOf(record) + existing).take(50)
        val arr = JSONArray()
        merged.forEach {
            arr.put(
                JSONObject().apply {
                    put("start", it.startEpochSec)
                    put("end", it.endEpochSec)
                    put("reason", it.reason)
                    put("result", it.result)
                }
            )
        }
        prefs.edit().putString(KEY_OUTAGES, arr.toString()).apply()
    }

    fun clearAll() {
        prefs.edit().clear().apply()
    }

    private fun getOrCreateKey(): SecretKey {
        val ks = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
        val existing = ks.getKey(KEY_ALIAS, null) as? SecretKey
        if (existing != null) return existing
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID_KEYSTORE)
        val spec = KeyGenParameterSpec.Builder(
            KEY_ALIAS,
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
        )
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .build()
        generator.init(spec)
        return generator.generateKey()
    }

    private fun encrypt(plainText: String): String {
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        val iv = cipher.iv
        val encrypted = cipher.doFinal(plainText.toByteArray(StandardCharsets.UTF_8))
        val combined = ByteArray(iv.size + encrypted.size)
        System.arraycopy(iv, 0, combined, 0, iv.size)
        System.arraycopy(encrypted, 0, combined, iv.size, encrypted.size)
        return Base64.encodeToString(combined, Base64.NO_WRAP)
    }

    private fun decrypt(encoded: String): String {
        val combined = Base64.decode(encoded, Base64.NO_WRAP)
        val iv = combined.copyOfRange(0, 12)
        val cipherText = combined.copyOfRange(12, combined.size)
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(), GCMParameterSpec(128, iv))
        val plain = cipher.doFinal(cipherText)
        return String(plain, StandardCharsets.UTF_8)
    }

    companion object {
        private const val PREFS_NAME = "campuslink_secure_prefs"
        private const val ANDROID_KEYSTORE = "AndroidKeyStore"
        private const val KEY_ALIAS = "CampusLinkMasterKeyV1"
        private const val TRANSFORMATION = "AES/GCM/NoPadding"
        private const val KEY_CONFIG_BLOB = "config_v1"
        private const val KEY_PAUSE_FP = "auth_pause_fp"
        private const val KEY_PAUSE_REASON = "auth_pause_reason"
        private const val KEY_OUTAGES = "outages_v1"
    }
}
