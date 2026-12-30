"""南京铁道职业技术学院校园网（macOS Beta）。

在 macOS 上通过 networksetup / ipconfig / scutil 与原生 BSD IP_BOUND_IF 套接字绑定，
实现与 Windows 版一致的校内 Dr.COM 认证、VPN 分路径共存、多源外网探测与安全约束。
"""
import gzip
import http.client
import ipaddress
import json
import re
import secrets
import socket
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from urllib.parse import quote, unquote, urlencode

import psutil

try:
    import campus_profiles
except ImportError:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import campus_profiles

PORTAL = "192.168.138.198"
UNKNOWN_SSID = "WLAN（未授定位）"
CARRIERS = {"联通": "@unicom", "移动": "@cmcc", "电信": "@telecom", "校园网": ""}
PROBES = (
    ("msft", "微软探测", "http://www.msftconnecttest.com/connecttest.txt", 200, b"Microsoft Connect Test"),
    ("miui", "备用探测 1", "http://connect.rom.miui.com/generate_204", 204, b""),
    ("hicloud", "备用探测 2", "http://connectivitycheck.platform.hicloud.com/generate_204", 204, b""),
)
VPN_PATTERN = re.compile(
    r"(?:^utun\d+$|^ppp\d+$|^ipsec\d+$|vpn|wireguard|tailscale|clash|mihomo|sing[-_ ]?box|openvpn|zerotier|v2ray|nekobox|\btun\d*\b|\btap\d*\b)",
    re.I,
)
# macOS / Darwin <netinet/in.h>: IP_BOUND_IF = 25
IP_BOUND_IF = getattr(socket, "IP_BOUND_IF", 25)


def _run_cmd(args, timeout=10):
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except (OSError, subprocess.SubprocessError):
        return 1, "", ""


def wifi_device():
    """查找 macOS 的 Wi-Fi 硬件接口（通常为 en0）。"""
    code, out, _ = _run_cmd(["/usr/sbin/networksetup", "-listallhardwareports"], timeout=6)
    if code == 0 and out:
        blocks = re.split(r"\n\s*\n", out)
        for block in blocks:
            if re.search(r"Hardware Port:\s*(?:Wi-Fi|AirPort)", block, re.I):
                m = re.search(r"Device:\s*([a-zA-Z0-9]+)", block)
                if m:
                    return m[1].strip()
    return "en0"


def rssi_to_percent(rssi):
    """将常见 Wi-Fi RSSI（dBm，约 -90..-40）映射为 0-100% 信号强度。"""
    if rssi is None:
        return ""
    pct = max(0, min(100, round((rssi + 95) * 2)))
    return f"{pct}%"


def parse_ipconfig_summary(output):
    """解析 `ipconfig getsummary <enX>` 输出（macOS 14 Sonoma / 15 Sequoia 适用）。"""
    ssid = ""
    rssi = None
    active = False
    for line in output.splitlines():
        if re.search(r"\bLinkStatusActive\s*:\s*TRUE\b", line, re.I):
            active = True
        m_ssid = re.search(r"\bSSID\s*:\s*(.+)$", line)
        if m_ssid and not ssid:
            val = m_ssid[1].strip()
            if val and val != "<redacted>":
                ssid = val
            elif val == "<redacted>":
                ssid = "<redacted>"
        m_rssi = re.search(r"\bRSSI\s*:\s*(-?\d+)", line)
        if m_rssi:
            try:
                rssi = int(m_rssi[1])
            except ValueError:
                pass
    return active, ssid, rssi


def parse_networksetup_airport(output):
    """解析 `networksetup -getairportnetwork <enX>` 输出。"""
    m = re.search(r"Current Wi-Fi Network:\s*(.+)$", output.strip(), re.I)
    if not m:
        return ""
    val = m[1].strip()
    if not val or "not associated" in val.lower():
        return ""
    return val


