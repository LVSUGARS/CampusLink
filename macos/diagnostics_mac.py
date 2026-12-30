"""按需诊断 macOS 网络（Beta）。只读检查 8 项，键名与前端 UI 完全对齐。"""
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import time

import psutil

try:
    from . import campus_mac as campus
except ImportError:
    import campus_mac as campus

HOSTS = Path("/etc/hosts")
BACKUP_PREFIX = "hosts-backup-"


def _run(args, timeout=10):
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except (OSError, subprocess.SubprocessError):
        return 1, "", ""


def _default_gateway(dev):
    code, out, _ = _run(["/sbin/route", "-n", "get", "default"], timeout=5)
    if code != 0:
        return ""
    m = re.search(r"gateway:\s*([0-9.]+)", out)
    return m[1] if m else ""


def _ipv4_of(dev):
    try:
        for addr in psutil.net_if_addrs().get(dev, ()):
            if addr.family == socket.AF_INET:
                return addr.address
    except (OSError, psutil.Error):
        pass
    return ""


def inspect_hosts(hosts_path=HOSTS):
    count = 0
    try:
        content = hosts_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "info", "检查未完成，请手动核对"
    for line in content.splitlines():
        fields = line.split("#")[0].lower().split()
        names = {s.rstrip(".") for s in fields[1:]} - {"localhost", "broadcasthost", "localhost.localdomain"}
        if "www.msftconnecttest.com" in names:
            return "warn", "联网检测域名有本地映射，可能影响检测结果"
        if names:
            count += 1
    if count:
        return "info", f"有 {count} 行自定义映射，请确认是否仍需保留"
    return "ok", "未发现自定义域名映射"


def inspect_proxy():
    px = campus._read_proxy_settings()
    if px["enabled"]:
        if not px["host"]:
            return "warn", "已启用手动代理，但服务器地址为空"
        if px["host"] in ("127.0.0.1", "localhost") and px["port"].isdigit():
            port = int(px["port"])
            if 0 < port < 65536:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        return "info", "本机代理/VPN 端口可连接，运行正常（不视为故障）"
                except OSError:
                    return "warn", "本机代理端口不通，请启动代理软件或关闭手动代理"
        return "info", "已设置手动代理，请确认代理服务器可用"
    if px["pac"]:
        return "info", "正在使用代理自动配置脚本，请确认来源"
    return "ok", "未设置手动代理或 PAC 地址"


def inspect_env():
    names = [k for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY") if os.environ.get(k) or os.environ.get(k.lower())]
    if names:
        return "info", "发现代理变量 " + "、".join(names)
    return "ok", "可找到系统网络工具，未发现常用代理变量"


def _uses_dhcp(dev):
    # Network service names can be renamed. Check the service for this interface only.
    code, services, _ = _run(["/usr/sbin/networksetup", "-listnetworkserviceorder"], timeout=5)
    if code or not re.fullmatch(r"en[0-9]+", dev):
        return False
    match = re.search(
        rf"^\(\d+\) (.+)\n\(Hardware Port: [^\n]+, Device: {dev}\)$", services, re.M
    )
    if not match:
        return False
    code, out, _ = _run(["/usr/sbin/networksetup", "-getinfo", match[1]], timeout=5)
    return code == 0 and out.strip().split("\n", 1)[0].strip() == "DHCP Configuration"


def scan():
    rows = {}

    def item(name, level, msg, action=""):
        rows[name] = dict(level=level, msg=msg, action=action)

    dev = campus.wifi_device()
    ssid, _, _ = campus.wifi()
    ip = _ipv4_of(dev)
    gw = _default_gateway(dev)
    dhcp = _uses_dhcp(dev)

    if ssid or ip:
        item("hardware", "ok", f"已连接物理网卡 {dev}", "adapters")
    else:
        item("hardware", "warn", "未发现已连接的物理网卡，请检查 Wi-Fi 和网线", "adapters")

    if ip and not ip.startswith("169.254.") and gw:
        item("address", "ok", f"{ip} · 网关 {gw}", "adapters")
    elif ssid or ip:
        item("address", "warn", "缺少有效 IPv4 地址或默认网关", "renew" if dhcp else "adapters")
    else:
        item("address", "info", "请先连接到网络", "adapters")

    if dhcp:
        item("dhcp", "ok", "当前 Wi-Fi 使用 DHCP")
    else:
        item("dhcp", "info", "静态地址或未能确认 DHCP，已保留原配置", "adapters")

    dns = campus.check_dns()
    if dns["ok"]:
        item("dns", "ok", f"客户端运行中，测试域名解析成功", "")
    else:
        item("dns", "warn", "测试域名解析失败，可尝试清除缓存", "flush")

    h_lvl, h_msg = inspect_hosts()
    item("hosts", h_lvl, h_msg, "hosts")

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM):
            item("lsp", "ok", "TCP 套接字检查通过", "")
    except OSError:
        item("lsp", "warn", "检查未完成，请手动核对", "adapters")

    p_lvl, p_msg = inspect_proxy()
    item("proxy", p_lvl, p_msg, "proxy")

    e_lvl, e_msg = inspect_env()
    item("env", e_lvl, e_msg, "")

    return rows


