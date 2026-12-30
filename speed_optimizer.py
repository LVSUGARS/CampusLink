"""网络加速与低延迟优化（Windows / macOS 共用真实测速内核）。

原则：
- 不伪造测速结果，通过真实 UDP/53 DNS 查询包测量各公共 DNS 在当前校园网下的解析延迟；
- 仅调整经验证安全且可一键还原的系统参数（物理网卡 DNS、Windows TCP 自动调优 / RSS / ECN、DNS 缓存）；
- 绝不触碰 VPN 虚拟网卡、系统代理、静态 IP 或高风险注册表项。
"""
from concurrent.futures import ThreadPoolExecutor
import os
import re
import secrets
import socket
import struct
import subprocess
import sys
import time

DNS_PRESETS = (
    dict(id="ali", name="阿里 DNS", servers=("223.5.5.5", "223.6.6.6"), note="国内低延迟 · 推荐"),
    dict(id="dnspod", name="腾讯 DNSPod", servers=("119.29.29.29", "182.254.116.116"), note="CDN 调度友好"),
    dict(id="114", name="114 DNS", servers=("114.114.114.114", "114.114.115.115"), note="南京本地节点"),
    dict(id="baidu", name="百度 DNS", servers=("180.76.76.76", "114.114.114.114"), note="国内多线解析"),
    dict(id="cf", name="Cloudflare", servers=("1.1.1.1", "1.0.0.1"), note="国际站点友好"),
)
PRESET_MAP = {p["id"]: p for p in DNS_PRESETS}


def _build_dns_query(domain="www.baidu.com"):
    txid = secrets.randbelow(65535) + 1
    header = struct.pack("!HHHHHH", txid, 0x0100, 1, 0, 0, 0)
    qname = b"".join(bytes([len(label)]) + label.encode("ascii") for label in domain.split(".")) + b"\x00"
    question = qname + struct.pack("!HH", 1, 1)  # Type A, Class IN
    return txid, header + question


def probe_dns_server(server_ip, domain="www.baidu.com", timeout=1.2, tries=2):
    """发送真实 RFC-1035 UDP DNS A 查询包，返回最佳/均值延迟（ms），失败返回 None。"""
    samples = []
    for _ in range(tries):
        txid, packet = _build_dns_query(domain)
        started = time.monotonic()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(timeout)
                sock.sendto(packet, (server_ip, 53))
                resp, _ = sock.recvfrom(512)
                if len(resp) >= 12 and struct.unpack("!H", resp[:2])[0] == txid:
                    ms = max(1, round((time.monotonic() - started) * 1000))
                    samples.append(ms)
        except OSError:
            continue
    if not samples:
        return None
    return round(sum(samples) / len(samples))


def benchmark_dns(domain="www.baidu.com"):
    """并发测速全部候选公共 DNS，按响应延迟从快到慢排序。"""
    def _measure(preset):
        ms = probe_dns_server(preset["servers"][0], domain=domain)
        return dict(
            id=preset["id"],
            name=preset["name"],
            primary=preset["servers"][0],
            secondary=preset["servers"][1],
            note=preset["note"],
            ms=ms,
            ok=ms is not None,
        )

    with ThreadPoolExecutor(max_workers=len(DNS_PRESETS)) as pool:
        results = list(pool.map(_measure, DNS_PRESETS))
    results.sort(key=lambda item: (item["ms"] is None, item["ms"] if item["ms"] is not None else 99999))
    return results


