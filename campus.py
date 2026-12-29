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
from urllib.parse import urlencode, quote, unquote

PORTAL = "192.168.138.198"
CARRIERS = {"联通": "@unicom", "移动": "@cmcc", "校园网": ""}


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


def reconnect(names):
    visible = wlan("show", "networks")
    found = {s.strip() for s in re.findall(r"(?m)^\s*SSID \d+\s*[:：]([^\n]+)", visible)}
    for name in names:
        if name in found and not wifi()[0]:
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


def request(alias, path, port=80):
    # 仅为访问认证服务器的这个 socket 指定 WLAN，兼容开启虚拟网卡的电脑。
    conn = http.client.HTTPConnection(PORTAL, port, timeout=6)
    with socket.socket() as sock:
        sock.settimeout(6)
        sock.setsockopt(socket.IPPROTO_IP, 31, socket.htonl(interface_index(alias)))  # IP_UNICAST_IF
        sock.connect((PORTAL, port))
        secure = port == 443
        conn.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=PORTAL) if secure else sock
        try:
            scheme = "https" if secure else "http"
            conn.request("GET", path, headers={"Referer": f"{scheme}://{PORTAL}/", "Cache-Control": "no-cache"})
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


def jsonp(alias, path, port=80, **params):
    query = urlencode(dict(callback="dr1003", **params, v=secrets.randbelow(10000)+500), quote_via=quote)
    raw = request(alias, path + ("&" if "?" in path else "?") + query, port)
    m = re.fullmatch(r"\s*dr1003\((\{.*\})\);?\s*", raw, re.S)
    if not m:
        raise ValueError("认证响应异常")
    return json.loads(m[1])


def status(alias, port=80):
    data = jsonp(alias, "/drcom/chkstatus", port)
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


def secure_status(alias):
    try:
        return status(alias, 443), "HTTPS 校验通过"
    except ssl.SSLCertVerificationError:
        return None, "HTTPS 证书校验失败"
    except (ValueError, OSError, http.client.HTTPException, EOFError):
        return None, "HTTPS 认证接口不可用"


def login(ssid, alias, data, config):
    if str(data.get("result")) != "0" or ssid not in config["names"]:
        return False
    secure, reason = secure_status(alias)
    if secure is not None:
        if str(secure["result"]) == "1":
            return True
        data = secure
    elif not config.get("allow_http"):
        raise LoginError(reason + "，未发送密码。请查看连接设置")
    page_port = 443 if secure is not None else 80
    # 使用学校网页提供的终端地址，宿舍路由器后面的本机地址可能不同。
    ip = data.get("v46ip") or data.get("ss5") or data.get("v4ip")
    mac = data.get("ss4") or data.get("olmac")
    if not ip or ip == "0.0.0.0":
        html = request(alias, "/", page_port)
        match = re.search(r"""\b(?:v46ip|ss5|v4ip)\s*=\s*['"]([\d.]+)['"]""", html)
        ip = match[1] if match else ""
        match = re.search(r"""\b(?:ss4|olmac)\s*=\s*['"]([a-fA-F\d:-]+)['"]""", html)
        mac = match[1] if match else mac
    if not ip or not ipaddress.IPv4Address(ip).is_private or ip == "0.0.0.0":
        raise ValueError("缺少校内地址")
    script = request(alias, "/a41.js", page_port)
    if "nanjingtiedao" not in script:
        raise ValueError("未识别认证页")
    # 学校运营商模板与普通校园网模板使用不同的账号后缀。
    carrier_page = any(ipaddress.IPv4Address(a) <= ipaddress.IPv4Address(ip) <= ipaddress.IPv4Address(b)
                       for a, b in (("172.20.0.1", "172.21.63.254"), ("172.21.64.0", "172.21.95.253"),
                                    ("172.22.0.1", "172.22.11.254")))
    suffix = CARRIERS[config["carrier"]] if carrier_page else ""
    if carrier_page and not suffix:
        raise LoginError("宿舍网络需要选择联通或移动")
    if wifi()[:2] != (ssid, alias):
        raise OSError("无线网络已切换")
    mac = re.sub("[:-]", "", mac or "000000000000")
    result = jsonp(alias, "/eportal/?c=Portal&a=login", 443 if secure is not None else 801, login_method=1,
                   user_account=config["user"] + suffix, user_password=config["password"],
                   wlan_user_ip=ip, wlan_user_ipv6="", wlan_user_mac=mac,
                   wlan_ac_ip="", wlan_ac_name="", jsVersion="3.3.3")
    if str(result.get("result")) not in ("1", "ok"):
        raise LoginError(rejection(result))
    return True


def online():
    conn = http.client.HTTPConnection("www.msftconnecttest.com", timeout=5)
    try:
        conn.request("GET", "/connecttest.txt", headers={"Cache-Control": "no-cache"})
        with conn.getresponse() as response:
            return response.status == 200 and response.read(64).strip() == b"Microsoft Connect Test"
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()