def list_backups(home):
    items = []
    try:
        for f in sorted(Path(home).glob(f"{BACKUP_PREFIX}*.txt"), reverse=True)[:10]:
            items.append({"name": f.name, "size": f.stat().st_size})
    except OSError:
        pass
    return items


def repair(action, home, backup_name=""):
    if action in ("adapters", "proxy", "services"):
        pane = (
            "x-apple.systempreferences:com.apple.Network-Settings.extension"
            if action == "proxy"
            else "x-apple.systempreferences:com.apple.wifi-settings-extension"
        )
        _run(["/usr/bin/open", pane], timeout=6)
        return "已打开系统设置，调整后请重新检查"

    if action == "hosts":
        Path(home).mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup = Path(home) / f"{BACKUP_PREFIX}{stamp}.txt"
        shutil.copyfile(HOSTS, backup)
        _run(["/usr/bin/open", "-a", "TextEdit", str(HOSTS)], timeout=6)
        return f"已打开 HOSTS，备份位于 {backup.name}"

    if action == "flush":
        # 刷新 macOS DNS 缓存（如需管理员权限由系统密码弹窗确认）
        code, _, _ = _run(
            [
                "/usr/bin/osascript",
                "-e",
                'do shell script "/usr/bin/dscacheutil -flushcache; /usr/bin/killall -HUP mDNSResponder" with administrator privileges',
            ],
            timeout=30,
        )
        return "操作完成，请重新检查" if code == 0 else "已取消管理员授权，未执行操作"

    if action == "renew":
        dev = campus.wifi_device()
        if not _uses_dhcp(dev):
            raise ValueError("静态地址或未能确认 DHCP，已保留原配置")
        code, _, _ = _run(
            [
                "/usr/bin/osascript",
                "-e",
                f'do shell script "/usr/sbin/ipconfig set {dev} DHCP" with administrator privileges',
            ],
            timeout=30,
        )
        return "操作完成，请重新检查" if code == 0 else "已取消管理员授权，未执行操作"

    if action == "restore-hosts":
        if not backup_name or "/" in backup_name or "\\" in backup_name or not backup_name.startswith(BACKUP_PREFIX):
            raise ValueError("备份文件名无效")
        src = Path(home) / backup_name
        if not src.is_file():
            raise ValueError("指定的 HOSTS 备份不存在")
        escaped = str(src).replace('"', '\\"')
        code, _, _ = _run(
            [
                "/usr/bin/osascript",
                "-e",
                f'do shell script "/bin/cp \\"{escaped}\\" /etc/hosts" with administrator privileges',
            ],
            timeout=30,
        )
        return f"已从备份 {backup_name} 恢复 HOSTS，请重新检查" if code == 0 else "已取消管理员授权，未执行操作"

    raise ValueError("未知操作")


def auto_repair():
    rows = scan()
    steps = []
    if rows.get("dns", {}).get("level") == "warn":
        msg = repair("flush", Path.home())
        if msg.startswith("操作完成"):
            steps.append("刷新 DNS 缓存")
    if rows.get("address", {}).get("action") == "renew":
        msg = repair("renew", Path.home())
        if msg.startswith("操作完成"):
            steps.append("续租 DHCP 地址")
    if not steps:
        return rows, "未发现可自动修复的异常，未改动系统。"
    time.sleep(2)
    after = scan()
    fixed = sum(1 for k in rows if rows[k]["level"] == "warn" and after.get(k, {}).get("level") == "ok")
    return after, "、".join(steps) + f"。复查有 {fixed} 项恢复正常。"
