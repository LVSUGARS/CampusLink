package com.lvsugars.campuslink

import android.content.Context
import android.content.Intent
import android.graphics.Color as AndroidColor
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.view.WindowCompat
import androidx.lifecycle.viewmodel.compose.viewModel
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            val vm: CampusViewModel = viewModel()
            val state by vm.uiState.collectAsState()
            LaunchedEffect(Unit) {
                if (savedInstanceState == null && state.config.guardianEnabled) {
                    CampusGuardianService.start(this@MainActivity)
                }
            }
            val language = remember { Language.of(applicationContext) }
            CampusLinkTheme(state.config.themeMode) { dark ->
                DisposableEffect(dark) {
                    enableEdgeToEdge(
                        statusBarStyle = if (dark) {
                            SystemBarStyle.dark(AndroidColor.TRANSPARENT)
                        } else {
                            SystemBarStyle.light(AndroidColor.TRANSPARENT, AndroidColor.TRANSPARENT)
                        },
                        navigationBarStyle = if (dark) {
                            SystemBarStyle.dark(AndroidColor.TRANSPARENT)
                        } else {
                            SystemBarStyle.light(AndroidColor.TRANSPARENT, AndroidColor.TRANSPARENT)
                        }
                    )
                    onDispose {}
                }
                SideEffect {
                    WindowCompat.getInsetsController(window, window.decorView).apply {
                        isAppearanceLightStatusBars = !dark
                        isAppearanceLightNavigationBars = !dark
                    }
                }
                CompositionLocalProvider(LocalLanguage provides language) {
                    CampusLinkApp(vm, state, dark) {
                        CampusGuardianService.stop(this@MainActivity)
                        finishAndRemoveTask()
                    }
                }
            }
        }
    }
}

private val CampusConfig.needsHttp: Boolean
    get() = campusId == "njts-pukou" && user.isNotBlank() && !allowHttp

private enum class Page(val title: String, val label: String, val icon: ImageVector) {
    Overview("网络概览", "概览", Icons.Rounded.Dashboard),
    Diagnostics("链路诊断", "诊断", Icons.Rounded.NetworkCheck),
    History("连接记录", "记录", Icons.Rounded.History),
    Account("连接配置", "配置", Icons.Rounded.Tune)
}

