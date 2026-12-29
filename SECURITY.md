# 安全策略 (Security Policy)

## 安全设计原则

1. **纯本机回环服务**：控制面板仅绑定 `127.0.0.1` 随机端口，强制校验 `Host`、`Origin` 与随机启动令牌 `X-Panel-Key`，并启用严格的 `Content-Security-Policy`（禁止加载任何外部脚本、样式或图片）。
2. **凭据加密与隔离**：校园网学号和密码仅在当前 Windows 用户下通过 DPAPI (`CryptProtectData`) 加密保存于 `%LOCALAPPDATA%\NJTSCampusLink\settings.bin`。不会上传至任何第三方服务器。
3. **传输安全（禁止静默降级）**：默认仅在学校认证接口 HTTPS 证书校验通过时提交密码。若证书校验失败，程序会暂停登录，必须由用户在了解明文风险后显式授权才允许校内 HTTP 提交，且仅限用户勾选的信任 Wi-Fi。
4. **最小权限修复边界**：后台自动修复不申请管理员权限、不重置 Winsock、不改动静态 IP/VPN/系统代理/HOSTS/环境变量；手动提权操作均先弹出知情确认说明影响。
5. **更新校验说明**：应用内更新校验固定仓库正式版的版本、文件大小与 GitHub 提供的 SHA-256 摘要，并保留旧版备份 `CampusLink.exe.previous`。SHA-256 摘要校验用于保证下载完整性，不等同于发行者代码签名。

## 报告安全问题

如发现安全漏洞，请通过 GitHub Security Advisories 或向仓库维护者私下反馈，**切勿在公开 Issue 中附带个人学号、密码、面板令牌或未脱敏的网络诊断输出**。
