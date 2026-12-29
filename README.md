# CampusLink 校园网助手

为南京铁道职业技术学院校园网编写的 Windows 桌面工具。独立开发，未获学校官方背书。适配 NTY 和接入校园网的宿舍 Wi-Fi，仅用于本人有权使用的网络与账号。

## 使用

1. 将 Windows x64 压缩包完整解压到固定目录，双击 `CampusLink.exe`。默认浏览器会打开本机面板，不需要安装 Python。
2. 先通过 Windows 保存目标 Wi-Fi，再打开「连接设置」。选择运营商，核对 NTY 和宿舍 Wi-Fi 名称，移除不信任的网络。
3. 填写学号与校园网密码，点击「检测 HTTPS」。程序默认只通过证书校验成功的 HTTPS 接口提交凭据。如果校方接口不可用，程序会暂停登录，直到用户明确允许 HTTP。两项凭据都留空可仅重连 Wi-Fi。宿舍宽带账号需要事先按学校要求完成绑定。
4. 勾选自动重连和后台启动，保存后检查面板底部状态。登录 Windows 后静默启动，不弹浏览器。再次双击程序打开面板，关闭网页后后台继续运行。

默认每 30 秒检查一次。已连接其他 Wi-Fi 时不会主动切换。只有指定网络上学校接口明确返回未认证时才会尝试登录。若登录被拒绝，请核对账号和运营商，保存或点击「立即重连」后重试。

## 后台与监测

- 左击通知区图标打开面板，右击可立即重连或退出。Windows 唤醒后立即检测。认证被拒绝或连接持续异常时，同一故障最多通知一次。系统的勿扰设置可能隐藏横幅。
- 面板跟随系统深浅色设置。外网可用时约每 5 秒向 Windows 联网检测域名发送一次 ICMP 探测。延迟为近 12 次探测中收到回复的平均值，丢包率为未收到回复的比例。VPN 和目标服务器限速均可能影响结果。
- 断网统计以监测到的状态变化为准，实际掉线时间可能早于检测时间。只记录指定网络的中断，休眠或退出会结束计时。近 30 天最多保存 500 条，只含时间、原因分类和结果。面板显示最近 20 条与近 24 小时汇总。
- 自动修复需开启自动重连。在指定 Wi-Fi 连续两轮外网检测失败时，按需续租异常的 DHCP 地址、刷新 DNS 缓存，间隔至少 10 分钟。后台不申请管理员权限，也不修改静态 IP。未认证时优先处理登录。

「断网修复」可检查网卡、IPv4 地址、DHCP、DNS、HOSTS、Winsock、系统代理与环境变量。「一键修复」按检查结果选择启动客户端服务、续租动态地址或刷新 DNS 缓存，可能出现 Windows 管理员授权提示。它不会自动重置 Winsock，也不会清除代理、HOSTS 或环境变量。

## 本机数据和限制

- 面板仅监听 `127.0.0.1` 的随机端口。配置保存在 `%LOCALAPPDATA%\NJTSCampusLink`，使用当前用户的 Windows DPAPI 加密。同一 Windows 账号下运行的程序仍可能访问这些数据。
- 学校状态查询使用校内 HTTP 接口，账号登录会先检查 HTTPS。允许 HTTP 后，凭据可能在传输途中或服务器日志中暴露。Wi-Fi 名称和页面特征无法证明服务器身份。请只在可信网络上使用。断网统计保存在本机 `outages.json`，清除账号同时移除这些记录。
- 通过当前用户注册表 Run 项 `NJTSCampusLink` 调用 `CampusLink.exe --background`。移动程序后重新保存设置。若系统禁用了启动项，需在 Windows 的「启动应用」中核对。开机登录 Windows 前不会运行。
- 如需停用，取消勾选并保存。卸载时先「清除账号」，再「退出程序」，最后删除程序目录。若做过 HOSTS 备份，可自行核对并移除本机配置目录中的备份。

## 更新

联网后启动检查，之后每 24 小时检查一次。可在设置中关闭，或使用面板的「检查更新」。仅从 [LVSUGARS/CampusLink 的正式版本](https://github.com/LVSUGARS/CampusLink/releases) 获取更新。私有测试期间需在本机安装 GitHub CLI，并由有权限的账号登录。安装包不含 GitHub 令牌。

点击「更新并重启」确认安装。程序校验版本、文件大小和 GitHub 提供的 SHA-256 摘要。原程序保存在同目录 `CampusLink.exe.previous`，回退时请先退出程序，再将备份恢复为原文件名。摘要校验不等同于发行者数字签名。

## 开发与构建

开发环境为 Windows 11 x64、CPython 3.12。以下命令在项目根目录用 PowerShell 运行。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm CampusLink.spec
Compress-Archive -Path dist\CampusLink.exe,使用说明.txt,LICENSE,licenses -DestinationPath CampusLink-Windows.zip -Force
```

入口为 `app.py`，本机面板为 `index.html`，校园网适配和 Windows 诊断分别在 `campus.py`、`diagnostics.py`。请勿提交学号、密码、个人 Wi-Fi、面板地址或网络诊断原始输出。发布前请阅读[检查清单](RELEASE.md)。

## 许可

项目原创代码和文档采用 [MIT](LICENSE)。分发副本或实质性代码时请保留版权和许可声明。依赖沿用各自许可，见 [licenses](licenses)。分发 Windows 包时请一并保留这些文件。
