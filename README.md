# CampusLink 校园网助手

为南京铁道职业技术学院校园网编写的 Windows 桌面工具。独立开发，未获学校官方背书。适配 NTY 和接入校园网的宿舍 Wi-Fi，仅用于本人有权使用的网络与账号。

## 使用

1. 将 Windows x64 压缩包完整解压到固定目录，双击 `CampusLink.exe`。默认浏览器会打开本机面板，不需要安装 Python。
2. 先通过 Windows 保存目标 Wi-Fi，再打开「连接设置」。选择运营商，核对 NTY 和宿舍 Wi-Fi 名称，移除不信任的网络。
3. 填写学号与校园网密码即可使用网页认证。两项都留空可仅重连 Wi-Fi。宿舍宽带账号需要事先按学校要求完成绑定。
4. 勾选自动重连和后台启动，保存后检查面板底部状态。登录 Windows 后静默启动，不弹浏览器。再次双击程序打开面板，关闭网页后后台继续运行。

默认每 30 秒检查一次。已连接其他 Wi-Fi 时不会主动切换。只有指定网络上学校接口明确返回未认证时才会尝试登录。若登录被拒绝，请核对账号和运营商，保存或点击「立即重连」后重试。

「断网修复」可检查网卡、IPv4 地址、DHCP、DNS、HOSTS、Winsock、系统代理与环境变量。「一键修复」按检查结果选择启动客户端服务、续租动态地址或刷新 DNS 缓存，可能出现 Windows 管理员授权提示。它不会自动重置 Winsock，也不会清除代理、HOSTS 或环境变量。

## 本机数据和限制

- 面板仅监听 `127.0.0.1` 的随机端口。配置保存在 `%LOCALAPPDATA%\NJTSCampusLink`，使用当前用户的 Windows DPAPI 加密。同一 Windows 账号下运行的程序仍可能访问这些数据。
- 学校认证接口使用 HTTP，提交的凭据可能在传输途中或服务器日志中暴露。Wi-Fi 名称和页面特征无法证明服务器身份。请只在信任的网络上启用。网络探测会访问学校认证服务器及 `www.msftconnecttest.com`。
- 通过当前用户注册表 Run 项 `NJTSCampusLink` 调用 `CampusLink.exe --background`。移动程序后重新保存设置。若系统禁用了启动项，需在 Windows 的「启动应用」中核对。开机登录 Windows 前不会运行。
- 如需停用，取消勾选并保存。卸载时先「清除账号」，再「退出程序」，最后删除程序目录。若做过 HOSTS 备份，可自行核对并移除本机配置目录中的备份。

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
