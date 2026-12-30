package com.lvsugars.campuslink

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.compose.ui.platform.LocalContext
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@Composable
private fun Preference(title: String, detail: String, enabled: Boolean, change: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(ui(title), fontWeight = FontWeight.Medium, fontSize = 15.sp)
            Note(detail)
        }
        Switch(enabled, change)
    }
}

internal val campusOptions = listOf(
    "njts-pukou" to "浦口校区",
    "njts-general" to "多校区通用",
    "custom-drcom" to "自定义网关"
)

@Composable
internal fun CampusFields(draft: CampusConfig, update: (CampusConfig) -> Unit) {
    val colors = MaterialTheme.colorScheme
    Surface(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(13.dp),
        color = colors.background,
        border = BorderStroke(1.dp, colors.outlineVariant)
    ) {
        Row(Modifier.padding(4.dp).height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            campusOptions.forEach { (id, label) ->
                val selected = draft.campusId == id
                val pillShape = RoundedCornerShape(9.dp)
                Box(
                    Modifier.weight(1f).fillMaxHeight().heightIn(min = 44.dp).clip(pillShape)
                        .background(if (selected) colors.surface else colors.background)
                        .then(if (selected) Modifier.border(1.dp, colors.primary.copy(alpha = .35f), pillShape) else Modifier)
                        .selectable(
                            selected = selected,
                            role = Role.RadioButton,
                            onClick = { update(draft.copy(campusId = id)) }
                        )
                        .padding(horizontal = 4.dp, vertical = 6.dp),
                    contentAlignment = Alignment.Center
                ) {
                    Text(
                        ui(label),
                        color = if (selected) colors.primary else colors.onSurfaceVariant,
                        fontSize = 12.sp,
                        fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                        textAlign = TextAlign.Center
                    )
                }
            }
        }
    }
    if (draft.campusId != "njts-pukou") {
        OutlinedTextField(
            draft.portalHost,
            { update(draft.copy(portalHost = it)) },
            Modifier.fillMaxWidth(),
            label = { Text(ui("认证网关地址")) },
            supportingText = { Text(ui("仅支持私网 IP 或 .edu.cn 校内域名")) },
            singleLine = true
        )
    }
}

@Composable
internal fun LoginFields(draft: CampusConfig, update: (CampusConfig) -> Unit, enableHttp: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    var showPassword by remember { mutableStateOf(false) }
    Surface(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(13.dp),
        color = colors.background,
        border = BorderStroke(1.dp, colors.outlineVariant)
    ) {
        Row(Modifier.padding(4.dp).height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            Carrier.entries.forEach { carrier ->
                val selected = draft.carrier == carrier
                val pillShape = RoundedCornerShape(9.dp)
                Box(
                    Modifier.weight(1f).fillMaxHeight().heightIn(min = 44.dp).clip(pillShape)
                        .background(if (selected) colors.surface else colors.background)
                        .then(if (selected) Modifier.border(1.dp, colors.primary.copy(alpha = .35f), pillShape) else Modifier)
                        .selectable(
                            selected = selected,
                            role = Role.RadioButton,
                            onClick = { update(draft.copy(carrier = carrier)) }
                        )
                        .padding(horizontal = 6.dp, vertical = 8.dp),
                    contentAlignment = Alignment.Center
                ) {
                    Text(
                        ui(carrier.label),
                        color = if (selected) colors.primary else colors.onSurfaceVariant,
                        fontSize = 13.sp,
                        fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                        textAlign = TextAlign.Center
                    )
                }
            }
        }
    }
    OutlinedTextField(
        draft.user, { update(draft.copy(user = it)) }, Modifier.fillMaxWidth(),
        label = { Text(ui("学号")) }, isError = '@' in draft.user, singleLine = true,
        supportingText = { Text(ui("无需输入运营商后缀")) }
    )
    OutlinedTextField(
        draft.password, { update(draft.copy(password = it)) }, Modifier.fillMaxWidth(),
        label = { Text(ui("校园网密码")) }, singleLine = true,
        visualTransformation = if (showPassword) VisualTransformation.None else PasswordVisualTransformation(),
        trailingIcon = {
            TextButton(onClick = { showPassword = !showPassword }) { Text(ui(if (showPassword) "隐藏" else "显示")) }
        }
    )
    val needsHttp = draft.campusId == "njts-pukou" && !draft.allowHttp
    Surface(
        shape = RoundedCornerShape(12.dp),
        color = if (needsHttp) colors.tertiary.copy(alpha = .10f) else colors.background
    ) {
        Box(Modifier.padding(12.dp)) {
            Preference(
                "允许校内 HTTP 登录",
                if (needsHttp) "浦口校区网页登录需要开启此项。HTTP 会明文发送密码，请仅在可信校园网使用。"
                else "证书校验失败时，使用明文传输密码会有被窃听的风险。",
                draft.allowHttp
            ) {
                if (it) enableHttp() else update(draft.copy(allowHttp = false))
            }
        }
    }
    Note("凭据通过 Android Keystore 加密保存。已在线时测试登录会保留当前会话。")
}

