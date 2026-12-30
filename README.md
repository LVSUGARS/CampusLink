# CampusLink 校园网助手

![Platforms](https://img.shields.io/badge/Platform-Windows%20%7C%20Android%20%7C%20macOS%20Beta-0ea5e9?style=flat-square)
![Languages](https://img.shields.io/badge/UI-中文%20%2F%20English-38bdf8?style=flat-square)
![Tests](https://img.shields.io/badge/Tests-64%20Python%20%2B%20Android%20CI-10b981?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-6366f1?style=flat-square)

面向**南京铁道职业技术学院（NJTS）**及**多校区 / Dr.COM 通用校园网**的跨平台守护与网络诊断工具（**Windows 桌面端 · Android 原生客户端 · macOS Beta**）。一次配置后自动守护断线重连、多宿舍 Wi-Fi 优选切换、VPN 分路径共存、实时流量遥测、DNS/TCP 网速优化与脱敏排障报告导出。

> 独立开源开发，未获学校官方背书。默认开箱适配南京铁道职院浦口校区（`NTY` 与宿舍网络），同时内置「多校区通用」与「自定义 Dr.COM 网关」档案，请仅用于本人有权使用的网络与账号。

---

## 界面预览

桌面面板在本机离线运行（仅监听 `127.0.0.1` 随机端口），断网时仍可正常打开；支持**浅色 / 深色 / 跟随系统**三态切换与窄窗口自适应。

Windows、macOS Beta 与 Android 均默认使用简体中文，支持一键切换 **中文 / English**（共用仓库根目录 `locales/en.json`），语言偏好持久化保存在本机，无需重新登录。

Select **EN** in the top bar or choose **Preferences → Language → English**. Your preference is saved locally on this device.

| 网络概览 · 夜景 | 网络概览 · 晨景 |
| :---: | :---: |
| ![网络概览深色界面](docs/screenshots/status-dark.png) | ![网络概览浅色界面](docs/screenshots/status-light.png) |

| English · Dark | English · Light |
| :---: | :---: |
| ![Dark overview](docs/screenshots/overview-dark-en.png) | ![Light overview](docs/screenshots/overview-en.png) |

| 断网修复 · 八项诊断与网速优化 | 账号与网络 · 多校区档案与多 Wi-Fi 管理 |
| :---: | :---: |
| ![断网修复与网速优化](docs/screenshots/diagnostics.png) | ![账号与网络设置](docs/screenshots/settings.png) |

*(以上截图均来自脱敏后的本地演示环境，不含个人账号、真实宿舍 Wi-Fi 或凭据。)*

---

## 核心特性

### 1. 多宿舍 Wi-Fi 自动切换与多校区通用适配
- **多 Wi-Fi 标签管理**：支持配置多个宿舍/实验室 Wi-Fi（最多 12 个，支持逐个添加、逗号/顿号批量输入与一键「添加当前 Wi-Fi」）。
- **信号优选自动重连**：Windows 端通过 `netsh wlan show networks mode=bssid` 对比可见信任 Wi-Fi 的信号强度，优先连接信号最强者；后台巡检每 5 秒感应 SSID 切换，在教学区 `NTY` 与宿舍多个 Wi-Fi 间移动时即时复查并自动认证。
- **多校区档案系统（`campuses.json`）**：内置「浦口校区（默认）」「多校区通用（Dr.COM 标准）」「自定义网关」三档配置，支持自定义认证网关（严格限制仅允许私网 IPv4 或 `.edu.cn`/内网域名以防 SSRF）、中国电信（`@telecom`）与自定义运营商后缀。

### 2. 专业级实时流量遥测与脱敏日志导出
- **专业实时流量面板**：支持 **20 秒 / 60 秒 / 5 分钟**三档时间窗、**暂停/继续波形**冻结尖峰、点击下载/上传卡片隔离单通道曲线；同步展示瞬时速率、峰值、均值、本次会话累计流量（KB/MB/GB）以及平均延迟、**延迟抖动（Jitter）**与丢包率。
- **运行日志检索与导出**：会话日志容量扩充至 200 条，支持按级别（全部 / 仅异常 / 仅认证）与关键字检索；提供 **「复制脱敏日志（Markdown）」** 与 **「导出诊断报告（.json）」** 一键排障（严格屏蔽密码、原始学号与面板密钥）；Android 端支持一键系统分享脱敏诊断日志。

### 3. 真实网速优化（DNS 测速 · 无线频段 · TCP 协议栈）
- **公共 DNS 实时测速**：发送真实 RFC-1035 UDP/53 查询包并发实测 **阿里 DNS / 腾讯 DNSPod / 114 DNS / 百度 DNS / Cloudflare** 的当前响应毫秒数，自动排序并标注最快推荐；经系统提权确认后**仅修改当前物理 Wi-Fi 网卡 IPv4 DNS 并清缓存**，随时可一键「恢复自动 DNS（DHCP）」。
- **无线物理链路评估**：读取 Wi-Fi 协议、信道、频段（`2.4 GHz` / `5 GHz`）与收发协商速率，处于拥堵的 2.4 GHz 频段时主动给出切换建议。
- **Windows TCP 栈体检**：检查接收窗口自动调优（`AutoTuning`）、接收端缩放（`RSS`）与易在校园路由引发卡顿的 `ECN` 标记，支持一键安全应用推荐参数。

### 4. 多源外网容错、VPN 共存与传输安全
- **分环节定位故障**：将 Wi-Fi、校内认证、DNS、VPN/代理路径与 3 源外网探测拆开展示；主探测通过时零额外开销，单点受限时自动切备用探针不误报断网。
- **VPN 物理直连共存**：Windows（`IP_UNICAST_IF`）、macOS（`IP_BOUND_IF`）与 Android（`Network.openConnection`）均将校内认证绑定至物理 Wi-Fi，外网流量继续走 VPN/代理。
- **严格 TLS 优先与防锁号保护**：默认仅通过证书校验成功的 HTTPS 提交凭据，HTTP 明文登录必须用户知情确认；测试自动登录绝不注销当前在线会话；明确拒登后以无明文 SHA-256 指纹持久化暂停，重启不反复撞错密码。

### 5. 任务栏嵌入式状态栏、首次配置向导与前台动效
- **原生 Windows 11 任务栏右侧状态块**：直接嵌入任务栏托盘旁，自动避让第三方右侧小组件并自适应深浅色主题，支持「智能综合 / 实时网速 / 信号延迟 / 精简状态」4 种模式（左键开面板、中键切模式、右键实时遥测菜单）。
- **4 步首次配置引导向导**：首次启动自动引导选择校区、一键添加当前 Wi-Fi、绑定运营商/学号与定制守护偏好，完成后一键验证连通性。
- **全组件前台专属动效**：开屏星轨动画、认证成功粒子波纹与 4 卡片链路点亮、重连雷达扫描、实时流量呼吸信标与最近动态脉冲流——切入后台自动暂停零消耗。

### 6. 八项只读体检、安全修复与校验式更新
- 只读检查物理网卡、IPv4/网关、DHCP、DNS、HOSTS、Winsock、系统代理与环境变量；一键修复严格保留静态 IP、VPN、代理、HOSTS 与环境变量，查看 HOSTS 前自动生成时间戳备份并支持一键恢复。
- Windows 应用内更新仅信任 [LVSUGARS/CampusLink Releases](https://github.com/LVSUGARS/CampusLink/releases) 正式版，安装前校验版本、文件大小与 **SHA-256 摘要**并保留 `.previous` 备份。

---

## 快速开始

### Windows 桌面端
1. 前往 [Releases](https://github.com/LVSUGARS/CampusLink/releases) 下载 `CampusLink-Windows.zip` 解压至固定目录，双击 `CampusLink.exe`（免安装 Python）。
2. 先在 Windows 中连接并保存目标校园/宿舍 Wi-Fi，确认系统位置权限允许读取 SSID。
3. 点击首页「开始配置」或打开「配置账号与网络」，选择校区、运营商和信任的 Wi-Fi，填写学号密码后点「测试自动登录」。浦口校区网页登录必须开启 HTTP 选项。HTTP 可能明文发送密码，请仅在可信校园网确认。只重连 Wi-Fi 时可留空账号密码，无需开启 HTTP。
4. 在「偏好设置」开启开机自启与断线自动重连；在「断网修复 → 网速优化」可随时测速并优选低延迟 DNS。

### Android 手机端（`android/`）
- 下载正式版 APK。v1.3.0 与 v1.2.0 调试包及 PR 预览包独立安装。首次使用新版需重新配置，并建议先关闭旧版后台守护，避免重复认证。
- 「概览 → 实时流量」显示设备总下载、上传速率和最近 20 或 60 秒曲线，包含 Wi-Fi 和移动网络。仅在概览位于前台时采样。
- 首次打开按向导选择校区和 Wi-Fi、填写账号、设置后台守护并确认。若选择稍后配置，可在「配置 → 配置向导」重新进入。浦口校区网页登录需确认 HTTP 明文风险。
- 「配置 → 后台守护」集中管理自动认证、守护通知、应用权限和电池优化。「配置」底部可检查正式版更新或退出应用。退出会停止本次守护，下次启动仍采用已保存的偏好。
- 原生 Kotlin + Jetpack Compose 实现，完整适配全面屏/挖孔屏/灵动岛顶部与底部手势安全区及输入法避让。
- 支持多宿舍 Wi-Fi、多校区档案、Android Keystore AES-256-GCM 硬件加密存储、VPN 物理 Wi-Fi 绑定、免定位特征识别、快捷设置磁贴（Quick Settings Tile）、实时 UDP/53 DNS 测速与脱敏日志分享。
- 每次提交均由 [Android APK Build](https://github.com/LVSUGARS/CampusLink/actions/workflows/android-build.yml) 自动跑通 JVM 单元测试并编译 Debug / Release APK。

### macOS 桌面端（Beta，`macos/`）
- **Beta 说明**：复用与 Windows 一致的 Dr.COM 认证内核、多校区档案、真实 DNS 测速优化与旗舰双语 UI，原生适配 **macOS 登录钥匙串（Keychain）**、`LaunchAgent` 登录自启、菜单栏常驻图标（`rumps`）与 `IP_BOUND_IF` VPN 共存，通过 [macOS Beta Build](https://github.com/LVSUGARS/CampusLink/actions/workflows/macos-build.yml) 在 `macos-latest` 自动完成单元测试与 `.app` 打包。**目前尚未在真实 Mac 设备完成校园网实机联调，标注为 Beta，欢迎有 Mac 的同学试用反馈。** 详见 [macos/README.md](macos/README.md)。

---

## 隐私与本机数据

- **仅本机回环监听**：桌面面板仅监听 `127.0.0.1` 随机端口，采用随机访问令牌与严格 `Content-Security-Policy` 防护。
- **平台原生加密存储**：Windows 使用 DPAPI（`%LOCALAPPDATA%\NJTSCampusLink\settings.bin`），macOS 使用登录钥匙串（Keychain），Android 使用 Keystore AES-256-GCM，凭据不上传任何第三方服务器。
- **脱敏导出保证**：导出的诊断报告与日志自动脱敏学号（如 `202****34`），绝不包含密码或面板密钥。

更多安全说明见 [SECURITY.md](SECURITY.md)，版本变更记录见 [CHANGELOG.md](CHANGELOG.md)。

---

## 从源码开发与构建

开发环境：Windows 10/11 x64、Python 3.12。在项目根目录使用 PowerShell 执行：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -m unittest -v
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm CampusLink.spec
```

| 文件 / 目录 | 主要职责 |
|---|---|
| `app.py` / `index.html` | 本机回环控制台、DPAPI 配置、巡检守护、日志导出与旗舰双语单文件 UI |
| `campus.py` / `campus_profiles.py` / `campuses.json` | 多校区 Dr.COM 档案、多 Wi-Fi 信号优选重连、VPN/代理与多源外网检测 |
| `speed_optimizer.py` | 真实 UDP/53 公共 DNS 并发测速、Wi-Fi 频段速率评估与安全 TCP/DNS 调优 |
| `diagnostics.py` / `monitoring.py` / `tray.py` / `updates.py` | 八项只读诊断、HOSTS 备份恢复、ICMP 延迟/抖动采样、系统托盘与校验更新 |
| `localization.py` / `locales/en.json` | Windows / macOS / Android 三端共用的中英双语词库（820 词条） |
| `android/` | 原生 Kotlin + Jetpack Compose 安卓客户端与 JVM 单元测试 |
| `macos/` | macOS Beta 客户端（Keychain / LaunchAgent / 菜单栏 / 打包脚本与单测） |
| `test_campus.py` / `test_localization.py` / `macos/test_macos.py` | 58 项跨平台单元测试与稳定性回归套件 |

---

## 开源协议与第三方许可

本项目原创代码与文档基于 **[MIT License](LICENSE)** 开源。分发副本、修改版本或打包产物时，请一并保留 [LICENSE](LICENSE) 与 [licenses/](licenses/) 目录下的第三方许可声明。

| 组件 | 用途 | 许可证 | 许可文本 |
|---|---|---|---|
| **CampusLink** | 本项目原创源码与文档 | MIT License | [LICENSE](LICENSE) |
| **CPython (Python 3.12)** | 运行时与标准库 | PSF License Version 2 | [licenses/Python.txt](licenses/Python.txt) |
| **psutil** | 网卡流量、接口与系统服务检测 | BSD 3-Clause License | [licenses/psutil.txt](licenses/psutil.txt) |
| **pywin32** | Windows DPAPI、托盘、电源事件与 UAC 调用 | PSF License | [pywin32-win32.txt](licenses/pywin32-win32.txt) · [pywin32-com.txt](licenses/pywin32-com.txt) · [pywin32-pythonwin.txt](licenses/pywin32-pythonwin.txt) |
| **PyInstaller** | 桌面可执行程序与 `.app` 打包 | GPL-2.0 with Bootloader Exception | [licenses/PyInstaller.txt](licenses/PyInstaller.txt) |
