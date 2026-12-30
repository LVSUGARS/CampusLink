"""南京铁道职业技术学院校园网。只在用户指定的无线网络上访问校内接口。"""
import ctypes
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
from urllib.parse import urlencode, quote, unquote
import winreg

import psutil
import campus_profiles

PORTAL = "192.168.138.198"
CARRIERS = {"联通": "@unicom", "移动": "@cmcc", "电信": "@telecom", "校园网": ""}
PROBES = (
    ("msft", "微软探测", "http://www.msftconnecttest.com/connecttest.txt", 200, b"Microsoft Connect Test"),
    ("miui", "备用探测 1", "http://connect.rom.miui.com/generate_204", 204, b""),
    ("hicloud", "备用探测 2", "http://connectivitycheck.platform.hicloud.com/generate_204", 204, b""),
)
VPN_PATTERN = re.compile(
    r"(?:vpn|wireguard|tailscale|wintun|clash|mihomo|sing[-_ ]?box|openvpn|zerotier|v2ray|nekobox|\btun\d*\b|\btap[-_ ]|ppp)",
    re.I,
)


def wlan(*args):
    result = subprocess.run(["netsh.exe", "wlan", *args], capture_output=True,
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=12)
    try:
        return result.stdout.decode("utf8")
    except UnicodeError:
        return result.stdout.decode("mbcs", "replace")


def wifi():
    output = wlan("show", "interfaces")

    def field(pattern):
        m = re.search(r"(?mi)^[ \t]*(?:" + pattern + r")[ \t]*[:：][ \t]*(.*)$", output)
        return m[1].strip() if m else ""

    return field("SSID"), field("Name|名称|名字"), field("Signal|信号")


def _visible_networks_by_signal():
    """扫描可见 Wi-Fi 并解析信号强度（用于多宿舍/校园 Wi-Fi 优选自动切换）。"""
    output = wlan("show", "networks", "mode=bssid")
    signals = {}
    current_ssid = ""
    for line in output.splitlines():
        m_ssid = re.match(r"^\s*SSID \d+\s*[:：]\s*(.+?)\s*$", line)
        if m_ssid:
            current_ssid = m_ssid[1].strip()
            signals.setdefault(current_ssid, 0)
            continue
        if current_ssid:
            m_sig = re.search(r"(?:Signal|信号)\s*[:：]\s*(\d+)\s*%", line, re.I)
            if m_sig:
                signals[current_ssid] = max(signals[current_ssid], int(m_sig[1]))
    return signals


def reconnect(names):
    signals = _visible_networks_by_signal()
    # 优先连接当前可见且信号最强的信任 Wi-Fi；同强度按用户配置顺序。
    candidates = [n for n in names if n in signals]
    candidates.sort(key=lambda n: signals.get(n, 0), reverse=True)
    for name in candidates:
        if not wifi()[0]:
            wlan("connect", "name=" + name)
            for _ in range(6):
                time.sleep(2)
                if wifi()[0]:
                    return True
    return False


def interface_index(alias):
    api = ctypes.windll.iphlpapi
    luid = ctypes.c_ulonglong()
    index = ctypes.c_ulong()
    if (api.ConvertInterfaceAliasToLuid(alias, ctypes.byref(luid)) or
            api.ConvertInterfaceLuidToIndex(ctypes.byref(luid), ctypes.byref(index))):
        raise OSError("无线网卡不可用")
    return index.value


def request(alias, path, port=80, host=None):
    # 仅为访问认证服务器的这个 socket 指定 WLAN，兼容开启虚拟网卡的电脑。
    target = host or PORTAL
    conn = http.client.HTTPConnection(target, port, timeout=6)
    with socket.socket() as sock:
        sock.settimeout(6)
        sock.setsockopt(socket.IPPROTO_IP, 31, socket.htonl(interface_index(alias)))  # IP_UNICAST_IF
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
    query = urlencode(dict(callback="dr1003", **params, v=secrets.randbelow(10000)+500), quote_via=quote)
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


def login(ssid, alias, data, config):
    if str(data.get("result")) != "0" or ssid not in config["names"]:
        return False
    profile = campus_profiles.resolve_profile(config)
    host = profile["portal_host"]
    custom_host = host if host != PORTAL else None
    secure, reason = secure_status(alias, host=custom_host) if custom_host else secure_status(alias)
    if secure is not None:
        if str(secure["result"]) == "1":
            return True
        data = secure
    elif not config.get("allow_http"):
        raise LoginError(reason + "，未发送密码。请查看「账号与网络」")
    page_port = profile.get("https_port", 443) if secure is not None else profile.get("http_port", 80)
    # 使用学校网页提供的终端地址，宿舍路由器后面的本机地址可能不同。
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
    # 按校区档案决定运营商后缀：浦口校区区分宿舍网段，多校区通用/自定义模式按所选运营商直接适配。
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
    result = jsonp(alias, "/eportal/?c=Portal&a=login", login_port, host=custom_host, login_method=1,
                   user_account=config["user"] + suffix, user_password=config["password"],
                   wlan_user_ip=ip, wlan_user_ipv6="", wlan_user_mac=mac,
                   wlan_ac_ip="", wlan_ac_name="", jsVersion="3.3.3")
    if str(result.get("result")) not in ("1", "ok"):
        raise LoginError(rejection(result))
    return True


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _read_proxy_settings():
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ) as reg:
            values = {
                k.lower(): v
                for k, v, _ in (
                    winreg.EnumValue(reg, i) for i in range(winreg.QueryInfoKey(reg)[1])
                )
            }
    except OSError:
        return {}
    return values