def wifi():
    """返回 (ssid, device, signal_percent)。

    macOS 14+ 若未授予位置权限，`ipconfig getsummary` 可能返回 `<redacted>`；
    此时若链路已连通，保留 `<redacted>` 标记以便由上层结合网关特征识别。
    """
    dev = wifi_device()
    ssid = ""
    rssi = None
    active = False

    code, out, _ = _run_cmd(["/usr/sbin/ipconfig", "getsummary", dev], timeout=5)
    if code == 0 and out:
        active, ssid, rssi = parse_ipconfig_summary(out)

    if not ssid or ssid == "<redacted>":
        c2, out2, _ = _run_cmd(["/usr/sbin/networksetup", "-getairportnetwork", dev], timeout=5)
        if c2 == 0 and out2:
            parsed = parse_networksetup_airport(out2)
            if parsed and parsed != "<redacted>":
                ssid = parsed
                active = True

    if not active and not ssid:
        return "", dev, ""

    if ssid == "<redacted>":
        return UNKNOWN_SSID, dev, rssi_to_percent(rssi)

    return ssid, dev, rssi_to_percent(rssi)


def reconnect(names):
    """尝试开启 Wi-Fi 并重连已知开放/已保存的校园 Wi-Fi。"""
    dev = wifi_device()
    _run_cmd(["/usr/sbin/networksetup", "-setairportpower", dev, "on"], timeout=6)
    for name in names:
        if not name or wifi()[0]:
            break
        _run_cmd(["/usr/sbin/networksetup", "-setairportnetwork", dev, name], timeout=12)
        for _ in range(5):
            time.sleep(2)
            if wifi()[0]:
                return True
    return bool(wifi()[0])


def _bind_interface(sock, alias):
    if not alias:
        return
    try:
        idx = socket.if_nametoindex(alias)
        sock.setsockopt(socket.IPPROTO_IP, IP_BOUND_IF, idx)
    except OSError:
        # 若内核/沙盒环境不允许 IP_BOUND_IF，则回退默认路由，不阻塞非 VPN 场景
        pass


def request(alias, path, port=80, host=None):
    """仅对访问校内认证网关的 socket 绑定物理 Wi-Fi 接口（IP_BOUND_IF），兼容 VPN。"""
    target = host or PORTAL
    conn = http.client.HTTPConnection(target, port, timeout=6)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(6)
        _bind_interface(sock, alias)
        sock.connect((target, port))
        secure = port == 443
        conn.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=target) if secure else sock
        try:
            scheme = "https" if secure else "http"
            conn.request("GET", path, headers={"Referer": f"{scheme}://{target}/", "Cache-Control": "no-cache"})
            with conn.getresponse() as response:
                if response.status != 200:
                    raise OSError("认证服务不可用")
                body = response.read(512000)
                if body.startswith(b"\x1f\x8b"):
                    body = gzip.decompress(body)
                try:
                    return body.decode("utf8")
                except UnicodeError:
                    return body.decode("gb18030", "replace")
        finally:
            conn.close()


def _request_with_host(alias, path, port, host=None):
    if host and host != PORTAL:
        return request(alias, path, port, host=host)
    return request(alias, path, port)


def jsonp(alias, path, port=80, host=None, **params):
    query = urlencode(dict(callback="dr1003", **params, v=secrets.randbelow(10000) + 500), quote_via=quote)
    raw = _request_with_host(alias, path + ("&" if "?" in path else "?") + query, port, host)
    m = re.fullmatch(r"\s*dr1003\((\{.*\})\);?\s*", raw, re.S)
    if not m:
        raise ValueError("认证响应异常")
    return json.loads(m[1])


def status(alias, port=80, host=None):
    data = jsonp(alias, "/drcom/chkstatus", port, host=host)
    if not isinstance(data, dict) or str(data.get("result")) not in ("1", "0"):
        raise ValueError("认证状态未知")
    return data


class LoginError(Exception):
    """只向用户返回本地定义的错误，不回显服务器可能携带的个人信息。"""


