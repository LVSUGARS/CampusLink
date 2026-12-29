package com.lvsugars.campuslink

import android.Manifest
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Build
import androidx.compose.material.icons.rounded.NetworkCheck
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.Wifi
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            val vm: CampusViewModel = viewModel()
            val state by vm.uiState.collectAsState()
            CampusLinkTheme(themeMode = state.config.themeMode) {
                CampusLinkApp(vm = vm, state = state)
            }
        }
    }
}

@Composable
private fun CampusLinkApp(vm: CampusViewModel, state: CampusUiState) {
    val palette = LocalTelemetryPalette.current
    val snackbarHostState = remember { SnackbarHostState() }
    var selectedTab by remember { mutableIntStateOf(0) }
    val context = LocalContext.current

    LaunchedEffect(state.toastMessage) {
        val msg = state.toastMessage
        if (!msg.isNullOrBlank()) {
            snackbarHostState.showSnackbar(msg)
            vm.consumeToast()
        }
    }

    LaunchedEffect(selectedTab) {
        if (selectedTab == 1 && state.diagItems.isEmpty()) {
            vm.runDiagnostics()
        }
    }

    Scaffold(
        containerColor = palette.canvas,
        snackbarHost = { SnackbarHost(snackbarHostState) },
        topBar = {
            TelemetryTopBar(
                snapshot = state.snapshot,
                themeMode = state.config.themeMode,
                onCycleTheme = { vm.cycleTheme() }
            )
        },
        bottomBar = {
            NavigationBar(
                containerColor = palette.surface,
                tonalElevation = 0.dp
            ) {
                NavigationBarItem(
                    selected = selectedTab == 0,
                    onClick = { selectedTab = 0 },
                    icon = { Icon(Icons.Rounded.NetworkCheck, contentDescription = null) },
                    label = { Text("状态遥测", fontSize = 12.sp) }
                )
                NavigationBarItem(
                    selected = selectedTab == 1,
                    onClick = { selectedTab = 1 },
                    icon = { Icon(Icons.Rounded.Build, contentDescription = null) },
                    label = { Text("链路诊断", fontSize = 12.sp) }
                )
                NavigationBarItem(
                    selected = selectedTab == 2,
                    onClick = { selectedTab = 2 },
                    icon = { Icon(Icons.Rounded.Settings, contentDescription = null) },
                    label = { Text("连接设置", fontSize = 12.sp) }
                )
            }
        }
    ) { innerPadding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
        ) {
            when (selectedTab) {
                0 -> StatusScreen(
                    state = state,
                    onReconnect = {
                        if (state.config.user.isBlank()) selectedTab = 2
                        else vm.refreshStatus(manualRepair = true, checkOnly = false)
                    },
                    onRecheck = { vm.refreshStatus(manualRepair = false, checkOnly = true) }
                )
                1 -> DiagnosticsScreen(
                    items = state.diagItems,
                    busy = state.diagBusy,
                    onScan = { vm.runDiagnostics() },
                    onOpenSetting = { action -> openAndroidSetting(context, action) }
                )
                2 -> SettingsScreen(
                    state = state,
                    onSave = { vm.saveConfig(it) },
                    onCheckHttps = { vm.checkHttps() },
                    onTestLogin = { vm.testAutoLogin(it) },
                    onClearAccount = { vm.clearAccount() }
                )
            }
        }
    }
}

