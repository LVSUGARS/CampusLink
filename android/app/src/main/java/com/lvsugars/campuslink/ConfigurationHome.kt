package com.lvsugars.campuslink

import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

internal enum class ConfigSection(val title: String, val icon: ImageVector) {
    Login("校区与账号", Icons.Rounded.ManageAccounts),
    Network("信任的网络", Icons.Rounded.Wifi),
    Guard("后台守护", Icons.Rounded.VerifiedUser),
    Appearance("外观与快捷操作", Icons.Rounded.Palette)
}

@Composable
internal fun ConfigurationHome(
    draft: CampusConfig, start: () -> Unit, exit: () -> Unit, open: (ConfigSection) -> Unit
) {
    val colors = MaterialTheme.colorScheme
    Button(onClick = start, modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(15.dp)) {
        Icon(Icons.Rounded.AutoFixHigh, null)
        Spacer(Modifier.width(10.dp))
        Text(ui("配置向导"), Modifier.weight(1f).padding(vertical = 7.dp), fontWeight = FontWeight.Bold)
        Icon(Icons.Rounded.ChevronRight, null)
    }
    Surface(shape = RoundedCornerShape(16.dp)) {
        Column {
            ConfigSection.entries.forEach { section ->
                val detail = when (section) {
                    ConfigSection.Login -> if (draft.user.isBlank()) ui("尚未配置") else
                        ui(draft.carrier.label) + " · " + ui(if (draft.allowHttp) "已允许 HTTP" else "仅 HTTPS")
                    ConfigSection.Network -> draft.allowedSsids.joinToString(" · ").ifBlank { ui("免定位识别") }
                    ConfigSection.Guard -> ui(if (draft.guardianEnabled) "已启用" else "已关闭") + " · " + ui("权限与后台保活")
                    ConfigSection.Appearance -> ui("语言") + " · " + ui("界面主题")
                }
                Row(
                    Modifier.fillMaxWidth().clickable { open(section) }.padding(14.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    Icon(section.icon, null, tint = colors.primary)
                    Column(Modifier.weight(1f)) {
                        Text(ui(section.title), fontWeight = FontWeight.Medium)
                        Text(detail, color = colors.onSurfaceVariant, fontSize = 12.sp,
                            maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                    Icon(Icons.Rounded.ChevronRight, null, tint = colors.onSurfaceVariant)
                }
            }
        }
    }
    AppActions(exit)
}

@Composable
private fun AppActions(exit: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var checking by remember { mutableStateOf(false) }
    var result by remember { mutableStateOf<AndroidUpdates.Result?>(null) }
    var confirmExit by remember { mutableStateOf(false) }
    Surface(shape = RoundedCornerShape(16.dp)) {
        Column(Modifier.fillMaxWidth().padding(12.dp)) {
            Text("CampusLink v" + BuildConfig.VERSION_NAME, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                TextButton(enabled = !checking, onClick = {
                    checking = true
                    scope.launch {
                        result = withContext(Dispatchers.IO) {
                            runCatching { AndroidUpdates.check() }.getOrElse {
                                AndroidUpdates.Result("检查失败，可打开发布页重试")
                            }
                        }
                        checking = false
                    }
                }) { Text(ui(if (checking) "检查中…" else "检查更新")) }
                TextButton(onClick = { confirmExit = true }) {
                    Text(ui("退出应用"), color = MaterialTheme.colorScheme.error)
                }
            }
        }
    }
    result?.let { update ->
        val cannotOpen = ui("无法打开浏览器")
        AlertDialog(
            onDismissRequest = { result = null },
            title = { Text(ui(update.message) + if (update.version.isEmpty()) "" else " v" + update.version) },
            text = { Note(if (BuildConfig.APPLICATION_ID.endsWith(".preview"))
                "测试版与正式版独立安装，不会自动迁移配置。"
                else "安装前请核对版本。若系统提示签名冲突，请保留原应用。") },
            dismissButton = { TextButton(onClick = { result = null }) { Text(ui("关闭")) } },
            confirmButton = {
                TextButton(onClick = {
                    runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(update.url))) }
                        .onFailure { Toast.makeText(context, cannotOpen, Toast.LENGTH_SHORT).show() }
                    result = null
                }) { Text(ui(if (update.version.isEmpty()) "打开发布页" else "下载安卓新版")) }
            }
        )
    }
    if (confirmExit) {
        AlertDialog(
            onDismissRequest = { confirmExit = false },
            title = { Text(ui("退出应用")) },
            text = { Note("退出会停止本次后台守护，未保存的更改将丢失。已保存的账号和偏好会保留。") },
            dismissButton = { TextButton(onClick = { confirmExit = false }) { Text(ui("取消")) } },
            confirmButton = { TextButton(onClick = exit) { Text(ui("退出应用")) } }
        )
    }
}
