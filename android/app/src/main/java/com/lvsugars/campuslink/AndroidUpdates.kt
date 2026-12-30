package com.lvsugars.campuslink

import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

internal object AndroidUpdates {
    const val releases = "https://github.com/LVSUGARS/CampusLink/releases"
    private const val endpoint = "https://api.github.com/repos/LVSUGARS/CampusLink/releases/latest"

    data class Result(val message: String, val url: String = releases, val version: String = "")

    fun check(): Result {
        val connection = URL(endpoint).openConnection() as HttpURLConnection
        try {
            connection.connectTimeout = 6000
            connection.readTimeout = 8000
            connection.instanceFollowRedirects = false
            connection.setRequestProperty("User-Agent", "CampusLink-Android")
            check(connection.responseCode == 200)
            val data = connection.inputStream.bufferedReader().use { JSONObject(it.readText()) }
            return parse(data, BuildConfig.VERSION_NAME)
        } finally {
            connection.disconnect()
        }
    }

    fun parse(data: JSONObject, current: String): Result {
        val tag = data.getString("tag_name")
        require(tag.matches(Regex("""v?\d+\.\d+\.\d+""")))
        val version = tag.removePrefix("v")
        val newer = version.split('.').map(String::toInt)
            .zip(current.substringBefore('-').split('.').map(String::toInt))
            .firstOrNull { (a, b) -> a != b }?.let { (a, b) -> a > b } ?: false
        if (!newer) return Result("已是最新版本")
        val name = "CampusLink-v$version-Android.apk"
        val assets = data.getJSONArray("assets")
        val found = (0 until assets.length()).any { assets.getJSONObject(it).optString("name") == name }
        if (!found) return Result("新版暂未提供可安装的安卓包")
        return Result("发现安卓新版", "$releases/download/$tag/$name", version)
    }
}