@Composable
private fun TelemetryTopBar(
    snapshot: NetworkSnapshot,
    themeMode: ThemeMode,
    onCycleTheme: () -> Unit
) {
    val palette = LocalTelemetryPalette.current
    val ledColor = toneColor(snapshot.tone, palette)
    Surface(
        color = palette.surface,
        border = BorderStroke(1.dp, palette.border)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Box(
                    modifier = Modifier
                        .size(34.dp)
                        .clip(RoundedCornerShape(9.dp))
                        .background(palette.cyan.copy(alpha = 0.14f))
                        .border(1.dp, palette.cyan.copy(alpha = 0.4f), RoundedCornerShape(9.dp)),
                    contentAlignment = Alignment.Center
                ) {
                    Icon(Icons.Rounded.Wifi, contentDescription = null, tint = palette.cyan, modifier = Modifier.size(18.dp))
                }
                Column {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text("CAMPUSLINK", color = palette.ink1, fontWeight = FontWeight.Bold, fontSize = 14.sp, letterSpacing = 0.5.sp)
                        StatusPill("NJTS", palette.cyan)
                    }
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                        Box(modifier = Modifier.size(6.dp).clip(CircleShape).background(ledColor))
                        Text(
                            text = if (snapshot.busy) "PROBING..." else "v${BuildConfig.VERSION_NAME} · ${snapshot.checkedAt}",
                            color = palette.ink3,
                            fontSize = 11.sp,
                            fontFamily = FontFamily.Monospace
                        )
                    }
                }
            }
            OutlinedButton(
                onClick = onCycleTheme,
                shape = RoundedCornerShape(8.dp),
                border = BorderStroke(1.dp, palette.border),
                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)
            ) {
                Text(themeMode.label, color = palette.ink2, fontSize = 12.sp)
            }
        }
    }
}