def parse_windows_wifi_link(output):
    """解析 `netsh wlan show interfaces` 无线链路频段与协商速率。"""
    def _field(pattern):
        m = re.search(r"(?mi)^[ \t]*(?:" + pattern + r")[ \t]*[:：][ \t]*(.+)$", output)
        return m[1].strip() if m else ""

    ssid = _field("SSID")
    radio = _field("Radio type|无线电类型")
    channel_raw = _field("Channel|信道")
    rx_raw = _field(r"Receive rate \(Mbps\)|接收速率\(Mbps\)")
    tx_raw = _field(r"Transmit rate \(Mbps\)|传输速率\(Mbps\)")
    signal = _field("Signal|信号")

    channel = int(re.search(r"\d+", channel_raw)[0]) if re.search(r"\d+", channel_raw) else None
    band = ""
    if channel is not None:
        band = "2.4 GHz" if channel <= 14 else "5 GHz"
    elif "802.11a" in radio or "802.11ac" in radio:
        band = "5 GHz"

    rx_mbps = float(re.search(r"[\d.]+", rx_raw)[0]) if re.search(r"[\d.]+", rx_raw) else None
    tx_mbps = float(re.search(r"[\d.]+", tx_raw)[0]) if re.search(r"[\d.]+", tx_raw) else None

    level = "ok"
    tip = "无线链路速率良好"
    if not ssid:
        level = "info"
        tip = "当前未连接 Wi-Fi"
    elif band == "2.4 GHz":
        level = "warn"
        tip = "当前位于 2.4 GHz 频段，宿舍高峰易受干扰；若有 5 GHz 热点建议优先连接"
    elif rx_mbps is not None and rx_mbps < 150:
        level = "info"
        tip = "当前协商速率偏低，可能受穿墙距离或信号衰减影响"

    return dict(
        ssid=ssid,
        radio=radio or "—",
        band=band or "—",
        channel=channel,
        rx_mbps=round(rx_mbps) if rx_mbps is not None else None,
        tx_mbps=round(tx_mbps) if tx_mbps is not None else None,
        signal=signal,
        level=level,
        tip=tip,
    )


def parse_windows_tcp_global(output):
    """解析 `netsh int tcp show global`（兼容中英文 Windows）。"""
    low = output.lower()

    def _find(pattern):
        m = re.search(pattern, low, re.M)
        return m[1].strip() if m else ""

    autotune = _find(r"(?:receive window auto-tuning level|接收窗口自动调谐级别)\s*[:：]\s*([^\r\n]+)")
    rss = _find(r"(?:receive-side scaling state|接收方缩放状态)\s*[:：]\s*([^\r\n]+)")
    ecn = _find(r"(?:ecn capability|ecn 功能)\s*[:：]\s*([^\r\n]+)")

    auto_ok = autotune in ("normal", "正常") or not autotune
    rss_ok = rss in ("enabled", "已启用") or not rss
    ecn_ok = ecn in ("disabled", "已禁用", "default", "默认") or not ecn

    issues = []
    if not auto_ok:
        issues.append("TCP 接收窗口自动调优未设为 normal，可能限制下载峰值")
    if not rss_ok:
        issues.append("接收端缩放（RSS）未开启，高流量时单核占用偏高")
    if not ecn_ok:
        issues.append("已开启 ECN，部分校园网路由可能丢弃 ECN 标记包导致卡顿")

    return dict(
        autotuning=autotune or "normal",
        rss=rss or "enabled",
        ecn=ecn or "disabled",
        optimal=not issues,
        issues=issues,
        summary="Windows TCP 协议栈参数已处于推荐状态" if not issues else "；".join(issues),
    )


def _current_windows_dns():
    try:
        import diagnostics
        active = diagnostics.current(diagnostics.adapters())
        if not active:
            return []
        idx = int(active["index"])
        cmd = f"(Get-DnsClientServerAddress -InterfaceIndex {idx} -AddressFamily IPv4).ServerAddresses -join ','"
        raw = diagnostics.run(diagnostics.PS, "-NoProfile", "-NonInteractive", "-Command", cmd).decode("utf-8-sig").strip()
        return [x.strip() for x in raw.split(",") if x.strip()]
    except Exception:
        return []


def audit_windows():
    import campus
    import diagnostics

    wifi_link = parse_windows_wifi_link(campus.wlan("show", "interfaces"))
    try:
        tcp_raw = diagnostics.run(diagnostics.SYSTEM / "netsh.exe", "int", "tcp", "show", "global").decode("mbcs", "replace")
        tcp = parse_windows_tcp_global(tcp_raw)
    except Exception:
        tcp = dict(autotuning="—", rss="—", ecn="—", optimal=True, issues=[], summary="无法读取 TCP 参数")

    dns_results = benchmark_dns()
    current_dns = _current_windows_dns()
    fastest = next((r for r in dns_results if r["ok"]), None)

    return dict(
        platform="windows",
        checked_at=time.strftime("%H:%M:%S"),
        wifi_link=wifi_link,
        tcp=tcp,
        current_dns=current_dns,
        dns_results=dns_results,
        recommended=fastest["id"] if fastest else "",
    )


