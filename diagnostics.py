"""按需诊断 Windows 网络。检查不更改系统。"""
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import time
import winreg

import psutil

SYSTEM = Path(os.environ["SystemRoot"]) / "System32"
HOSTS = SYSTEM / "drivers/etc/hosts"
PS = SYSTEM / "WindowsPowerShell/v1.0/powershell.exe"
ADAPTERS = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$config=Get-CimInstance Win32_NetworkAdapterConfiguration
Get-NetAdapter -Physical | ForEach-Object {
    $a=$_
    $c=$config | Where-Object InterfaceIndex -eq $a.ifIndex | Select-Object -First 1
    [pscustomobject]@{name=$a.Name; state=[string]$a.Status; index=$a.ifIndex;
        ip=@($c.IPAddress -match '^\d+\.')[0]; gateway=@($c.DefaultIPGateway -match '^\d+\.')[0];
        dhcp=$c.DHCPEnabled; dns=[bool]$c.DNSServerSearchOrder}
} | ConvertTo-Json -Compress
"""


def run(*args):
    return subprocess.check_output(args, creationflags=subprocess.CREATE_NO_WINDOW,
                                   stderr=subprocess.DEVNULL, timeout=16)


def adapters():
    raw = run(PS, "-NoProfile", "-NonInteractive", "-Command", ADAPTERS).decode("utf-8-sig")
    data = json.loads(raw or "[]")
    return [data] if isinstance(data, dict) else data


def current(devices):
    up = [a for a in devices if a["state"] == "Up"]
    return next((a for a in up if a["gateway"]), up[0] if up else None)


def inspect_hosts():
    count = 0
    for line in HOSTS.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        fields = line.split("#")[0].lower().split()
        names = {s.rstrip(".") for s in fields[1:]} - {"localhost", "localhost.localdomain"}
        if "www.msftconnecttest.com" in names:
            return "warn", "联网检测域名有本地映射，可能影响检测结果"
        if names:
            count += 1
    if count:
        return "info", f"有 {count} 行自定义映射，请确认是否仍需保留"
    return "ok", "未发现自定义域名映射"


def winsock():
    catalog = run(SYSTEM / "netsh.exe", "winsock", "show", "catalog").lower()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM):
        if b"mswsock.dll" not in catalog:
            return "info", "未识别标准 TCP/IP 提供程序，请核对目录"
    if b"layered service provider" in catalog or "分层服务提供程序".encode("gbk") in catalog:
        return "info", "发现分层服务提供程序，请核对网络软件"
    return "ok", "Winsock 基础目录和 TCP 套接字检查通过"


def registry(root, path):
    with winreg.OpenKey(root, path) as reg:
        return {k.lower(): v for k, v, _ in
                (winreg.EnumValue(reg, i) for i in range(winreg.QueryInfoKey(reg)[1]))}


def proxy():
    options = registry(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
    if options.get("proxyenable"):
        address = options.get("proxyserver", "")
        if not address:
            return "warn", "已启用手动代理，但服务器地址为空"
        match = re.fullmatch(r"(?:http://)?(?:127\.0\.0\.1|localhost):(\d{1,5})", address, re.I)
        if match and 0 < int(match[1]) < 65536:
            try:
                with socket.create_connection(("127.0.0.1", int(match[1])), timeout=1):
                    return "info", "本机代理/VPN 端口可连接，运行正常（不视为故障）"
            except OSError:
                return "warn", "本机代理端口不通，请启动代理软件或关闭手动代理"
        return "info", "已设置手动代理，请确认代理服务器可用"
    if options.get("autoconfigurl"):
        return "info", "正在使用代理自动配置脚本，请确认来源"
    return "ok", "未设置手动代理或 PAC 地址"


def environment():
    user = registry(winreg.HKEY_CURRENT_USER, "Environment")
    system = registry(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")
    names = [s.upper() for s in ("http_proxy", "https_proxy", "all_proxy") if user.get(s) or system.get(s)]
    if not shutil.which("ipconfig.exe") or not shutil.which("netsh.exe"):
        return "warn", "当前 PATH 找不到系统网络工具"
    if names:
        return "info", "发现代理变量 " + "、".join(names)
    return "ok", "可找到系统网络工具，未发现常用代理变量"


def scan():
    rows = {}

    def item(name, level, msg, action):
        rows[name] = dict(level=level, msg=msg, action=action)

    try:
        devices = adapters()
        active = current(devices)
        if active:
            item("hardware", "ok", "已连接物理网卡 " + active["name"], "adapters")
            ip = active["ip"] or ""
            action = "renew" if active["dhcp"] else "adapters"
            if not ip or ip.startswith("169.254.") or not active["gateway"]:
                item("address", "warn", "缺少有效 IPv4 地址或默认网关", action)
                if active["dhcp"]:
                    rows["address"]["index"] = active["index"]
            else:
                item("address", "ok", f"{ip} · 网关 {active['gateway']}", action)
        else:
            disabled = any(a["state"] == "Disabled" for a in devices)
            item("hardware", "warn", "网卡已禁用，请检查网卡开关" if disabled else
                 "未发现已连接的物理网卡，请检查 Wi-Fi 和网线", "adapters")
            item("address", "info", "请先连接到网络", "adapters")
    except (OSError, ValueError, subprocess.SubprocessError):
        active = None
        for name in ("hardware", "address"):
            item(name, "info", "无法读取物理网卡，请打开网络连接核对", "adapters")

    for name, service in [("dhcp", "Dhcp"), ("dns", "Dnscache")]:
        try:
            if psutil.win_service_get(service).status() != "running":
                item(name, "warn", "客户端服务未运行", name)
            elif name == "dhcp":
                static = active and not active["dhcp"]
                item(name, "info" if static else "ok", "服务运行中，当前网卡使用静态地址" if static
                     else "DHCP 客户端服务运行中", "services")
            else:
                try:
                    socket.getaddrinfo("www.msftconnecttest.com", 80)
                    if active and not active["dns"]:
                        item(name, "info", "域名可解析，物理网卡未列出 DNS 服务器", "adapters")
                    else:
                        item(name, "ok", "客户端运行中，测试域名解析成功", "flush")
                except socket.gaierror:
                    item(name, "warn", "测试域名解析失败，可尝试清除缓存", "flush")
        except (psutil.Error, OSError):
            item(name, "info", "无法读取服务状态", "services")

    for name, func, action in [("hosts", inspect_hosts, "hosts"), ("lsp", winsock, "winsock"),
                               ("proxy", proxy, "proxy"), ("env", environment, "env")]:
        try:
            level, msg = func()
            item(name, level, msg, action)
        except (OSError, subprocess.SubprocessError):
            item(name, "info", "检查未完成，请手动核对", action)
    return rows


def elevated(exe, args):
    import pywintypes
    import win32event
    import win32process
    from win32com.shell import shell, shellcon

    try:
        result = shell.ShellExecuteEx(fMask=shellcon.SEE_MASK_NOCLOSEPROCESS, lpVerb="runas",
                                      lpFile=str(exe), lpParameters=args, nShow=0)
    except pywintypes.error as e:
        if e.winerror == 1223:
            return "已取消管理员授权，未执行操作"
        raise
    handle = result["hProcess"]
    if win32event.WaitForSingleObject(handle, 45000) != win32event.WAIT_OBJECT_0:
        return "操作仍在运行，请稍后重新检查"
    if win32process.GetExitCodeProcess(handle) != 0:
        return "Windows 未能完成操作，请检查权限和服务状态"
    return "操作完成，请重新检查"


def auto_repair(background_alias=None):
    before = scan()
    actions = {row["action"] for row in before.values() if row["level"] == "warn"}
    if background_alias:
        active = current(adapters())
        if not active or active["name"] != background_alias:
            return before, "当前网卡已切换，跳过自动修复"
        actions &= {"renew", "flush"}
        if before["address"].get("index") != active["index"]:
            actions.discard("renew")
    steps = {}
    if "dhcp" in actions:
        steps["启动 DHCP 服务"] = "Start-Service Dhcp"
    if "dns" in actions:
        steps["启动 DNS 服务"] = "Start-Service Dnscache"
    if "renew" in actions:
        index = int(before["address"]["index"])
        steps["续租 DHCP 地址"] = (
            f"$c=Get-CimInstance Win32_NetworkAdapterConfiguration -Filter 'InterfaceIndex={index}';"
            "if($c.DHCPEnabled -and $c.IPEnabled){"
            "$r=Invoke-CimMethod -InputObject $c -MethodName RenewDHCPLease;"
            "if($r.ReturnValue -ne 0){$failed=1}}else{$failed=1}"
        )
    if "flush" in actions and before["hardware"]["level"] == "ok":
        steps["刷新 DNS 缓存"] = "Clear-DnsClientCache"
    if not steps:
        return before, "未发现可自动修复的异常，未改动系统。"

    # 一次授权，单项失败不阻断其他修复。仅使用本机检查结果生成固定操作。
    script = "$ErrorActionPreference='Stop';$failed=0;"
    for command in steps.values():
        script += "try{" + command + "}catch{$failed=1};"
    if background_alias:
        try:
            run(PS, "-NoProfile", "-NonInteractive", "-Command", script + "exit $failed")
            result = "操作完成"
        except (OSError, subprocess.SubprocessError):
            result = "后台修复未完成，请打开断网修复检查权限。"
    else:
        result = elevated(PS, '-NoProfile -NonInteractive -Command "' + script + 'exit $failed"')
    if result.startswith("已取消"):
        return before, result
    after = scan()
    recovered = sum(row["level"] == "warn" and after[name]["level"] == "ok"
                    for name, row in before.items())
    detail = "、".join(steps) + "。复查有 " + str(recovered) + " 项恢复正常。"
    if not result.startswith("操作完成"):
        detail += result
    return after, detail


HOSTS_BACKUP_RE = re.compile(r"^hosts-\d{8}-\d{6}\.bak$")


def list_backups(home):
    if not home or not Path(home).is_dir():
        return []
    files = sorted(
        (p for p in Path(home).iterdir() if p.is_file() and HOSTS_BACKUP_RE.fullmatch(p.name)),
        key=lambda p: p.name,
        reverse=True,
    )
    return [dict(name=p.name, size=p.stat().st_size, path=str(p)) for p in files[:10]]


def restore_hosts(home, name=""):
    backups = list_backups(home)
    if not backups:
        raise ValueError("尚未找到可恢复的 HOSTS 备份文件")
    target_name = name or backups[0]["name"]
    if not HOSTS_BACKUP_RE.fullmatch(target_name):
        raise ValueError("备份文件名无效")
    src = Path(home) / target_name
    if not src.is_file():
        raise ValueError("指定的 HOSTS 备份不存在")
    src_ps = str(src).replace("'", "''")
    dst_ps = str(HOSTS).replace("'", "''")
    command = f"Copy-Item -LiteralPath '{src_ps}' -Destination '{dst_ps}' -Force"
    result = elevated(PS, '-NoProfile -NonInteractive -Command "' + command + '"')
    if result.startswith("操作完成"):
        return f"已从备份 {target_name} 恢复 HOSTS，请重新检查"
    return result


def repair(action, home, backup_name=""):
    # 操作固定，网页不能指定命令、路径或网卡参数。
    if action == "proxy":
        os.startfile("ms-settings:network-proxy")
    elif action == "env":
        os.startfile(str(SYSTEM / "SystemPropertiesAdvanced.exe"))
    elif action in ("adapters", "services"):
        os.startfile(str(SYSTEM / ("ncpa.cpl" if action == "adapters" else "services.msc")))
    elif action == "hosts":
        backup = home / time.strftime("hosts-%Y%m%d-%H%M%S.bak")
        shutil.copyfile(HOSTS, backup)
        subprocess.Popen([SYSTEM / "notepad.exe", HOSTS])
        return "已打开 HOSTS，备份位于 " + str(backup)
    elif action == "restore-hosts":
        return restore_hosts(home, backup_name)
    elif action == "flush":
        return elevated(SYSTEM / "ipconfig.exe", "/flushdns")
    elif action in ("dhcp", "dns"):
        return elevated(SYSTEM / "sc.exe", "start " + ("Dhcp" if action == "dhcp" else "Dnscache"))
    elif action == "renew":
        active = current(adapters())
        if not active or not active["dhcp"]:
            return "当前物理网卡没有使用 DHCP"
        index = int(active["index"])
        command = (f"$c=Get-CimInstance Win32_NetworkAdapterConfiguration -Filter 'InterfaceIndex={index}';"
                   "if(!$c.DHCPEnabled){exit 1};"
                   "exit (Invoke-CimMethod -InputObject $c -MethodName RenewDHCPLease -ErrorAction Stop).ReturnValue")
        return elevated(PS, '-NoProfile -NonInteractive -Command "' + command + '"')
    elif action == "winsock":
        result = elevated(SYSTEM / "netsh.exe", "winsock reset")
        return "已重置 Winsock，请保存工作并自行重启电脑" if result.startswith("操作完成") else result
    else:
        raise ValueError("未知操作")
    return "已打开系统设置，调整后请重新检查"