def rejection(result):
    message = unquote(" ".join(str(result.get(k, "")) for k in ("msg", "message", "error", "error_msg")))
    for pattern, reason in [
        ("欠费|余额不足|缴费|insufficient balance|arrears", "账户欠费或余额不足，请核对运营商账单"),
        ("过期|到期|expired", "账号或套餐已到期，请核对有效期"),
        ("并发|设备数|终端数|在线数|连接数|同时在线|用户数已达|too many|simultaneous", "在线设备数已达上限，请先下线其他设备"),
        ("绑定|bind", "账号绑定异常，请检查运营商绑定"),
        ("冻结|禁用|锁定|locked|disabled", "账号被锁定或停用，请联系网络中心"),
        ("密码|不存在|用户名|账号错误|password|invalid user", "学号或密码不正确，请核对凭据"),
        ("运营商|服务类型", "服务类型不匹配，请核对运营商"),
    ]:
        if re.search(pattern, message, re.I):
            return reason
    return "学校拒绝登录，未提供可识别的原因，请用学校网页核对"


def secure_status(alias, host=None):
    try:
        return (status(alias, 443, host=host) if host and host != PORTAL else status(alias, 443)), "HTTPS 校验通过"
    except ssl.SSLCertVerificationError:
        return None, "HTTPS 证书校验失败"
    except (ValueError, OSError, http.client.HTTPException, EOFError):
        return None, "HTTPS 认证接口不可用"


def is_trusted_network(ssid, alias, config):
    if not ssid:
        return False
    if ssid != UNKNOWN_SSID:
        return ssid in config.get("names", [])
    # macOS 14+ 未授定位导致 SSID 为 redacted 时，仅在验证 /a41.js 含 nanjingtiedao 特征后放行
    if any(name and name != UNKNOWN_SSID for name in config.get("names", [])):
        profile = campus_profiles.resolve_profile(config)
        custom_host = profile["portal_host"] if profile["portal_host"] != PORTAL else None
        try:
            script = _request_with_host(alias, profile.get("verify_script") or "/a41.js", 80, custom_host)
            token = profile.get("verify_token") or "nanjingtiedao"
            return token in script
        except (OSError, ValueError, http.client.HTTPException, EOFError):
            return False
    return False