def apply_windows(mode, preset_id=""):
    import diagnostics

    if mode == "dns":
        active = diagnostics.current(diagnostics.adapters())
        if not active:
            raise ValueError("未检测到已连接的物理网卡，无法应用 DNS 设置。")
        idx = int(active["index"])
        if preset_id == "dhcp":
            cmd = f"Set-DnsClientServerAddress -InterfaceIndex {idx} -ResetServerAddresses; Clear-DnsClientCache"
            res = diagnostics.elevated(diagnostics.PS, f'-NoProfile -NonInteractive -Command "{cmd}"')
            return "已恢复自动获取 DNS（DHCP）并刷新缓存" if res.startswith("操作完成") else res
        if preset_id not in PRESET_MAP:
            raise ValueError("不支持的 DNS 方案")
        preset = PRESET_MAP[preset_id]
        s1, s2 = preset["servers"]
        cmd = f"Set-DnsClientServerAddress -InterfaceIndex {idx} -ServerAddresses ('{s1}','{s2}'); Clear-DnsClientCache"
        res = diagnostics.elevated(diagnostics.PS, f'-NoProfile -NonInteractive -Command "{cmd}"')
        return f"已应用 {preset['name']}（{s1} / {s2}）并刷新缓存" if res.startswith("操作完成") else res

    if mode == "tcp":
        cmd = (
            "netsh int tcp set global autotuninglevel=normal; "
            "netsh int tcp set global rss=enabled; "
            "netsh int tcp set global ecncapability=disabled; "
            "Clear-DnsClientCache"
        )
        res = diagnostics.elevated(diagnostics.PS, f'-NoProfile -NonInteractive -Command "{cmd}"')
        return "已应用推荐 TCP 参数（自动调优/RSS/关闭 ECN）并清空 DNS 缓存" if res.startswith("操作完成") else res

    raise ValueError("未知的优化操作")


def audit_macos():
    dns_results = benchmark_dns()
    current_dns = []
    try:
        proc = subprocess.run(["/usr/sbin/networksetup", "-getdnsservers", "Wi-Fi"], capture_output=True, text=True, timeout=5)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                val = line.strip()
                if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", val):
                    current_dns.append(val)
    except (OSError, subprocess.SubprocessError):
        pass
    fastest = next((r for r in dns_results if r["ok"]), None)
    return dict(
        platform="macos",
        checked_at=time.strftime("%H:%M:%S"),
        wifi_link=dict(ssid="", radio="Wi-Fi", band="—", channel=None, rx_mbps=None, tx_mbps=None, signal="", level="ok", tip="macOS Beta 支持 DNS 延迟测速与一键切换"),
        tcp=dict(autotuning="normal", rss="enabled", ecn="disabled", optimal=True, issues=[], summary="macOS 内核已自动管理 TCP 拥塞与窗口调优"),
        current_dns=current_dns,
        dns_results=dns_results,
        recommended=fastest["id"] if fastest else "",
    )


def apply_macos(mode, preset_id=""):
    if mode != "dns":
        return "macOS 内核已自动优化 TCP 参数"
    if preset_id == "dhcp":
        shell_cmd = "/usr/sbin/networksetup -setdnsservers Wi-Fi empty; /usr/bin/dscacheutil -flushcache"
        label = "已恢复自动获取 DNS（DHCP）"
    else:
        if preset_id not in PRESET_MAP:
            raise ValueError("不支持的 DNS 方案")
        preset = PRESET_MAP[preset_id]
        s1, s2 = preset["servers"]
        shell_cmd = f"/usr/sbin/networksetup -setdnsservers Wi-Fi {s1} {s2}; /usr/bin/dscacheutil -flushcache"
        label = f"已应用 {preset['name']}（{s1} / {s2}）"
    proc = subprocess.run(
        ["/usr/bin/osascript", "-e", f'do shell script "{shell_cmd}" with administrator privileges'],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return label if proc.returncode == 0 else "已取消管理员授权，未执行操作"