@Composable
@OptIn(ExperimentalLayoutApi::class)
private fun CampusLinkApp(vm: CampusViewModel, state: CampusUiState, dark: Boolean, exit: () -> Unit) {
    var page by rememberSaveable { mutableStateOf(Page.Overview) }
    var section by rememberSaveable { mutableStateOf<ConfigSection?>(null) }
    fun navigate(destination: Page, detail: ConfigSection? = null) {
        section = detail
        page = destination
    }
    val language = LocalLanguage.current
    val snackbar = remember { SnackbarHostState() }
    val palette = MaterialTheme.colorScheme
    // Keep edits in memory across pages without serializing credentials to saved state.
    val stored = state.config.copy(themeMode = ThemeMode.SYSTEM)
    var edits by remember(stored) { mutableStateOf(stored) }
    val setup = vm.setup
    val draft = (setup?.config ?: edits).copy(themeMode = state.config.themeMode)
    fun edit(config: CampusConfig) {
        if (setup != null) vm.setup = setup.copy(config = config)
        else edits = config.copy(themeMode = ThemeMode.SYSTEM)
    }
    fun startSetup() {
        vm.setup = SetupDraft(draft)
    }
    var pendingHttp by remember { mutableStateOf<((CampusConfig) -> Unit)?>(null) }
    val form = draft.copy(user = draft.user.trim(), dormWifi = draft.dormWifi.trim())
    fun submit(action: (CampusConfig) -> Unit) {
        if (form.needsHttp) pendingHttp = action else action(form)
    }
    if (pendingHttp != null) {
        AlertDialog(
            onDismissRequest = { pendingHttp = null },
            title = { Text(ui("允许校内 HTTP 明文登录？")) },
            text = { Text(ui(if (draft.campusId == "njts-pukou")
                "浦口校区网页登录需要开启此项。HTTP 会明文发送密码，请仅在可信校园网使用。"
                else "当学校 HTTPS 证书校验失败时，应用将通过 HTTP 提交密码。密码可能被窃听或记录，请仅在可信校园 Wi-Fi 使用。")) },
            dismissButton = { TextButton(onClick = { pendingHttp = null }) { Text(ui("取消")) } },
            confirmButton = {
                Button(onClick = {
                    edit(draft.copy(allowHttp = true))
                    pendingHttp?.invoke(form.copy(allowHttp = true))
                    pendingHttp = null
                }) { Text(ui("我了解风险，允许")) }
            }
        )
    }
    if (setup != null) {
        SetupWizard(
            setup.step, state, draft, ::edit,
            enableHttp = { pendingHttp = {} },
            skip = vm::skipSetup,
            back = { vm.setup = setup.copy(step = setup.step - 1) },
            next = {
                if (setup.step == 2) submit { vm.setup = SetupDraft(it, 3) }
                else vm.setup = setup.copy(step = setup.step + 1)
            },
            finish = { checkOnly ->
                submit {
                    vm.saveConfig(it, checkOnly)
                    edits = it.copy(themeMode = ThemeMode.SYSTEM)
                    navigate(Page.Overview)
                }
            }
        )
        return
    }
    BackHandler(page != Page.Overview) {
        if (section != null) section = null else navigate(Page.Overview)
    }
    LaunchedEffect(state.toastMessage) {
        state.toastMessage?.let {
            snackbar.showSnackbar(language.text(it))
            vm.consumeToast()
        }
    }
    LaunchedEffect(page) {
        if (page == Page.Diagnostics && !state.diagBusy && state.diagItems.isEmpty()) vm.runDiagnostics()
    }
    val safeSystemInsets = WindowInsets.systemBars.union(WindowInsets.displayCutout)
    val topSafeInsets = WindowInsets.statusBars.union(WindowInsets.displayCutout)
        .only(WindowInsetsSides.Top + WindowInsetsSides.Horizontal)
    val bottomSafeInsets = WindowInsets.navigationBars.union(WindowInsets.displayCutout)
        .only(WindowInsetsSides.Bottom + WindowInsetsSides.Horizontal)
    Scaffold(
        contentWindowInsets = safeSystemInsets,
        snackbarHost = { SnackbarHost(snackbar) },
        topBar = {
            Surface(color = palette.background) {
                Row(
                    Modifier.fillMaxWidth()
                        .windowInsetsPadding(topSafeInsets)
                        .padding(start = 20.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    if (section != null) {
                        IconButton(onClick = { section = null }) {
                            Icon(Icons.Rounded.ArrowBack, ui("返回"))
                        }
                    }
                    Text(ui(section?.title ?: page.title), Modifier.weight(1f), fontSize = if (language.english) 19.sp else 22.sp,
                        fontWeight = FontWeight.Bold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    if (page == Page.Overview && state.config.guardianEnabled) {
                        IconButton(onClick = { navigate(Page.Account, ConfigSection.Guard) }) {
                            Icon(Icons.Rounded.VerifiedUser, ui("已启用后台守护"), tint = palette.secondary)
                        }
                    }
                    if (page == Page.Overview) {
                        IconButton(onClick = { vm.refreshStatus(checkOnly = true) }, enabled = !state.snapshot.busy) {
                            Icon(Icons.Rounded.Refresh, ui("重新检测"))
                        }
                    }
                    TextButton(
                        onClick = { language.select(!language.english) },
                        contentPadding = PaddingValues(2.dp),
                        modifier = Modifier.width(48.dp)
                    ) { Text(if (language.english) "中文" else "EN", fontWeight = FontWeight.Bold) }
                    IconButton(onClick = vm::cycleTheme) {
                        val mode = state.config.themeMode
                        val icon = when (mode) {
                            ThemeMode.DARK -> Icons.Rounded.DarkMode
                            ThemeMode.LIGHT -> Icons.Rounded.LightMode
                            ThemeMode.SYSTEM -> Icons.Rounded.BrightnessAuto
                        }
                        Icon(icon, ui("切换主题，当前为" + mode.label))
                    }
                }
            }
        },
        bottomBar = {
            Column(Modifier.imePadding()) {
                if (edits != stored) {
                    Surface(
                        color = palette.surface,
                        shadowElevation = 6.dp,
                        border = BorderStroke(1.dp, palette.outlineVariant.copy(alpha = .7f))
                    ) {
                        Row(
                            Modifier.fillMaxWidth()
                                .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal))
                                .padding(horizontal = 12.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(ui("有未保存的更改"), Modifier.weight(1f), fontSize = 12.sp)
                            TextButton(onClick = { edits = stored }) { Text(ui("还原")) }
                            Button(onClick = { submit { vm.saveConfig(it) } }) {
                                Text(if (language.english) "Save" else "保存并应用")
                            }
                        }
                    }
                }
                if (WindowInsets.isImeVisible) return@Column
                HorizontalDivider(color = palette.outlineVariant.copy(alpha = .55f))
                NavigationBar(
                    containerColor = palette.surface,
                    tonalElevation = 0.dp,
                    windowInsets = bottomSafeInsets
                ) {
                    Page.entries.forEach { destination ->
                        NavigationBarItem(
                            selected = page == destination,
                            onClick = { navigate(destination) },
                            icon = { Icon(destination.icon, null) },
                            label = { Text(if (language.english && destination == Page.Account) "Setup" else ui(destination.label), fontSize = 11.sp, maxLines = 1) },
                            colors = NavigationBarItemDefaults.colors(
                                indicatorColor = palette.primaryContainer,
                                selectedIconColor = palette.primary,
                                selectedTextColor = palette.primary
                            )
                        )
                    }
                }
            }
        }
    ) { insets ->
        key(page, section) {
            Column(
                Modifier.padding(insets).consumeWindowInsets(insets).fillMaxSize()
                    .background(Brush.verticalGradient(listOf(palette.primary.copy(alpha = .055f), Color.Transparent)))
                    .verticalScroll(rememberScrollState()).padding(16.dp, 6.dp, 16.dp, 22.dp),
                verticalArrangement = Arrangement.spacedBy(16.dp)
            ) {
                when (page) {
                    Page.Overview -> Overview(state, dark, {
                        if (it == Page.Account && state.config.user.isBlank()) startSetup()
                        else if (it == Page.Account) navigate(it, ConfigSection.Login)
                        else navigate(it)
                    }) {
                        vm.refreshStatus(manualRepair = true)
                    }
                    Page.Diagnostics -> Diagnostics(state, vm::runDiagnostics, vm::runDnsBenchmark) {
                        navigate(Page.Account, ConfigSection.Guard)
                    }
                    Page.History -> History(state)
                    Page.Account -> when (section) {
                        null -> ConfigurationHome(draft, ::startSetup, exit) { section = it }
                        ConfigSection.Login -> Account(state, draft, ::edit, vm,
                            enableHttp = { pendingHttp = {} },
                            testLogin = { submit(vm::testAutoLogin) }
                        )
                        ConfigSection.Network -> Sheet("信任的网络") { NetworkFields(state, draft, ::edit) }
                        ConfigSection.Guard -> ProtectionFields(draft, ::edit)
                        ConfigSection.Appearance -> Preferences(draft, vm::cycleTheme)
                    }
                }
            }
        }
    }
}

@Composable
internal fun Sheet(title: String, content: @Composable ColumnScope.() -> Unit) {
    Surface(
        Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp), shadowElevation = 1.dp,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = .55f))
    ) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(ui(title), fontSize = 17.sp, fontWeight = FontWeight.Bold)
            content()
        }
    }
}

