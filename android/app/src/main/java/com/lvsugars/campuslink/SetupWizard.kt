package com.lvsugars.campuslink

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@Composable
internal fun SetupWizard(
    step: Int, state: CampusUiState, draft: CampusConfig, update: (CampusConfig) -> Unit,
    enableHttp: () -> Unit, skip: () -> Unit, back: () -> Unit, next: () -> Unit,
    finish: (Boolean) -> Unit
) {
    val language = LocalLanguage.current
    val colors = MaterialTheme.colorScheme
    val titles = listOf("校区与网络", "运营商与账号", "自动守护", "核对配置")
    val error = when (step) {
        1 -> draft.networkError()
        2 -> draft.accountError()
        else -> null
    }
    BackHandler { if (step == 1) skip() else back() }
    Surface(Modifier.fillMaxSize(), color = colors.background) {
        Column(Modifier.safeDrawingPadding().imePadding().padding(horizontal = 16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("CampusLink", Modifier.weight(1f), fontWeight = FontWeight.Bold, color = colors.primary)
                TextButton(onClick = { language.select(!language.english) }) {
                    Text(if (language.english) "中文" else "EN")
                }
                TextButton(onClick = skip) { Text(ui("稍后配置")) }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                repeat(titles.size) { i ->
                    Box(Modifier.weight(1f).height(5.dp).background(
                        if (i < step) colors.primary else colors.outlineVariant, CircleShape
                    ))
                }
            }
            key(step) {
                Column(
                    Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(vertical = 16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(ui(titles[step - 1]), Modifier.weight(1f), fontSize = 23.sp, fontWeight = FontWeight.Bold)
                        Text("$step / 4", color = colors.primary, fontWeight = FontWeight.Bold)
                    }
                    when (step) {
                        1 -> {
                            Note("在教学区选 NTY。在宿舍填自己的路由器名称。")
                            Sheet("校区档案") { CampusFields(draft, update) }
                            Sheet("信任的网络") { NetworkFields(state, draft, update) }
                        }
                        2 -> {
                            Note("选择已绑定的运营商。只连接 Wi-Fi 时，学号和密码都留空。")
                            Sheet("校园账号") { LoginFields(draft, update, enableHttp) }
                        }
                        3 -> {
                            Note("想在切换网络后自动登录，请同时开启自动认证和后台守护。")
                            ProtectionFields(draft, update)
                        }
                        4 -> {
                            Sheet("配置摘要") {
                                ReviewLine("校区档案", ui(campusOptions.first { it.first == draft.campusId }.second))
                                ReviewLine("信任 Wi-Fi", draft.allowedSsids.joinToString(" · ").ifBlank { ui("免定位识别") })
                                if (draft.user.isBlank()) {
                                    ReviewLine("校园账号", ui("仅重连 Wi-Fi 模式"))
                                } else {
                                    ReviewLine("校园账号", ui(draft.carrier.label) + " · ••••" + draft.user.trim().takeLast(2))
                                    ReviewLine("传输安全", ui(if (draft.allowHttp) "已允许 HTTP" else "仅 HTTPS"))
                                }
                                ReviewLine("自动认证", ui(if (draft.autoLogin) "已启用" else "已关闭"))
                                ReviewLine("后台 Wi-Fi 守护", ui(if (draft.guardianEnabled) "已启用" else "已关闭"))
                            }
                            Note("保存后回到概览查看连接结果。")
                            if (!draft.guardianEnabled) {
                                TextButton(onClick = { finish(true) }, modifier = Modifier.fillMaxWidth()) {
                                    Text(ui("仅保存"))
                                }
                            }
                        }
                    }
                }
            }
            if (error != null) Text(ui(error), color = colors.error, fontSize = 13.sp)
            Row(Modifier.padding(vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                if (step > 1) OutlinedButton(onClick = back) { Text(ui("上一步")) }
                Button(
                    onClick = { if (step == 4) finish(false) else next() },
                    enabled = error == null, modifier = Modifier.weight(1f)
                ) { Text(ui(if (step == 4) "保存并检查网络" else "下一步")) }
            }
        }
    }
}

@Composable
private fun ReviewLine(label: String, value: String) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(ui(label), Modifier.weight(1f), fontSize = 14.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(value, Modifier.weight(1.3f), fontSize = 14.sp, fontWeight = FontWeight.Medium)
    }
}