def detect_route(physical_alias=""):
    """区分直连、系统代理和 VPN 虚拟网卡，不把正常 VPN 或代理判为故障。"""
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

    options = _read_proxy_settings()
    proxy_enabled = bool(options.get("proxyenable"))
    proxy_server = str(options.get("proxyserver") or "").strip()
    pac_url = str(options.get("autoconfigurl") or "").strip()
    proxy_active = proxy_enabled or bool(pac_url)
    proxy_reachable = None

    if proxy_enabled and proxy_server:
        target = proxy_server
        if "=" in target:
            parts = dict(item.split("=", 1) for item in target.split(";") if "=" in item)
            target = parts.get("http") or parts.get("https") or next(iter(parts.values()), "")
        match = re.fullmatch(r"(?:https?://)?(?:127\.0\.0\.1|localhost):(\d{1,5})", target.strip(), re.I)
        if match and 0 < int(match[1]) < 65536:
            try:
                with socket.create_connection(("127.0.0.1", int(match[1])), timeout=0.8):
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
    """单独检查系统域名解析，主备域名均尝试。"""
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
    """单点外网 HTTP 探测，不静默跟随重定向，区分认证页劫持与真实连通。"""
    opener = urllib.request.build_opener(_NoRedirect())
    req = urllib.request.Request(
        url,
        headers={
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "User-Agent": "CampusLink/1.1",
        },
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            code = getattr(resp, "status", resp.getcode())
            body = resp.read(2048)
    except urllib.error.HTTPError as err:
        code = err.code
        location = (err.headers.get("Location") or "") if err.headers else ""
        if code in (301, 302, 303, 307, 308):
            portal_hit = bool(re.search(r"192\.168\.138\.198|drcom|eportal", location, re.I))
            return dict(
                state="redirect",
                code=code,
                portal_redirect=portal_hit,
                detail="重定向至认证页" if portal_hit else f"HTTP {code} 重定向",
            )
        return dict(state="abnormal", code=code, portal_redirect=False, detail=f"HTTP {code} 异常响应")
    except (OSError, http.client.HTTPException, urllib.error.URLError):
        return dict(state="error", code=None, portal_redirect=False, detail="连接超时或不可达")

    if code == expected_status and (not expected_body or body.strip() == expected_body):
        return dict(state="ok", code=code, portal_redirect=False, detail="访问正常")

    lower = body.lower()
    if (
        PORTAL.encode() in lower
        or b"drcom" in lower
        or b"nanjingtiedao" in lower
        or b"http-equiv=\"refresh\"" in lower
        or b"http-equiv='refresh'" in lower
    ):
        return dict(state="redirect", code=code, portal_redirect=True, detail="返回认证页内容")
    return dict(state="abnormal", code=code, portal_redirect=False, detail=f"HTTP {code} 内容异常")


def check_internet():
    """多源低开销外网检测：主探测通过时只发 1 次请求，失败时再按序查独立备用地址。"""
    results = []
    for probe_id, label, url, expected_status, expected_body in PROBES:
        res = probe_endpoint(url, expected_status, expected_body)
        entry = dict(id=probe_id, label=label, **res)
        results.append(entry)
        if res["state"] == "ok":
            primary_failed = len(results) > 1
            return dict(
                ok=True,
                state="ok",
                used=probe_id,
                degraded=primary_failed,
                redirect=False,
                results=results,
                detail="备用探测通过（主探测暂时受限）" if primary_failed else "多源外网访问正常",
            )

    if any(r["state"] == "redirect" for r in results):
        portal_redirect = any(r.get("portal_redirect") for r in results)
        return dict(
            ok=False,
            state="redirect",
            used="",
            degraded=False,
            redirect=True,
            portal_redirect=portal_redirect,
            results=results,
            detail="外网请求被重定向至认证页" if portal_redirect else "外网请求被重定向",
        )
    if any(r["state"] == "abnormal" for r in results):
        return dict(
            ok=False,
            state="abnormal",
            used="",
            degraded=False,
            redirect=False,
            results=results,
            detail="外网返回异常响应",
        )
    return dict(
        ok=False,
        state="failed",
        used="",
        degraded=False,
        redirect=False,
        results=results,
        detail="主备外网探测均失败",
    )


def online():
    return bool(check_internet()["ok"])