@Composable
internal fun Note(text: String, modifier: Modifier = Modifier) {
    Text(ui(text), modifier, color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 13.sp, lineHeight = 20.sp)
}

@Composable
private fun Overview(state: CampusUiState, dark: Boolean, navigate: (Page) -> Unit, reconnect: () -> Unit) {
    val snap = state.snapshot
    val wifi = snap.wifi
    val online = snap.internetStatus == "可访问"
    val configure = state.config.user.isBlank() || state.config.needsHttp
    val compact = LocalConfiguration.current.screenHeightDp < 700
    var retry by remember { mutableStateOf(false) }
    if (retry) {
        AlertDialog(
            onDismissRequest = { retry = false },
            title = { Text(ui("恢复认证并重试？")) },
            text = { Text(ui("校园网曾拒绝登录。重连会解除暂停并重新提交保存的凭据。")) },
            dismissButton = {
                TextButton(onClick = {
                    retry = false
                    navigate(Page.Account)
                }) { Text(ui("核对账号")) }
            },
            confirmButton = {
                Button(onClick = {
                    retry = false
                    reconnect()
                }) { Text(ui("已核对，重试")) }
            }
        )
    }
    val title = when {
        snap.busy -> "正在检测网络"
        snap.tone == "ok" && snap.portalStatus == "已认证" -> "校园网已连接"
        else -> snap.headline
    }
    val heroBorder = if (dark) Color(0xFF274464) else Color(0x99B8D3EC)
    Box(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).border(1.dp, heroBorder, RoundedCornerShape(18.dp)),
        contentAlignment = Alignment.Center
    ) {
        Image(
            painterResource(if (dark) R.drawable.lake_night else R.drawable.lake), null,
            Modifier.matchParentSize(), contentScale = ContentScale.Crop, alignment = Alignment.CenterEnd
        )
        Box(
            Modifier.matchParentSize().background(
                Brush.verticalGradient(
                    if (dark) listOf(Color(0x14050C1A), Color(0x5C060E1E), Color(0xA8060E1E))
                    else listOf(Color(0x0AFFFFFF), Color(0x52F0F7FF), Color(0x99EBF5FF))
                )
            )
        )
        Canvas(Modifier.matchParentSize()) {
            val grid = Color.White.copy(alpha = .06f)
            val step = 32.dp.toPx()
            for (i in 1..(size.width / step).toInt()) {
                drawLine(grid, Offset(i * step, 0f), Offset(i * step, size.height), 1.dp.toPx())
            }
            for (i in 1..(size.height / step).toInt()) {
                drawLine(grid, Offset(0f, i * step), Offset(size.width, i * step), 1.dp.toPx())
            }
        }
        Column(
            Modifier.padding(horizontal = 16.dp, vertical = if (compact) 10.dp else 20.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            SignalOrb(snap, dark, compact)
            Text(ui(title), fontSize = 23.sp, fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
            Spacer(Modifier.height(8.dp))
            val dotColor = when {
                snap.busy || snap.tone == "working" -> MaterialTheme.colorScheme.primary
                snap.tone == "danger" -> MaterialTheme.colorScheme.error
                snap.tone == "ok" || snap.tone == "vpn" -> MaterialTheme.colorScheme.secondary
                else -> MaterialTheme.colorScheme.tertiary
            }
            Surface(
                shape = CircleShape,
                color = if (dark) Color(0xA60A1930) else Color(0xC8FFFFFF),
                border = BorderStroke(1.dp, if (dark) Color(0x3D91D4FF) else Color(0xD8FFFFFF))
            ) {
                Row(
                    Modifier.padding(horizontal = 13.dp, vertical = 5.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Box(Modifier.size(7.dp).background(dotColor, CircleShape))
                    Text(
                        when {
                            !wifi.connected -> ui("等待无线连接")
                            snap.portalStatus == "已认证" -> wifi.ssid.ifBlank { "Wi-Fi" } + " · " + ui(state.config.carrier.label)
                            else -> wifi.ssid.ifBlank { "Wi-Fi" }
                        },
                        maxLines = 1, overflow = TextOverflow.Ellipsis,
                        color = if (dark) Color(0xFFE3F3FF) else Color(0xFF1F3554),
                        fontWeight = FontWeight.SemiBold, fontSize = 13.sp
                    )
                }
            }
            Spacer(Modifier.height(16.dp))
            Button(
                onClick = {
                    when {
                        configure -> navigate(Page.Account)
                        snap.pausedReason.isNotBlank() -> retry = true
                        else -> reconnect()
                    }
                },
                enabled = configure || !snap.busy,
                shape = RoundedCornerShape(12.dp),
                border = BorderStroke(1.dp, if (dark) Color(0x7863CAFF) else Color(0x28125CDC)),
                elevation = ButtonDefaults.buttonElevation(defaultElevation = if (dark) 2.dp else 3.dp),
                colors = ButtonDefaults.buttonColors(
                    containerColor = if (configure) MaterialTheme.colorScheme.primary else if (dark) Color(0xD6123056) else Color(0xF5FFFFFF),
                    contentColor = if (configure) MaterialTheme.colorScheme.onPrimary else if (dark) Color(0xFFEEF7FF) else Color(0xFF1051BC)
                )
            ) {
                Icon(if (configure) Icons.Rounded.Person else Icons.Rounded.Refresh, null, Modifier.size(18.dp))
                Spacer(Modifier.width(7.dp))
                Text(ui(if (state.config.needsHttp) "开启 HTTP 登录" else if (configure) "开始配置" else if (snap.busy) "正在检测" else "立即重连"), fontWeight = FontWeight.SemiBold)
            }
        }
    }
    if (!snap.busy && snap.message.isNotBlank() && snap.message != "校园网认证与多源外网检测均正常。") {
        Note(snap.message, Modifier.padding(horizontal = 6.dp))
    }
    LiveTraffic()
    Sheet("连接详情") {
        val gatewayLabel = ui("网关")
        Detail(Icons.Rounded.Wifi, "无线网络", if (wifi.connected) "${wifi.signalPercent}%" else "未连接",
            listOf(wifi.ssid, wifi.ipv4, wifi.gateway.takeIf { it.isNotBlank() }?.let { "$gatewayLabel $it" }.orEmpty()).filter(String::isNotBlank).joinToString(" · "), signal = wifi.signalPercent.takeIf { wifi.connected })
        Detail(Icons.Rounded.VerifiedUser, "校园认证", snap.portalStatus,
            state.config.carrier.label + " · " + if (state.config.allowHttp) "允许 HTTP" else "仅 HTTPS", snap.portalStatus == "已认证")
        val route = when {
            snap.route.vpnActive -> "VPN 隧道"
            snap.route.proxyActive -> "系统代理"
            else -> "系统直连"
        }
        Detail(Icons.Rounded.AccountTree, "网络路径", route,
            snap.route.detail + (snap.dnsMs?.let { " · DNS ${it} ms" } ?: ""))
        val results = snap.probes?.results.orEmpty().joinToString("\n") { it.label + " · " + it.detail }
        Detail(Icons.Rounded.Public, "互联网", snap.internetStatus,
            results.ifBlank { snap.probes?.detail.orEmpty() }, online)
        Note("检测于 ${snap.checkedAt}" + (snap.latencyMs?.let { "   ·   延迟 $it ms" } ?: ""))
        OutlinedButton(onClick = { navigate(Page.Diagnostics) }, modifier = Modifier.fillMaxWidth()) { Text(ui("链路诊断")) }
    }
    Sheet("最近动态") {
        val recent = state.events.take(3)
        recent.forEachIndexed { index, event ->
            RecentEvent(event, latest = index == 0, last = index == recent.lastIndex)
        }
        if (state.events.isEmpty()) Note("暂无运行记录")
        TextButton(onClick = { navigate(Page.History) }) { Text(ui("全部记录")) }
    }
}

@Composable
private fun SignalOrb(snap: NetworkSnapshot, dark: Boolean, compact: Boolean) {
    val working = snap.busy || snap.tone == "working"
    val healthy = snap.tone == "ok" || snap.tone == "vpn"
    val glow = when {
        working || healthy -> Color(0xFF147DFF)
        snap.tone == "danger" -> Color(0xFFE13F65)
        else -> Color(0xFFE98719)
    }
    Box(Modifier.size(if (compact) 104.dp else 156.dp), contentAlignment = Alignment.Center) {
        Canvas(Modifier.matchParentSize()) {
            val halo = size.minDimension / 2
            val rim = Color.White.copy(alpha = if (dark) .37f else .72f)
            drawCircle(Brush.radialGradient(listOf(glow.copy(alpha = .5f), Color.Transparent)), halo)
            val signal = if (snap.wifi.connected) snap.wifi.signalPercent else 0
            val active = if (dark) Color(0xFF61F6FF) else Color(0xFF1664DF)
            repeat(100) { tick ->
                rotate(tick * 3.6f) {
                    drawLine(
                        if (tick < signal) active else rim,
                        center - Offset(0f, halo * .84f), center - Offset(0f, halo * .93f),
                        2.dp.toPx()
                    )
                }
            }
            drawCircle(rim, halo * .76f, style = Stroke(1.dp.toPx()))
            drawCircle(rim.copy(alpha = if (dark) .12f else .28f), halo * .65f)
            drawCircle(rim, halo * .65f, style = Stroke(1.dp.toPx()))
        }
        Box(
            Modifier.size(if (compact) 58.dp else 84.dp).clip(CircleShape)
                .background(Brush.verticalGradient(listOf(Color(0xFF98F6FF), glow, glow)))
                .background(Brush.verticalGradient(listOf(Color.Transparent, Color(0x280D043A))))
                .border(1.dp, Color.White.copy(alpha = .6f), CircleShape),
            contentAlignment = Alignment.Center
        ) {
            if (working) {
                CircularProgressIndicator(Modifier.size(34.dp), color = Color.White)
            } else {
                Icon(if (snap.wifi.connected) Icons.Rounded.Wifi else Icons.Rounded.WifiOff, null, Modifier.size(if (compact) 32.dp else 46.dp), Color.White)
            }
        }
        if (healthy && !working) {
            val offset = if (compact) 20.dp else 30.dp
            Icon(Icons.Rounded.CheckCircle, null,
                Modifier.offset(offset, offset).size(if (compact) 20.dp else 26.dp).background(Color.White, CircleShape), Color(0xFF05AC86))
        }
    }
}

@Composable
private fun Detail(
    icon: ImageVector, name: String, value: String, description: String,
    good: Boolean = false, signal: Int? = null
) {
    var expanded by remember { mutableStateOf(false) }
    val colors = MaterialTheme.colorScheme
    val dark = colors.surface.luminance() < .5f
    val tint = when {
        value == "未连接" || value == "检测失败" -> colors.error
        value == "未认证" || value == "重定向至认证页" -> colors.tertiary
        icon == Icons.Rounded.VerifiedUser -> if (good) colors.secondary else colors.onSurfaceVariant
        icon == Icons.Rounded.AccountTree -> if (dark) Color(0xFFB297FF) else Color(0xFF7350D6)
        icon == Icons.Rounded.Public -> if (dark) Color(0xFF3BDDED) else Color(0xFF007683)
        else -> colors.primary
    }
    val shape = RoundedCornerShape(12.dp)
    Row(
        Modifier.fillMaxWidth().clip(shape)
            .background(Brush.horizontalGradient(listOf(tint.copy(alpha = .12f), tint.copy(alpha = .04f))))
            .border(1.dp, tint.copy(alpha = if (expanded) .55f else .2f), shape)
            .clickable(enabled = description.isNotEmpty()) { expanded = !expanded }.padding(10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        Icon(icon, null, Modifier.size(32.dp).background(tint.copy(alpha = .12f), CircleShape).padding(6.dp), tint)
        Text(ui(name), Modifier.weight(1f), fontSize = 14.sp)
        if (signal != null) {
            Row(Modifier.height(14.dp), verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                repeat(4) { i ->
                    val bar = colors.primary.copy(alpha = if (signal > 25 * i) 1f else .2f)
                    Box(Modifier.width(3.dp).fillMaxHeight((i + 1) / 4f).background(bar, CircleShape))
                }
            }
        }
        Text(ui(value), modifier = Modifier.widthIn(max = 112.dp), color = if (good) colors.secondary else tint, fontSize = 14.sp, fontWeight = FontWeight.Bold)
        if (description.isNotEmpty()) Icon(
            if (expanded) Icons.Rounded.ExpandLess else Icons.Rounded.ExpandMore,
            ui(if (expanded) "收起详情" else "展开详情"), Modifier.size(18.dp), colors.onSurfaceVariant
        )
    }
    AnimatedVisibility(visible = expanded && description.isNotEmpty()) {
        val info = if (icon == Icons.Rounded.Wifi) description else ui(description)
        Text(info, Modifier.padding(start = 8.dp, end = 8.dp, bottom = 6.dp),
            color = colors.onSurfaceVariant, fontSize = 13.sp, lineHeight = 20.sp)
    }
}

@Composable
private fun RecentEvent(entry: EventEntry, latest: Boolean, last: Boolean) {
    val palette = MaterialTheme.colorScheme
    val (icon, color, category) = when {
        listOf("失败", "暂停", "异常", "拒绝", "断开", "未连接", "受限", "超时", "无法", "未通过", "不通", "未认证").any { it in entry.text } ->
            Triple(Icons.Rounded.NetworkCheck, palette.tertiary, "需要关注")
        "认证成功" in entry.text || "登录成功" in entry.text || "正在登录" in entry.text ->
            Triple(Icons.Rounded.VerifiedUser, palette.primary, "校园认证")
        listOf("正常", "恢复", "已连接").any { it in entry.text } -> Triple(Icons.Rounded.Wifi, palette.secondary, "连接状态")
        "检测" in entry.text || "探测" in entry.text -> Triple(Icons.Rounded.NetworkCheck, palette.onSurfaceVariant, "网络检测")
        else -> Triple(Icons.Rounded.History, palette.onSurfaceVariant, "系统动态")
    }
    val shape = RoundedCornerShape(12.dp)
    Box(Modifier.fillMaxWidth()) {
        Canvas(Modifier.matchParentSize()) {
            val x = 27.dp.toPx()
            if (!latest) drawLine(palette.outlineVariant, Offset(x, -6.dp.toPx()), Offset(x, 6.dp.toPx()), 1.dp.toPx())
            if (!last) drawLine(color.copy(alpha = .35f), Offset(x, 46.dp.toPx()), Offset(x, size.height + 6.dp.toPx()), 1.dp.toPx())
        }
        val highlight = if (latest) Modifier.background(color.copy(alpha = .08f), shape)
            .border(1.dp, color.copy(alpha = .2f), shape) else Modifier
        Row(highlight.padding(10.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Icon(icon, null, Modifier.size(34.dp).background(color.copy(alpha = .12f), CircleShape)
                .border(1.dp, color.copy(alpha = .3f), CircleShape).padding(8.dp), color)
            Column {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(ui(category), Modifier.weight(1f), fontSize = 14.sp, fontWeight = FontWeight.Bold, color = color)
                    Text(entry.time, fontFamily = FontFamily.Monospace, fontSize = 12.sp, color = palette.onSurfaceVariant)
                }
                Text(ui(entry.text), color = palette.onSurfaceVariant, fontSize = 13.sp, lineHeight = 20.sp,
                    maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
        }
    }
}

@Composable
private fun Event(entry: EventEntry) {
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(ui(entry.time), fontSize = 13.sp, color = MaterialTheme.colorScheme.primary)
        Note(entry.text)
    }
}

@Composable
@OptIn(ExperimentalLayoutApi::class)
private fun History(state: CampusUiState) {
    var outages by rememberSaveable { mutableStateOf(false) }
    val format = remember { SimpleDateFormat("MM-dd HH:mm", Locale.CHINA) }
    val context = LocalContext.current
    FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        FilterChip(!outages, { outages = false }, { Text(ui("运行日志")) })
        FilterChip(outages, { outages = true }, { Text(ui("掉线记录")) })
        OutlinedButton(onClick = { shareSanitizedReport(context, state) }) {
            Text(ui("导出脱敏日志"), fontSize = 12.sp)
        }
    }
    Sheet(if (outages) "近 30 天" else "本次运行") {
        if (outages) {
            if (state.outages.isEmpty()) Note("暂无掉线记录")
            state.outages.forEach { record ->
                Event(EventEntry(format.format(Date(record.startEpochSec * 1000)), record.reason + " · " + record.result))
            }
        } else {
            if (state.events.isEmpty()) Note("暂无运行记录")
            state.events.forEach { Event(it) }
        }
    }
}

private fun shareSanitizedReport(context: Context, state: CampusUiState) {
    val snap = state.snapshot
    val report = buildString {
        appendLine("# CampusLink Android Diagnostic Report")
        appendLine("- Version: v${BuildConfig.VERSION_NAME}")
        appendLine("- Campus Profile: ${state.config.campusId} (${state.config.effectivePortalHost})")
        appendLine("- Wi-Fi: ${if (snap.wifi.connected) "${snap.wifi.ssid.ifBlank { "hidden" }} (${snap.wifi.signalPercent}%)" else "Disconnected"}")
        appendLine("- Status: Portal=${snap.portalStatus}, Internet=${snap.internetStatus}, Route=${snap.route.detail}")
        appendLine("- Latency: ${snap.latencyMs ?: "-"} ms, DNS: ${snap.dnsMs ?: "-"} ms")
        appendLine()
        appendLine("## Events (${state.events.size})")
        state.events.take(40).forEach { appendLine("- [${it.time}] ${it.text}") }
    }
    val intent = Intent(Intent.ACTION_SEND).apply {
        type = "text/plain"
        putExtra(Intent.EXTRA_SUBJECT, "CampusLink Diagnostic Report")
        putExtra(Intent.EXTRA_TEXT, report)
    }
    runCatching {
        context.startActivity(Intent.createChooser(intent, "Export Report").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }
}

@Composable
@OptIn(ExperimentalLayoutApi::class)
private fun Diagnostics(state: CampusUiState, scan: () -> Unit, benchDns: () -> Unit, openGuard: () -> Unit) {
    val context = LocalContext.current
    val colors = MaterialTheme.colorScheme
    val priority = mapOf("warn" to 0, "info" to 1, "ok" to 2)
    val sorted = state.diagItems.sortedBy { priority[it.level] }
    var onlyIssues by remember { mutableStateOf(false) }
    val count = sorted.count { it.level != "ok" }
    Sheet(if (state.diagBusy) "正在检查网络" else "$count 项需要核对") {
        if (state.diagBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
        Note("只读检查 Wi-Fi、认证、路由与系统权限等 8 个项目。")
        if (!state.diagBusy && state.diagItems.isNotEmpty()) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                state.diagItems.forEach { item ->
                    val segColor = when (item.level) {
                        "warn" -> colors.error
                        "info" -> colors.tertiary
                        else -> colors.secondary
                    }
                    Box(Modifier.weight(1f).height(6.dp).clip(CircleShape).background(segColor))
                }
            }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Button(onClick = scan, enabled = !state.diagBusy) { Text(ui("重新检查")) }
            FilterChip(onlyIssues, { onlyIssues = !onlyIssues }, { Text(ui("仅看待处理")) })
        }
    }
    Sheet("网速优化") {
        Note("实测公共 DNS 解析延迟，推荐在系统「私人 DNS」中填写最快的 DoT 地址以降低网页打开延迟。")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Button(onClick = benchDns, enabled = !state.dnsBenchBusy) {
                Text(ui(if (state.dnsBenchBusy) "测速中…" else "DNS 测速与评估"))
            }
            OutlinedButton(onClick = { openAndroidSetting(context, "wireless") }) {
                Text(ui("网络设置"))
            }
        }
        if (state.dnsBenchBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
        state.dnsBench.forEachIndexed { idx, item ->
            val best = idx == 0 && item.ms != null
            val tint = if (best) colors.secondary else colors.primary
            val shape = RoundedCornerShape(12.dp)
            Row(
                Modifier.fillMaxWidth().clip(shape)
                    .background(tint.copy(alpha = if (best) .10f else .04f))
                    .border(1.dp, tint.copy(alpha = if (best) .35f else .18f), shape)
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Column(Modifier.weight(1f)) {
                    Text(ui(item.name) + if (best) " · " + ui("最快推荐") else "", fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                    Text("${item.ip} · ${item.dohHost}", fontFamily = FontFamily.Monospace, fontSize = 11.sp, color = colors.onSurfaceVariant)
                }
                Text(
                    item.ms?.let { "$it ms" } ?: ui("超时"),
                    fontFamily = FontFamily.Monospace,
                    fontWeight = FontWeight.Bold,
                    color = if (item.ms != null && item.ms <= 30) colors.secondary else colors.onSurface
                )
            }
        }
    }
    if (!state.diagBusy) {
        Sheet("检查结果") {
            if (onlyIssues && count == 0) Note("暂无待处理项目")
            sorted.filter { !onlyIssues || it.level != "ok" }.forEach { item ->
                val (status, tint) = when (item.level) {
                    "warn" -> "异常" to colors.error
                    "info" -> "需核对" to colors.tertiary
                    else -> "正常" to colors.secondary
                }
                val itemShape = RoundedCornerShape(13.dp)
                Column(
                    Modifier.fillMaxWidth().clip(itemShape)
                        .background(tint.copy(alpha = .07f))
                        .border(1.dp, tint.copy(alpha = .24f), itemShape)
                        .padding(13.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Text(ui(item.title), Modifier.weight(1f), fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
                        Surface(shape = CircleShape, color = tint.copy(alpha = .15f)) {
                            Text(
                                ui(status),
                                Modifier.padding(horizontal = 9.dp, vertical = 2.dp),
                                color = tint, fontSize = 11.sp, fontWeight = FontWeight.SemiBold
                            )
                        }
                    }
                    Note(item.message)
                    if (!item.actionLabel.isNullOrBlank() && !item.settingsAction.isNullOrBlank()) {
                        OutlinedButton(onClick = {
                            if (item.settingsAction == "guard") openGuard()
                            else openAndroidSetting(context, item.settingsAction)
                        }) { Text(ui(item.actionLabel)) }
                    }
                }
            }
        }
    }
}

private fun openAndroidSetting(context: Context, action: String) {
    val intent = when (action) {
        "wifi" -> Intent(Settings.ACTION_WIFI_SETTINGS)
        "vpn" -> Intent(Settings.ACTION_VPN_SETTINGS)
        else -> Intent(Settings.ACTION_WIRELESS_SETTINGS)
    }.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

    runCatching { context.startActivity(intent) }.onFailure {
        runCatching {
            context.startActivity(Intent(Settings.ACTION_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
    }
}