@Composable
internal fun NetworkFields(state: CampusUiState, draft: CampusConfig, update: (CampusConfig) -> Unit) {
    Preference("教学区 NTY", "允许在学校 Wi-Fi 上认证", draft.allowNty) { update(draft.copy(allowNty = it)) }
    OutlinedTextField(
        draft.dormWifi, { update(draft.copy(dormWifi = it)) }, Modifier.fillMaxWidth(),
        label = { Text(ui("宿舍 / 自定义 Wi-Fi（支持多个）")) },
        supportingText = { Text(ui("可用逗号或顿号填入多个，切换时自动重连认证")) },
        maxLines = 2
    )
    val currentSsid = state.snapshot.wifi.ssid
    if (state.snapshot.wifi.connected && currentSsid.isNotBlank() && currentSsid !in draft.allowedSsids) {
        OutlinedButton(
            onClick = {
                if (currentSsid == "NTY") {
                    update(draft.copy(allowNty = true))
                } else {
                    val merged = (draft.dormList + currentSsid).distinct().joinToString("、")
                    update(draft.copy(dormWifi = merged))
                }
            },
            modifier = Modifier.fillMaxWidth()
        ) { Text(ui("添加当前 Wi-Fi") + " · $currentSsid") }
    }
    if (draft.allowedSsids.isNotEmpty()) {
        Text(
            ui("已启用网络") + " · " + draft.allowedSsids.joinToString(" · "),
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            fontSize = 12.sp,
            lineHeight = 18.sp
        )
    }
    Preference("免定位识别", "无法读取 Wi-Fi 名称时，通过校内网关特征识别校园网。", draft.allowPortalFingerprint) {
        update(draft.copy(allowPortalFingerprint = it))
    }
}

@Composable
internal fun ProtectionFields(draft: CampusConfig, update: (CampusConfig) -> Unit) {
    val context = LocalContext.current
    val pm = context.getSystemService(Context.POWER_SERVICE) as PowerManager
    var batteryAllowed by remember { mutableStateOf(pm.isIgnoringBatteryOptimizations(context.packageName)) }
    val required = remember {
        buildList {
            if (Build.VERSION.SDK_INT >= 33) add(Manifest.permission.POST_NOTIFICATIONS)
            add(Manifest.permission.ACCESS_COARSE_LOCATION)
            add(Manifest.permission.ACCESS_FINE_LOCATION)
        }.toTypedArray()
    }
    fun granted() = required.all { context.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }
    var hasPermissions by remember { mutableStateOf(granted()) }
    val permissions = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        hasPermissions = granted()
    }
    val settings = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        batteryAllowed = pm.isIgnoringBatteryOptimizations(context.packageName)
        hasPermissions = granted()
    }
    val appUri = Uri.parse("package:${context.packageName}")
    fun appSettings() = settings.launch(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, appUri))
    Sheet("认证与通知") {
        Preference("自动认证", "连入校园网后自动登录，账号被拒时暂停提交。", draft.autoLogin) {
            update(draft.copy(autoLogin = it))
        }
        HorizontalDivider()
        Preference("后台 Wi-Fi 守护", "监听 Wi-Fi 切换，开启后会显示常驻通知。", draft.guardianEnabled) { next ->
            update(draft.copy(guardianEnabled = next))
            if (next && !hasPermissions) permissions.launch(required)
        }
        HorizontalDivider()
        Preference("失败时通知", "仅在认证失败需要处理时提醒。", draft.notifyOnFailure) {
            update(draft.copy(notifyOnFailure = it))
        }
    }
    Sheet("权限与后台保活") {
        Note(if (hasPermissions) "定位与通知权限已开启" else "开启定位可识别 Wi-Fi 名称，开启通知可接收守护提醒。")
        OutlinedButton(onClick = { appSettings() }, modifier = Modifier.fillMaxWidth()) {
            Text(ui("管理应用权限"))
        }
        HorizontalDivider()
        Note(if (batteryAllowed) "电池优化已放行" else "系统可能限制后台运行。若经常掉线，可允许不受限制的电池使用。")
        if (!batteryAllowed) {
            OutlinedButton(onClick = {
                runCatching {
                    settings.launch(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, appUri))
                }.onFailure { appSettings() }
            }, modifier = Modifier.fillMaxWidth()) { Text(ui("放行保活")) }
        }
    }
}