@Composable
private fun StatusScreen(
    state: CampusUiState,
    onReconnect: () -> Unit,
    onRecheck: () -> Unit
) {
    val palette = LocalTelemetryPalette.current
    val snap = state.snapshot
    val accent = toneColor(snap.tone, palette)

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        // Hero Telemetry Card
        item {
            TelemetryCard(borderColor = accent.copy(alpha = 0.4f)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        StatusPill(
                            text = when (snap.tone) {
                                "ok" -> "SYS.NOMINAL"
                                "vpn" -> "TUNNEL.VPN"
                                "working" -> "PROBING"
                                "warn" -> "ATTENTION"
                                else -> "FAULT"
                            },
                            color = accent
                        )
                        Text(snap.headline, color = palette.ink1, fontSize = 22.sp, fontWeight = FontWeight.Bold)
                        Text(snap.message, color = palette.ink2, fontSize = 13.sp, lineHeight = 19.sp)
                    }
                    Spacer(Modifier.width(12.dp))
                    RadialLinkGauge(
                        percent = if (snap.wifi.connected) snap.wifi.signalPercent else 0,
                        label = when {
                            snap.busy -> "..."
                            snap.route.vpnActive && snap.internetStatus == "可访问" -> "VPN"
                            snap.wifi.connected -> "${snap.wifi.signalPercent}%"
                            else -> "0%"
                        },
                        accent = accent,
                        trackColor = palette.border,
                        ink = palette.ink1
                    )
                }

                Spacer(Modifier.height(14.dp))

                // 4-Stage Network Conduit (2x2 Grid for Phone Readability)
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                        ConduitCell(
                            modifier = Modifier.weight(1f),
                            code = "01 // WLAN",
                            value = if (snap.wifi.connected) snap.wifi.ssid.ifBlank { "校园 WLAN" } else "未连接",
                            sub = if (snap.wifi.ipv4.isNotBlank()) snap.wifi.ipv4 else "等待无线连接",
                            accent = if (snap.wifi.connected) palette.emerald else palette.crimson
                        )
                        ConduitCell(
                            modifier = Modifier.weight(1f),
                            code = "02 // PORTAL",
                            value = snap.portalStatus,
                            sub = state.config.carrier.label,
                            accent = when (snap.portalStatus) {
                                "已认证" -> palette.emerald
                                "未认证" -> if (snap.pausedReason.isNotEmpty()) palette.crimson else palette.amber
                                else -> palette.ink3
                            }
                        )
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                        ConduitCell(
                            modifier = Modifier.weight(1f),
                            code = "03 // ROUTE",
                            value = if (snap.route.vpnActive) "VPN 隧道" else if (snap.route.proxyActive) "系统代理" else "系统直连",
                            sub = snap.route.detail,
                            accent = if (snap.route.vpnActive) palette.violet else palette.emerald
                        )
                        ConduitCell(
                            modifier = Modifier.weight(1f),
                            code = "04 // NET",
                            value = snap.internetStatus,
                            sub = snap.latencyMs?.let { "${it} ms · 多源探测" } ?: (snap.probes?.detail ?: "等待探测"),
                            accent = when (snap.internetStatus) {
                                "可访问" -> if (snap.probes?.degraded == true) palette.amber else palette.emerald
                                "无法判断", "重定向至认证页" -> palette.amber
                                else -> palette.crimson
                            }
                        )
                    }
                }

                Spacer(Modifier.height(14.dp))

                Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                    Button(
                        onClick = onReconnect,
                        enabled = !snap.busy,
                        modifier = Modifier.weight(1f),
                        shape = RoundedCornerShape(10.dp),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = palette.primaryBtnBg,
                            contentColor = palette.primaryBtnInk
                        )
                    ) {
                        Text(if (state.config.user.isBlank()) "前往配置账号" else "立即重连", fontWeight = FontWeight.SemiBold)
                    }
                    OutlinedButton(
                        onClick = onRecheck,
                        enabled = !snap.busy,
                        shape = RoundedCornerShape(10.dp),
                        border = BorderStroke(1.dp, palette.border)
                    ) {
                        Icon(Icons.Rounded.Refresh, contentDescription = null, modifier = Modifier.size(16.dp), tint = palette.ink1)
                        Spacer(Modifier.width(5.dp))
                        Text("复查", color = palette.ink1)
                    }
                }
            }
        }

        // Multi-Probe Results Card
        item {
            TelemetryCard {
                Text("MULTI-PROBE // 多源探测明细", color = palette.cyan, fontSize = 11.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(8.dp))
                val probes = snap.probes?.results.orEmpty()
                if (probes.isEmpty()) {
                    Text("等待外网探测结果…", color = palette.ink3, fontSize = 13.sp)
                } else {
                    probes.forEachIndexed { idx, p ->
                        if (idx > 0) HorizontalDivider(color = palette.border, modifier = Modifier.padding(vertical = 8.dp))
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(p.label, color = palette.ink1, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                            val c = when (p.state) {
                                "ok" -> palette.emerald
                                "redirect" -> palette.amber
                                else -> palette.crimson
                            }
                            StatusPill(p.detail, c)
                        }
                    }
                }
            }
        }

        // Event Stream Card
        item {
            TelemetryCard {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text("EVENT STREAM // 运行记录", color = palette.cyan, fontSize = 11.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.SemiBold)
                    Text("近 20 条", color = palette.ink3, fontSize = 11.sp)
                }
                Spacer(Modifier.height(8.dp))
                if (state.events.isEmpty()) {
                    Text("暂无运行记录", color = palette.ink3, fontSize = 13.sp)
                } else {
                    state.events.take(8).forEachIndexed { idx, ev ->
                        if (idx > 0) HorizontalDivider(color = palette.border, modifier = Modifier.padding(vertical = 6.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                            Text(ev.time, color = palette.cyan, fontSize = 11.5.sp, fontFamily = FontFamily.Monospace)
                            Text(ev.text, color = palette.ink2, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun DiagnosticsScreen(
    items: List<DiagItem>,
    busy: Boolean,
    onScan: () -> Unit,
    onOpenSetting: (String) -> Unit
) {
    val palette = LocalTelemetryPalette.current
    val okCount = items.count { it.level == "ok" }
    val warnCount = items.count { it.level == "warn" }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item {
            TelemetryCard(borderColor = palette.cyan.copy(alpha = 0.35f)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("安卓网络链路诊断", color = palette.ink1, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                        Text(
                            text = if (busy) "正在读取网络状态…" else "只读体检，不修改系统配置 · 正常 $okCount · 异常 $warnCount",
                            color = palette.ink2,
                            fontSize = 12.sp
                        )
                    }
                    Button(
                        onClick = onScan,
                        enabled = !busy,
                        shape = RoundedCornerShape(9.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = palette.primaryBtnBg, contentColor = palette.primaryBtnInk)
                    ) {
                        Text(if (busy) "扫描中…" else "重新体检", fontSize = 12.5.sp)
                    }
                }
                Spacer(Modifier.height(12.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(4.dp), modifier = Modifier.fillMaxWidth()) {
                    val cells = if (items.isNotEmpty()) items else List(8) { null }
                    cells.forEach { item ->
                        val c = when {
                            busy -> palette.cyan
                            item == null -> palette.border
                            item.level == "ok" -> palette.emerald
                            item.level == "info" -> palette.amber
                            else -> palette.crimson
                        }
                        Box(
                            modifier = Modifier
                                .weight(1f)
                                .height(6.dp)
                                .clip(RoundedCornerShape(3.dp))
                                .background(c)
                        )
                    }
                }
            }
        }

        items(items) { item ->
            val accent = when (item.level) {
                "ok" -> palette.emerald
                "info" -> palette.amber
                else -> palette.crimson
            }
            TelemetryCard(borderColor = if (item.level == "warn") palette.crimson.copy(alpha = 0.4f) else palette.border) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Box(modifier = Modifier.size(7.dp).clip(CircleShape).background(accent))
                            Text(item.title, color = palette.ink1, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                            StatusPill(item.code, palette.cyan)
                        }
                        Text(item.message, color = palette.ink2, fontSize = 12.5.sp)
                    }
                    if (!item.actionLabel.isNullOrBlank() && !item.settingsAction.isNullOrBlank()) {
                        Spacer(Modifier.width(8.dp))
                        OutlinedButton(
                            onClick = { onOpenSetting(item.settingsAction) },
                            shape = RoundedCornerShape(8.dp),
                            border = BorderStroke(1.dp, palette.border),
                            contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)
                        ) {
                            Text(item.actionLabel, color = palette.ink1, fontSize = 12.sp)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun SettingsScreen(
    state: CampusUiState,
    onSave: (CampusConfig) -> Unit,
    onCheckHttps: () -> Unit,
    onTestLogin: (CampusConfig) -> Unit,
    onClearAccount: () -> Unit
) {
    val palette = LocalTelemetryPalette.current
    val context = LocalContext.current
    val cfg = state.config

    var user by remember(cfg) { mutableStateOf(cfg.user) }
    var password by remember(cfg) { mutableStateOf(cfg.password) }
    var showPassword by remember { mutableStateOf(false) }
    var carrier by remember(cfg) { mutableStateOf(cfg.carrier) }
    var allowNty by remember(cfg) { mutableStateOf(cfg.allowNty) }
    var dormWifi by remember(cfg) { mutableStateOf(cfg.dormWifi) }
    var allowPortalFp by remember(cfg) { mutableStateOf(cfg.allowPortalFingerprint) }
    var allowHttp by remember(cfg) { mutableStateOf(cfg.allowHttp) }
    var autoLogin by remember(cfg) { mutableStateOf(cfg.autoLogin) }
    var guardianEnabled by remember(cfg) { mutableStateOf(cfg.guardianEnabled) }
    var notifyOnFailure by remember(cfg) { mutableStateOf(cfg.notifyOnFailure) }

    var showHttpConsent by remember { mutableStateOf(false) }
    var showClearConfirm by remember { mutableStateOf(false) }

    val permissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { }

    fun currentDraft(): CampusConfig = cfg.copy(
        user = user.trim(),
        password = password,
        carrier = carrier,
        allowNty = allowNty,
        dormWifi = dormWifi.trim(),
        allowPortalFingerprint = allowPortalFp,
        allowHttp = allowHttp,
        autoLogin = autoLogin,
        guardianEnabled = guardianEnabled,
        notifyOnFailure = notifyOnFailure
    )

    if (showHttpConsent) {
        AlertDialog(
            onDismissRequest = { showHttpConsent = false },
            title = { Text("允许校内 HTTP 明文登录？") },
            text = {
                Text("当学校认证页 HTTPS 证书无法通过严格校验时，开启此项将通过 HTTP 提交密码，存在被窃听或记录风险。仅在可信的校园 Wi-Fi 使用。")
            },
            confirmButton = {
                Button(onClick = { allowHttp = true; showHttpConsent = false }) {
                    Text("我了解风险，允许")
                }
            },
            dismissButton = {
                TextButton(onClick = { showHttpConsent = false }) { Text("暂不开启") }
            }
        )
    }

    if (showClearConfirm) {
        AlertDialog(
            onDismissRequest = { showClearConfirm = false },
            title = { Text("清除本机账号与统计记录？") },
            text = { Text("将删除 Keystore 加密凭据、断网统计并停止后台守护服务。") },
            confirmButton = {
                Button(
                    onClick = { showClearConfirm = false; onClearAccount() },
                    colors = ButtonDefaults.buttonColors(containerColor = palette.crimson)
                ) { Text("确认清除") }
            },
            dismissButton = {
                TextButton(onClick = { showClearConfirm = false }) { Text("取消") }
            }
        )
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        item {
            TelemetryCard {
                Text("CREDENTIALS // 账号与验证", color = palette.cyan, fontSize = 11.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(10.dp))

                Text("宽带运营商 / 认证模板", color = palette.ink2, fontSize = 12.sp)
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                    Carrier.entries.forEach { c ->
                        val selected = carrier == c
                        Surface(
                            modifier = Modifier
                                .weight(1f)
                                .clickable { carrier = c },
                            shape = RoundedCornerShape(8.dp),
                            color = if (selected) palette.cyan.copy(alpha = 0.16f) else palette.surfaceInset,
                            border = BorderStroke(1.dp, if (selected) palette.cyan else palette.border)
                        ) {
                            Box(modifier = Modifier.padding(vertical = 9.dp), contentAlignment = Alignment.Center) {
                                Text(c.label, color = if (selected) palette.cyan else palette.ink2, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                            }
                        }
                    }
                }

                Spacer(Modifier.height(12.dp))
                OutlinedTextField(
                    value = user,
                    onValueChange = { user = it },
                    label = { Text("校园网学号（纯学号，无需 @ 后缀）") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(
                    value = password,
                    onValueChange = { password = it },
                    label = { Text("校园网密码（Android Keystore 加密保存）") },
                    singleLine = true,
                    visualTransformation = if (showPassword) VisualTransformation.None else PasswordVisualTransformation(),
                    trailingIcon = {
                        TextButton(onClick = { showPassword = !showPassword }) {
                            Text(if (showPassword) "隐藏" else "显示", fontSize = 12.sp)
                        }
                    },
                    modifier = Modifier.fillMaxWidth()
                )

                Spacer(Modifier.height(12.dp))
                Surface(
                    color = palette.surfaceInset,
                    shape = RoundedCornerShape(10.dp),
                    border = BorderStroke(1.dp, palette.border)
                ) {
                    Column(modifier = Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text("测试自动登录", color = palette.ink1, fontWeight = FontWeight.SemiBold, fontSize = 13.5.sp)
                                Text("已在线时不主动注销会话，未授权不降级 HTTP。", color = palette.ink3, fontSize = 11.5.sp)
                            }
                            OutlinedButton(
                                onClick = { onTestLogin(currentDraft()) },
                                enabled = !state.testLoginBusy,
                                shape = RoundedCornerShape(8.dp),
                                border = BorderStroke(1.dp, palette.cyan.copy(alpha = 0.5f))
                            ) {
                                Text(if (state.testLoginBusy) "核验中…" else "测试登录", color = palette.cyan, fontSize = 12.sp)
                            }
                        }
                        state.testLoginResult?.let { res ->
                            val c = when {
                                res.ok -> palette.emerald
                                res.status == "ALREADY_ONLINE" || res.status == "WIFI_ONLY" -> palette.amber
                                else -> palette.crimson
                            }
                            Text(
                                text = "[${res.status}] ${res.message}",
                                color = c,
                                fontSize = 12.sp,
                                fontFamily = FontFamily.Monospace
                            )
                        }
                    }
                }
            }
        }

        item {
            TelemetryCard {
                Text("WIFI & TRANSPORT // 网络范围与传输安全", color = palette.cyan, fontSize = 11.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(8.dp))

                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(checked = allowNty, onCheckedChange = { allowNty = it })
                    Text("允许教学区 Wi-Fi（NTY）", color = palette.ink1, fontSize = 13.5.sp)
                }
                OutlinedTextField(
                    value = dormWifi,
                    onValueChange = { dormWifi = it },
                    label = { Text("宿舍 Wi-Fi 名称（选填）") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                Spacer(Modifier.height(8.dp))
                SettingSwitchRow(
                    title = "免定位权限内网特征识别",
                    desc = "未授定位权限读不到 Wi-Fi 名称时，通过 192.168.138.198 特征自动识别南铁校园网。",
                    checked = allowPortalFp,
                    onCheckedChange = { allowPortalFp = it }
                )
                HorizontalDivider(color = palette.border, modifier = Modifier.padding(vertical = 8.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("学校认证页 HTTPS 检测", color = palette.ink1, fontWeight = FontWeight.Medium, fontSize = 13.5.sp)
                        Text(state.httpsCheckText, color = palette.ink3, fontSize = 12.sp, fontFamily = FontFamily.Monospace)
                    }
                    OutlinedButton(onClick = onCheckHttps, enabled = !state.httpsBusy, shape = RoundedCornerShape(8.dp)) {
                        Text(if (state.httpsBusy) "检测中…" else "检测 HTTPS", fontSize = 12.sp)
                    }
                }
                Spacer(Modifier.height(8.dp))
                SettingSwitchRow(
                    title = "允许校内 HTTP 明文登录",
                    desc = if (allowHttp) "已显式授权校内 HTTP 登录（仅限校园网）" else "当前严格仅 HTTPS，证书失败时不发送密码",
                    checked = allowHttp,
                    onCheckedChange = { next ->
                        if (next) showHttpConsent = true else allowHttp = false
                    }
                )
            }
        }

        item {
            TelemetryCard {
                Text("GUARDIAN // 后台守护与快捷磁贴", color = palette.cyan, fontSize = 11.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(8.dp))
                SettingSwitchRow(
                    title = "连入校园网自动提交认证",
                    desc = "检测到未认证时自动登录；账号被拒自动暂停防锁号。",
                    checked = autoLogin,
                    onCheckedChange = { autoLogin = it }
                )
                HorizontalDivider(color = palette.border, modifier = Modifier.padding(vertical = 6.dp))
                SettingSwitchRow(
                    title = "开启后台 Wi-Fi 自动守护服务",
                    desc = "监听 Wi-Fi 接入自动秒登（需通知权限；建议同时在「链路诊断」放行电池优化）。",
                    checked = guardianEnabled,
                    onCheckedChange = { next ->
                        guardianEnabled = next
                        if (next) {
                            val perms = buildList {
                                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                                    add(Manifest.permission.POST_NOTIFICATIONS)
                                }
                                add(Manifest.permission.ACCESS_FINE_LOCATION)
                            }
                            permissionLauncher.launch(perms.toTypedArray())
                        }
                    }
                )
                HorizontalDivider(color = palette.border, modifier = Modifier.padding(vertical = 6.dp))
                SettingSwitchRow(
                    title = "仅在认证失败需要处理时通知",
                    desc = "正常自动恢复不打扰，避免频繁弹窗。",
                    checked = notifyOnFailure,
                    onCheckedChange = { notifyOnFailure = it }
                )
                Spacer(Modifier.height(10.dp))
                Text(
                    "提示：下拉手机控制中心点击编辑，可添加「校园网认证」快捷磁贴，一键重连。",
                    color = palette.ink3,
                    fontSize = 12.sp
                )
            }
        }

        item {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                OutlinedButton(
                    onClick = { showClearConfirm = true },
                    shape = RoundedCornerShape(10.dp),
                    border = BorderStroke(1.dp, palette.crimson.copy(alpha = 0.5f))
                ) {
                    Text("清除账号", color = palette.crimson)
                }
                Button(
                    onClick = { onSave(currentDraft()) },
                    modifier = Modifier.weight(1f),
                    shape = RoundedCornerShape(10.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = palette.primaryBtnBg, contentColor = palette.primaryBtnInk)
                ) {
                    Text("保存并应用", fontWeight = FontWeight.SemiBold)
                }
            }
            Spacer(Modifier.height(12.dp))
        }
    }
}

@Composable
private fun TelemetryCard(
    borderColor: Color = LocalTelemetryPalette.current.border,
    content: @Composable () -> Unit
) {
    val palette = LocalTelemetryPalette.current
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        color = palette.surface,
        border = BorderStroke(1.dp, borderColor)
    ) {
        Column(modifier = Modifier.fillMaxWidth().padding(16.dp)) {
            content()
        }
    }
}

@Composable
private fun ConduitCell(
    modifier: Modifier = Modifier,
    code: String,
    value: String,
    sub: String,
    accent: Color
) {
    val palette = LocalTelemetryPalette.current
    Surface(
        modifier = modifier,
        shape = RoundedCornerShape(10.dp),
        color = palette.surfaceInset,
        border = BorderStroke(1.dp, accent.copy(alpha = 0.28f))
    ) {
        Column(modifier = Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                Box(modifier = Modifier.size(6.dp).clip(CircleShape).background(accent))
                Text(code, color = palette.ink3, fontSize = 10.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.SemiBold)
            }
            Text(value, color = palette.ink1, fontSize = 14.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(sub, color = palette.ink2, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

@Composable
private fun RadialLinkGauge(
    percent: Int,
    label: String,
    accent: Color,
    trackColor: Color,
    ink: Color
) {
    Box(modifier = Modifier.size(64.dp), contentAlignment = Alignment.Center) {
        Canvas(modifier = Modifier.fillMaxSize()) {
            val stroke = 5.dp.toPx()
            val pad = stroke / 2f
            val arcSize = Size(size.width - stroke, size.height - stroke)
            drawArc(
                color = trackColor,
                startAngle = -90f,
                sweepAngle = 360f,
                useCenter = false,
                topLeft = Offset(pad, pad),
                size = arcSize,
                style = Stroke(width = stroke, cap = StrokeCap.Round)
            )
            drawArc(
                color = accent,
                startAngle = -90f,
                sweepAngle = (percent.coerceIn(5, 100) / 100f) * 360f,
                useCenter = false,
                topLeft = Offset(pad, pad),
                size = arcSize,
                style = Stroke(width = stroke, cap = StrokeCap.Round)
            )
        }
        Text(label, color = ink, fontSize = 12.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Bold)
    }
}

@Composable
private fun StatusPill(text: String, color: Color) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(6.dp))
            .background(color.copy(alpha = 0.14f))
            .border(1.dp, color.copy(alpha = 0.35f), RoundedCornerShape(6.dp))
            .padding(horizontal = 7.dp, vertical = 2.dp)
    ) {
        Text(text, color = color, fontSize = 10.5.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.SemiBold)
    }
}

@Composable
private fun SettingSwitchRow(
    title: String,
    desc: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit
) {
    val palette = LocalTelemetryPalette.current
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
            Text(title, color = palette.ink1, fontSize = 13.5.sp, fontWeight = FontWeight.Medium)
            Text(desc, color = palette.ink3, fontSize = 11.5.sp, lineHeight = 16.sp)
        }
        Switch(checked = checked, onCheckedChange = onCheckedChange)
    }
}

private fun toneColor(tone: String, palette: TelemetryPalette): Color = when (tone) {
    "ok" -> palette.emerald
    "vpn" -> palette.violet
    "working" -> palette.cyan
    "warn" -> palette.amber
    else -> palette.crimson
}

private fun openAndroidSetting(context: Context, action: String) {
    val intent = when (action) {
        "wifi" -> Intent(Settings.ACTION_WIFI_SETTINGS)
        "vpn" -> Intent(Settings.ACTION_VPN_SETTINGS)
        "battery" -> Intent(
            Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
            Uri.parse("package:${context.packageName}")
        )
        else -> Intent(Settings.ACTION_WIRELESS_SETTINGS)
    }.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

    runCatching { context.startActivity(intent) }.onFailure {
        runCatching {
            context.startActivity(Intent(Settings.ACTION_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
    }
}