def login(ssid, alias, data, config):
    if str(data.get("result")) != "0" or not is_trusted_network(ssid, alias, config):
        return False
    profile = campus_profiles.resolve_profile(config)
    custom_host = profile["portal_host"] if profile["portal_host"] != PORTAL else None
    secure, reason = secure_status(alias, host=custom_host) if custom_host else secure_status(alias)
    if secure is not None:
        if str(secure["result"]) == "1":
            return True
        data = secure
    elif not config.get("allow_http"):
        raise LoginError(reason + "，未发送密码。请查看「账号与网络」")
    page_port = profile.get("https_port", 443) if secure is not None else profile.get("http_port", 80)
    ip = data.get("v46ip") or data.get("ss5") or data.get("v4ip")
    mac = data.get("ss4") or data.get("olmac")
    if not ip or ip == "0.0.0.0":
        html = _request_with_host(alias, "/", page_port, custom_host)
        match = re.search(r"""\b(?:v46ip|ss5|v4ip)\s*=\s*['"]([\d.]+)['"]""", html)
        ip = match[1] if match else ""
        match = re.search(r"""\b(?:ss4|olmac)\s*=\s*['"]([a-fA-F\d:-]+)['"]""", html)
        mac = match[1] if match else mac
    if not ip or not ipaddress.IPv4Address(ip).is_private or ip == "0.0.0.0":
        raise ValueError("缺少校内地址")
    verify_script = profile.get("verify_script") or ""
    verify_token = profile.get("verify_token") or ""
    if verify_script and verify_token:
        script = _request_with_host(alias, verify_script, page_port, custom_host)
        if verify_token not in script:
            raise ValueError("未识别认证页")
    ranges = profile.get("carrier_ip_ranges") or []
    carriers_map = {**CARRIERS, **(profile.get("carriers") or {})}
    if ranges:
        carrier_page = any(
            ipaddress.IPv4Address(a) <= ipaddress.IPv4Address(ip) <= ipaddress.IPv4Address(b)
            for a, b in ranges
        )
        suffix = carriers_map.get(config["carrier"], "") if carrier_page else ""
        if carrier_page and not suffix:
            raise LoginError("宿舍网络需要选择联通或移动")
    else:
        suffix = profile.get("custom_suffix") or carriers_map.get(config["carrier"], "")
    if wifi()[:2] != (ssid, alias):
        raise OSError("无线网络已切换")
    mac = re.sub("[:-]", "", mac or "000000000000")
    login_port = profile.get("https_port", 443) if secure is not None else profile.get("login_port", 801)
    result = jsonp(
        alias,
        "/eportal/?c=Portal&a=login",
        login_port,
        host=custom_host,
        login_method=1,
        user_account=config["user"] + suffix,
        user_password=config["password"],
        wlan_user_ip=ip,
        wlan_user_ipv6="",
        wlan_user_mac=mac,
        wlan_ac_ip="",
        wlan_ac_name="",
        jsVersion="3.3.3",
    )
    if str(result.get("result")) not in ("1", "ok"):
        raise LoginError(rejection(result))
    return True


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_scutil_proxy(output):
    """解析 `scutil --proxy` 输出。"""
    vals = {}
    for line in output.splitlines():
        m = re.match(r"^\s*([A-Za-z0-9_]+)\s*:\s*(.+?)\s*$", line)
        if m:
            vals[m[1]] = m[2]
    http_on = vals.get("HTTPEnable") == "1"
    https_on = vals.get("HTTPSEnable") == "1"
    socks_on = vals.get("SOCKSEnable") == "1"
    pac_on = vals.get("ProxyAutoConfigEnable") == "1"
    host = (
        (vals.get("HTTPProxy") if http_on else "")
        or (vals.get("HTTPSProxy") if https_on else "")
        or (vals.get("SOCKSProxy") if socks_on else "")
    )
    port = (
        (vals.get("HTTPPort") if http_on else "")
        or (vals.get("HTTPSPort") if https_on else "")
        or (vals.get("SOCKSPort") if socks_on else "")
    )
    return dict(
        enabled=http_on or https_on or socks_on,
        host=host,
        port=port,
        pac=vals.get("ProxyAutoConfigURLString", "") if pac_on else "",
    )


def _read_proxy_settings():
    code, out, _ = _run_cmd(["/usr/sbin/scutil", "--proxy"], timeout=5)
    if code != 0 or not out:
        return dict(enabled=False, host="", port="", pac="")
    return parse_scutil_proxy(out)


def detect_route(physical_alias=""):
    """区分直连、macOS 系统代理与 utun/VPN 虚拟网卡。"""
    vpn_names = []
    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
        for name, st in stats.items():
            if not st.isup or name == physical_alias:
                continue
            if VPN_PATTERN.search(name):
                has_ip = any(
                    a.family == socket.AF_INET and not a.address.startswith("169.254.")
                    for a in addrs.get(name, ())
                )
                if has_ip:
                    vpn_names.append(name)
    except (OSError, psutil.Error):
        pass

    px = _read_proxy_settings()
    proxy_enabled = bool(px["enabled"])
    pac_url = px["pac"]
    proxy_active = proxy_enabled or bool(pac_url)
    proxy_reachable = None

    if proxy_enabled and px["host"] in ("127.0.0.1", "localhost") and px["port"].isdigit():
        port_num = int(px["port"])
        if 0 < port_num < 65536:
            try:
                with socket.create_connection(("127.0.0.1", port_num), timeout=0.8):
                    proxy_reachable = True
            except OSError:
                proxy_reachable = False

    if vpn_names:
        mode = "vpn"
        detail = f"VPN 隧道已开启（{vpn_names[0]}）"
    elif proxy_enabled:
        mode = "proxy"
        if proxy_reachable is False:
            detail = "本机系统代理端口不可达"
        elif proxy_reachable is True:
            detail = "系统代理运行中（本地端口可达）"
        else:
            detail = "已启用系统代理"
    elif pac_url:
        mode = "proxy"
        detail = "正在使用代理自动配置脚本"
    else:
        mode = "direct"
        detail = "系统直连"

    return dict(
        mode=mode,
        vpn=bool(vpn_names),
        vpn_names=vpn_names[:3],
        proxy=proxy_active,
        proxy_reachable=proxy_reachable,
        detail=detail,
    )


