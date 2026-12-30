# CampusLink 校园网助手

![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0ea5e9?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.12-38bdf8?style=flat-square)
![Version](https://img.shields.io/badge/Release-v1.1.0-10b981?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-6366f1?style=flat-square)

为**南京铁道职业技术学院（NJTS）**校园网编写的 Windows 桌面守护工具。一次配置后随系统登录静默驻留托盘，在断线、睡眠唤醒或切换宿舍/教学区 Wi-Fi 时自动恢复联网；故障时优先自愈，仅在需要本人处理时提醒。

> 独立开源开发，未获学校官方背书。仅适配 `NTY` 与接入校园网的宿舍 Wi-Fi，请仅用于本人有权使用的网络与账号。

---

## 界面预览

面板在本机离线运行（仅监听 `127.0.0.1` 随机端口），断网时仍可正常打开；支持**浅色 / 深色 / 跟随系统**三态切换与窄窗口自适应。

Windows 和 Android 默认使用简体中文。点击顶部 **EN** 切换英文，点击 **中文** 切回，也可以在偏好设置中选择语言。语言选择保存在本机，无需重新登录。两端共用仓库根目录的 `locales/en.json`，构建 Android 时请保留该目录。

Select **EN** in the top bar or choose **Preferences → Language → English**. Your choice is saved on this device.

以下截图使用模拟数据。概览中的刻度环表示 Wi-Fi 信号强度，圆心颜色表示连接状态。

在「网络概览」点开无线网络、校园认证、网络路径或互联网查看详情。「实时流量」可切换最近 20 秒或 60 秒，悬停在曲线上或聚焦图表后按左右方向键可查看单次采样。「连接记录」可切换运行日志和掉线记录。「断网修复」会优先列出异常项目，可勾选「仅看待处理」。

| 网络概览 · 夜景 | 网络概览 · 晨景 |
| :---: | :---: |
| ![网络概览深色界面](docs/screenshots/status-dark.png) | ![网络概览浅色界面](docs/screenshots/status-light.png) |

| English · Dark | English · Light |
| :---: | :---: |
| ![Dark overview](docs/screenshots/overview-dark-en.png) | ![Light overview](docs/screenshots/overview-en.png) |

| 断网修复 · Windows 八项诊断 | 账号与网络 · 账号验证与传输安全 |
| :---: | :---: |
| ![断网修复诊断](docs/screenshots/diagnostics.png) | ![账号与网络与测试自动登录](docs/screenshots/settings.png) |

*(以上截图均来自脱敏后的本地演示环境，不含个人账号、宿舍 Wi-Fi 或真实网络信息。)*

---

## 核心特性

### 1. 多源外网容错与 VPN 共存
- **分环节独立判断**：将 Wi-Fi、校内认证、DNS 解析、系统代理/VPN 路径与多源外网探测拆开展示，一眼定位卡在哪个环节。
- **低开销防误判**：正常联网时仅发起 1 次主探测；主探测受限时自动按序查独立备用地址，不报断网、不重登、不触发修复。
- **区分探测受限与真断网**：Ping 不通但 HTTP 网页正常时仅标注「探测受限」；严格区分认证页跳转、异常响应与真实连通。
- **VPN / 代理友好**：校内认证通过 `IP_UNICAST_IF` 绑定至物理 WLAN 网卡，外网探测遵循当前系统代理/VPN 路径；不把正常虚拟网卡或本机代理判为故障，后台修复也不会改动代理和 VPN。
- **不作无依据归因**：校内与外网均无明确回复时如实显示「暂时无法判断」，给出可执行排查步骤。

### 2. 受控自动登录与传输保护
- **测试自动登录**：位于账号设置旁，先预检目标网络、运营商模板、凭据完整性和 HTTPS 状态；已在线时诚实提示「当前已认证，尚未验证新密码」，**绝不主动注销现有会话**。
- **严格 TLS 优先**：默认仅在学校认证页 HTTPS 证书校验通过时发送密码，禁止无提示降级；若校方接口证书不可用，需由用户知情确认并显式勾选后才允许校内 HTTP 登录。
- **支持仅重连 Wi-Fi**：学号与密码同时留空时仅重连指定 Wi-Fi，不向学校提交任何凭据。
- **防锁号持久化保护**：明确账号被拒后暂停自动提交，并以不含明文的凭据指纹持久化暂停状态，重启应用也不会反复提交错误密码；临时超时采用带上限的指数退避重试。

### 3. 后台守护、断网统计与系统托盘
- 登录 Windows 后通过当前用户 Run 项静默启动，不弹出浏览器窗口；关闭网页后后台持续守护，左击托盘图标可随时重开面板，右击可立即重连或彻底退出。
- 睡眠唤醒、切换 Wi-Fi（如宿舍切到 `NTY`）即时复查；已连接手机热点或其他 Wi-Fi 时绝不抢占。
- 单轮故障最多系统通知一次，恢复连接后自动重置提醒状态；连续掉线合并计为一次，自动排除休眠和退出时段，保留近 30 天记录。

### 4. Windows 八项只读体检与安全修复
- 只读扫描：物理网卡、IPv4 地址与网关、DHCP 服务、DNS 服务与解析、HOSTS 文件、Winsock 目录、系统代理与环境变量。
- **安全边界**：一键修复仅按需启动 DHCP/DNS 服务、续租当前物理网卡动态 IP 或刷新 DNS 缓存；绝不自动重置 Winsock，不覆盖静态 IP、VPN、系统代理、HOSTS 或环境变量。
- **可回滚备份**：查看 HOSTS 前自动在配置目录生成时间戳备份，并在面板底部提供一键恢复入口。

### 5. 校验式应用内更新
- 仅从固定仓库 [LVSUGARS/CampusLink Releases](https://github.com/LVSUGARS/CampusLink/releases) 检查正式版，安装前核对版本号、文件大小与 **SHA-256 摘要**（注：摘要校验不等同于发行者代码签名），原程序自动备份为 `CampusLink.exe.previous`。

---

## 快速开始

### Windows 桌面端
1. 前往 [Releases](https://github.com/LVSUGARS/CampusLink/releases) 下载最新 `CampusLink-Windows.zip` 并完整解压到固定目录，双击 `CampusLink.exe`（无需安装 Python）。
2. 先通过 Windows 系统连接并保存一次目标 Wi-Fi（`NTY` 或宿舍 Wi-Fi），确认 Windows 位置权限允许读取 Wi-Fi 名称。
3. 在面板切换到「账号与网络」：选择运营商、核对信任的 Wi-Fi 名称、填写学号与密码（留空则仅重连 Wi-Fi），点击「检测 HTTPS」与「测试自动登录」核验。
4. 进入「偏好设置」，开启「登录 Windows 后启动」与「断线后自动重连」，点击「保存并应用」即可。

### Android 手机端（`android/`）
- 底部导航可切换概览、诊断、记录、账号与偏好。在「账号」填写认证信息，在「偏好」配置后台 Wi-Fi 守护，点击「保存并应用」。
- 原生 Kotlin + Jetpack Compose 实现，复用与 Windows 端一致的 NJTS Dr.COM 认证协议、多源容错、VPN 物理 Wi-Fi 绑定、Android Keystore AES-256-GCM 硬件加密存储、免定位特征识别、快捷设置磁贴（Quick Settings Tile）与后台 Wi-Fi 自动守护。
- 每次提交至 `android/` 均由 [Android APK Build](https://github.com/LVSUGARS/CampusLink/actions/workflows/android-build.yml) 自动运行单元测试并编译 `CampusLink-Android-debug.apk`（可直接下载安装测试）与未签名 Release APK。

### macOS 桌面端（Beta，`macos/`）
- **Beta 说明**：基于与 Windows 一致的 Dr.COM 认证内核与旗舰双语 UI，适配 macOS 登录钥匙串（Keychain）、`LaunchAgent` 登录自启、原生菜单栏图标（`rumps`）与 `IP_BOUND_IF` VPN 共存，通过 [macOS Beta Build](https://github.com/LVSUGARS/CampusLink/actions/workflows/macos-build.yml) 在 `macos-latest` 自动跑通单元测试并打包 `CampusLink-macOS-arm64-beta.zip`。**目前尚未在真实 Mac 设备上完成实机校园网联调，标注为 Beta，欢迎有 Mac 的同学试用反馈。** 详细说明见 [macos/README.md](macos/README.md)。

---

## 隐私与本机数据

- **仅本机回环监听**：面板监听 `127.0.0.1` 随机端口，采用随机访问令牌与严格 `Content-Security-Policy` 防护。
- **本机加密存储**：配置存于 `%LOCALAPPDATA%\NJTSCampusLink\settings.bin`，使用当前 Windows 用户的 DPAPI 加密，不上传任何服务器。
- **最小化记录**：`outages.json` 仅保存断网时间、原因分类与恢复结果；`auth_pause.json` 仅存凭据 SHA-256 指纹用于防重启重复提交，不含明文账号密码。
- **完整卸载**：先在「账号与网络」点击「清除本机账号与统计记录」（同时移除登录自启、凭据与统计），再到「偏好设置」点击「退出 CampusLink」，最后删除程序目录即可。

更多安全说明见 [SECURITY.md](SECURITY.md)，版本变更记录见 [CHANGELOG.md](CHANGELOG.md)。

---

## 从源码开发与构建

开发环境：Windows 10/11 x64、Python 3.12。在项目根目录使用 PowerShell 执行：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -m unittest -v
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm CampusLink.spec
Compress-Archive -Path dist\CampusLink.exe,使用说明.txt,LICENSE,licenses -DestinationPath CampusLink-Windows.zip -Force
```

| 文件 | 主要职责 |
|---|---|
| `app.py` | 本机回环面板接口、DPAPI 配置、巡检退避、测试登录、通知与修复调度 |
| `campus.py` | Wi-Fi 连接、校内认证、DNS、VPN/代理路径识别与多源外网检测 |
| `diagnostics.py` | Windows 八项只读诊断、分级修复与 HOSTS 备份/恢复 |
| `monitoring.py` / `tray.py` | ICMP 网络质量采样、掉线统计、系统托盘与电源事件守护 |
| `updates.py` / `CampusLink.spec` | GitHub 正式版更新、SHA-256 摘要校验、进程接替与打包配置 |
| `index.html` | 本地离线网络控制台（单文件 HTML/CSS/JS） |
| `test_campus.py` | 40 项单元测试与稳定性回归套件 |

---

## 开源协议与第三方许可

本项目原创代码与文档基于 **[MIT License](LICENSE)** 开源。分发副本、修改版本或打包产物时，请一并保留 [LICENSE](LICENSE) 与 [licenses/](licenses/) 目录下的第三方许可声明。

| 组件 | 用途 | 许可证 | 许可文本 |
|---|---|---|---|
| **CampusLink** | 本项目原创源码与文档 | MIT License | [LICENSE](LICENSE) |
| **CPython (Python 3.12)** | 运行时与标准库 | PSF License Version 2 | [licenses/Python.txt](licenses/Python.txt) |
| **psutil** | 网卡流量、接口与 Windows 服务检测 | BSD 3-Clause License | [licenses/psutil.txt](licenses/psutil.txt) |
| **pywin32** | Windows DPAPI、托盘、电源事件与 UAC 调用 | PSF License | [pywin32-win32.txt](licenses/pywin32-win32.txt) · [pywin32-com.txt](licenses/pywin32-com.txt) · [pywin32-pythonwin.txt](licenses/pywin32-pythonwin.txt) |
| **PyInstaller** | Windows 单文件可执行程序打包 | GPL-2.0 with Bootloader Exception | [licenses/PyInstaller.txt](licenses/PyInstaller.txt) |
