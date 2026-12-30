# CampusLink for macOS (Beta)

> [!WARNING]
> **Beta 测试版说明**：本 macOS 版本基于与 Windows 相同的 Dr.COM 认证内核、旗舰双语 UI（`index.html`）与 macOS 原生系统能力（Keychain、LaunchAgent、`IP_BOUND_IF`、菜单栏）构建，已通过 GitHub Actions `macos-latest` 自动化单元测试与 `.app` 打包验证，**但尚未在南京铁道职业技术学院校园网的真实 Mac 设备上完成实机联调**。欢迎有 Mac 的同学试用并通过 Issue 反馈日志与体验！

## 已实现功能（Beta）

- **复用完整旗舰双语界面**：深/浅色湖景光环、中英文一键切换、实时流量曲线、2×2 连接详情卡片与 8 项网络诊断。
- **macOS 原生凭据安全**：密码加密存储在 **macOS 登录钥匙串（Keychain）**，不在磁盘明文保存。
- **VPN 共存（`IP_BOUND_IF`）**：访问校内认证网关（`192.168.138.198`）时绑定物理 Wi-Fi 接口（如 `en0`），外网流量继续走 `utun*` / Clash / Surge / WireGuard / Tailscale。
- **macOS 14/15 定位权限兼容**：当未授予位置权限导致 `ipconfig getsummary` 返回 `<redacted>` 时，结合 `/a41.js` 特征指纹安全识别校园网。
- **原生菜单栏常驻 & 登录自启**：支持菜单栏快捷打开面板 / 立即重连 / 退出，以及 `~/Library/LaunchAgents/com.lvsugars.campuslink.plist` 登录自启。

## 首次运行（未签名 Beta 包）

从 GitHub Actions（`macOS Beta Build`）或 Release 下载 `CampusLink-macOS-arm64-beta.zip` 解压后，由于未购买 Apple Developer 公证签名，macOS Gatekeeper 可能提示“无法验证开发者”。可在终端执行一次解除隔离属性后双击运行：

```bash
xattr -dr com.apple.quarantine /Applications/CampusLink.app
```

## 从源码直接运行（Intel & Apple Silicon 通用）

```bash
python3 -m pip install psutil rumps
python3 macos/app_mac.py
```

## 本地打包 `.app`（需在 macOS 上执行）

```bash
python3 -m pip install pyinstaller psutil rumps
python3 macos/build_macos.py
```