@Composable
internal fun Account(
    state: CampusUiState,
    draft: CampusConfig,
    update: (CampusConfig) -> Unit,
    vm: CampusViewModel,
    enableHttp: () -> Unit,
    testLogin: () -> Unit
) {
    var clear by remember { mutableStateOf(false) }
    Sheet("校园账号") {
        Note("选择校区档案与绑定的运营商。仅连接 Wi-Fi 时，学号和密码均留空。")
        CampusFields(draft, update)
        LoginFields(draft, update, enableHttp)
    }
    Sheet("测试自动登录") {
        val colors = MaterialTheme.colorScheme
        OutlinedButton(
            onClick = testLogin,
            enabled = !state.testLoginBusy,
            modifier = Modifier.fillMaxWidth()
        ) { Text(ui(if (state.testLoginBusy) "核验中…" else "测试自动登录")) }
        state.testLoginResult?.let { res ->
            val toneColor = if (res.ok) colors.secondary else colors.tertiary
            val resultShape = RoundedCornerShape(12.dp)
            Box(
                Modifier.fillMaxWidth().clip(resultShape)
                    .background(toneColor.copy(alpha = .10f))
                    .border(1.dp, toneColor.copy(alpha = .30f), resultShape)
                    .padding(12.dp)
            ) {
                Text(ui(res.message), color = colors.onSurface, fontSize = 13.sp, lineHeight = 19.sp)
            }
        }
        HorizontalDivider()
        Note(state.httpsCheckText)
        OutlinedButton(onClick = vm::checkHttps, enabled = !state.httpsBusy) {
            Text(ui(if (state.httpsBusy) "正在检测…" else "检测 HTTPS"))
        }
    }
    OutlinedButton(
        onClick = { clear = true },
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.error.copy(alpha = .38f)),
        colors = ButtonDefaults.outlinedButtonColors(contentColor = MaterialTheme.colorScheme.error)
    ) { Text(ui("清除账号与统计记录"), fontWeight = FontWeight.Medium) }
    if (clear) {
        AlertDialog(
            onDismissRequest = { clear = false },
            title = { Text(ui("清除账号与记录？")) },
            text = { Text(ui("将删除本机加密凭据和掉线统计，并停止后台守护。")) },
            dismissButton = { TextButton(onClick = { clear = false }) { Text(ui("取消")) } },
            confirmButton = {
                Button(onClick = {
                    clear = false
                    update(CampusConfig())
                    vm.clearAccount()
                }, colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)) {
                    Text(ui("确认清除"))
                }
            }
        )
    }
}

@Composable
internal fun Preferences(draft: CampusConfig, cycleTheme: () -> Unit) {
    ProtectionFields(draft, update)
    Sheet("外观与快捷操作") {
        val language = LocalLanguage.current
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(ui("语言"), Modifier.weight(1f))
            FilterChip(!language.english, { language.select(false) }, { Text("简体中文") })
            Spacer(Modifier.width(6.dp))
            FilterChip(language.english, { language.select(true) }, { Text("English") })
        }
        HorizontalDivider()
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(ui("界面主题"), Modifier.weight(1f))
            OutlinedButton(onClick = cycleTheme) { Text(ui(draft.themeMode.label + " · 切换")) }
        }
        HorizontalDivider()
        Text(ui("快速设置磁贴"), fontWeight = FontWeight.Medium)
        Note("下拉系统控制中心，编辑并添加「校园网认证」磁贴，即可快速重连。")
    }
}