def check_dns():
    for host in ("www.msftconnecttest.com", "connect.rom.miui.com"):
        started = time.monotonic()
        try:
            socket.getaddrinfo(host, 80)
            ms = max(1, round((time.monotonic() - started) * 1000))
            return dict(ok=True, ms=ms, detail=f"域名解析正常（{ms} ms）")
        except OSError:
            continue
    return dict(ok=False, ms=None, detail="域名解析失败")


def probe_endpoint(url, expected_status, expected_body, timeout=3.5):
    opener = urllib.request.build_opener(_NoRedirect())
    req = urllib.request.Request(
        url,
        headers={
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "User-Agent": "CampusLink-macOS-Beta/1.1",
        },
    )
    started = time.monotonic()
    try:
        with opener.open(req, timeout=timeout) as response:
            code = response.status
            body = response.read(512)
            location = response.headers.get("Location", "")
    except urllib.error.HTTPError as err:
        code = err.code
        body = b""
        location = err.headers.get("Location", "") if err.headers else ""
        if 300 <= code < 400:
            is_portal = PORTAL in location or "eportal" in location.lower() or "drcom" in location.lower()
            return dict(
                ok=False,
                state="redirect",
                portal_redirect=is_portal,
                code=code,
                ms=max(1, round((time.monotonic() - started) * 1000)),
                detail="重定向至认证页" if is_portal else f"HTTP {code} 重定向",
            )
        return dict(
            ok=False,
            state="failed",
            portal_redirect=False,
            code=code,
            ms=max(1, round((time.monotonic() - started) * 1000)),
            detail=f"HTTP {code} 异常响应",
        )
    except (OSError, http.client.HTTPException, ValueError):
        return dict(
            ok=False,
            state="failed",
            portal_redirect=False,
            code=0,
            ms=None,
            detail="连接超时或不可达",
        )

    ms = max(1, round((time.monotonic() - started) * 1000))
    if code == expected_status and (not expected_body or body.strip() == expected_body):
        return dict(ok=True, state="ok", portal_redirect=False, code=code, ms=ms, detail=f"HTTP {code} 访问正常")
    lower = body.lower()
    if b"drcom" in lower or b"eportal" in lower or PORTAL.encode() in lower:
        return dict(ok=False, state="redirect", portal_redirect=True, code=code, ms=ms, detail="返回认证页内容")
    return dict(ok=False, state="failed", portal_redirect=False, code=code, ms=ms, detail=f"HTTP {code} 内容异常")


def check_internet():
    results = []
    any_redirect = False
    portal_redirect = False
    for index, (probe_id, label, url, expected_status, expected_body) in enumerate(PROBES):
        res = probe_endpoint(url, expected_status, expected_body)
        entry = dict(id=probe_id, label=label, **res)
        results.append(entry)
        if res["ok"]:
            degraded = index > 0
            return dict(
                ok=True,
                state="ok",
                used=probe_id,
                degraded=degraded,
                redirect=False,
                results=results,
                detail="备用探测通过（主探测暂时受限）" if degraded else "多源外网访问正常",
            )
        if res["state"] == "redirect":
            any_redirect = True
            portal_redirect = portal_redirect or bool(res.get("portal_redirect"))

    if portal_redirect:
        return dict(ok=False, state="redirect", used="", degraded=False, redirect=True, results=results, detail="外网请求被重定向至认证页")
    if any_redirect:
        return dict(ok=False, state="redirect", used="", degraded=False, redirect=True, results=results, detail="外网请求被重定向")
    return dict(ok=False, state="failed", used="", degraded=False, redirect=False, results=results, detail="主备外网探测均失败")
