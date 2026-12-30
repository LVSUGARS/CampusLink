package com.lvsugars.campuslink

import android.app.Application
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class EventEntry(val time: String, val text: String)

data class SetupDraft(val config: CampusConfig, val step: Int = 1)

data class CampusUiState(
    val snapshot: NetworkSnapshot = NetworkSnapshot(busy = true),
    val config: CampusConfig = CampusConfig(),
    val diagItems: List<DiagItem> = emptyList(),
    val diagBusy: Boolean = false,
    val dnsBench: List<DnsBenchmarkItem> = emptyList(),
    val dnsBenchBusy: Boolean = false,
    val events: List<EventEntry> = emptyList(),
    val outages: List<OutageRecord> = emptyList(),
    val httpsCheckText: String = "默认仅通过证书校验成功的 HTTPS 发送密码。",
    val httpsBusy: Boolean = false,
    val testLoginResult: TestLoginResult? = null,
    val testLoginBusy: Boolean = false,
    val toastMessage: String? = null
)

class CampusViewModel(application: Application) : AndroidViewModel(application) {
    private val store = SecureStore(application)
    private val engine = CampusNetworkEngine(application)
    private val _uiState = MutableStateFlow(
        CampusUiState(
            config = store.loadConfig(),
            outages = store.loadOutages()
        )
    )
    val uiState: StateFlow<CampusUiState> = _uiState.asStateFlow()

    // Keep the draft across rotations without writing credentials to saved instance state.
    var setup by mutableStateOf(if (store.needsSetup()) SetupDraft(uiState.value.config) else null)

    fun skipSetup() {
        store.skipSetup()
        setup = null
    }

    init {
        refreshStatus(manualRepair = false, checkOnly = true)
    }

    private fun logEvent(text: String) {
        val ts = SimpleDateFormat("HH:mm:ss", Locale.CHINA).format(Date())
        _uiState.update { st ->
            if (st.events.firstOrNull()?.text == text) st
            else st.copy(events = (listOf(EventEntry(ts, text)) + st.events).take(20))
        }
    }

    fun consumeToast() {
        _uiState.update { it.copy(toastMessage = null) }
    }

    fun refreshStatus(manualRepair: Boolean = false, checkOnly: Boolean = false) {
        viewModelScope.launch {
            _uiState.update { it.copy(snapshot = it.snapshot.copy(busy = true)) }
            val started = System.currentTimeMillis() / 1000L
            val prevOnline = _uiState.value.snapshot.internetStatus == "可访问"
            val snap = engine.probe(manualRepair = manualRepair, checkOnly = checkOnly)
            if (prevOnline && snap.internetStatus != "可访问" && snap.wifi.connected) {
                store.appendOutage(
                    OutageRecord(
                        startEpochSec = started,
                        endEpochSec = System.currentTimeMillis() / 1000L,
                        reason = if (snap.portalStatus == "未认证") "认证失效" else "外网检测失败",
                        result = "未恢复"
                    )
                )
            }
            _uiState.update {
                it.copy(
                    snapshot = snap,
                    outages = store.loadOutages(),
                    toastMessage = if (manualRepair) snap.message else it.toastMessage
                )
            }
            logEvent("${snap.headline} · ${snap.message}")
        }
    }

    fun runDiagnostics() {
        viewModelScope.launch {
            _uiState.update { it.copy(diagBusy = true) }
            val items = engine.runDiagnostics()
            _uiState.update { it.copy(diagItems = items, diagBusy = false) }
            logEvent("已完成 8 项安卓网络链路诊断")
        }
    }

    fun saveConfig(updated: CampusConfig, checkOnly: Boolean = false) {
        val error = updated.accountError() ?: updated.networkError()
        if (error != null) {
            _uiState.update { it.copy(toastMessage = error) }
            return
        }
        store.saveConfig(updated)
        setup = null
        store.clearAuthPause()
        if (updated.guardianEnabled) {
            CampusGuardianService.start(getApplication())
        } else {
            CampusGuardianService.stop(getApplication())
        }
        _uiState.update { it.copy(config = updated, toastMessage = "设置已加密保存") }
        logEvent("连接设置已保存并加密写入 Keystore")
        refreshStatus(manualRepair = false, checkOnly = checkOnly || updated.guardianEnabled)
    }

    fun cycleTheme() {
        val cur = _uiState.value.config.themeMode
        val next = when (cur) {
            ThemeMode.DARK -> ThemeMode.LIGHT
            ThemeMode.LIGHT -> ThemeMode.SYSTEM
            ThemeMode.SYSTEM -> ThemeMode.DARK
        }
        val updated = _uiState.value.config.copy(themeMode = next)
        store.saveConfig(updated)
        _uiState.update { it.copy(config = updated) }
    }

    fun checkHttps() {
        viewModelScope.launch {
            _uiState.update { it.copy(httpsBusy = true, httpsCheckText = "正在校验 192.168.138.198:443 TLS 证书…") }
            val result = withContext(Dispatchers.IO) {
                val wifi = engine.inspectWifi()
                if (!wifi.connected || wifi.network == null) "请先连接校园 Wi-Fi 后检测"
                else engine.checkPortalHttps(wifi.network).second
            }
            _uiState.update { it.copy(httpsBusy = false, httpsCheckText = result) }
            logEvent("HTTPS 检测：$result")
        }
    }

    fun testAutoLogin(draft: CampusConfig) {
        viewModelScope.launch {
            _uiState.update { it.copy(testLoginBusy = true, testLoginResult = null) }
            val res = engine.testAutoLogin(draft)
            _uiState.update { it.copy(testLoginBusy = false, testLoginResult = res) }
            logEvent("测试自动登录：[${res.status}] ${res.message}")
            if (res.ok) refreshStatus(manualRepair = false, checkOnly = true)
        }
    }

    fun runDnsBenchmark() {
        viewModelScope.launch {
            _uiState.update { it.copy(dnsBenchBusy = true) }
            val results = engine.benchmarkDns()
            _uiState.update { it.copy(dnsBench = results, dnsBenchBusy = false) }
            val best = results.firstOrNull { it.ms != null }
            if (best != null) logEvent("DNS 测速完成 · 最快 ${best.name}（${best.ms} ms）")
        }
    }

    fun clearAccount() {
        CampusGuardianService.stop(getApplication())
        store.clearAll()
        val fresh = CampusConfig()
        _uiState.update {
            it.copy(
                config = fresh,
                outages = emptyList(),
                testLoginResult = null,
                toastMessage = "已清除本机加密账号与统计记录"
            )
        }
        logEvent("已清除本机账号并停止后台守护")
    }
}
