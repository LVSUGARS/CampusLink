"""南京铁道职业技术学院校园网。只在用户指定的无线网络上访问校内接口。"""
import ctypes
import gzip
import http.client
import ipaddress
import json
import re
import secrets
import socket
import subprocess
import time
from urllib.parse import urlencode, quote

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
        conn.sock = sock
        conn.request("GET", path, headers={"Referer": f"http://{PORTAL}/", "Cache-Control": "no-cache"})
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


def jsonp(alias, path, port=80, **params):
    query = urlencode(dict(callback="dr1003", **params, v=secrets.randbelow(10000)+500), quote_via=quote)
    raw = request(alias, path + ("&" if "?" in path else "?") + query, port)
    m = re.fullmatch(r"\s*dr1003\((\{.*\})\);?\s*", raw, re.S)
    if not m:
        raise ValueError("认证响应异常")
    return json.loads(m[1])


def status(alias):
    data = jsonp(alias, "/drcom/chkstatus")
    if str(data.get("result")) not in ("1", "0"):
        raise ValueError("认证状态未知")
    return data


def login(ssid, alias, data, config):
    if str(data.get("result")) != "0" or ssid not in config["names"]:
        return False
    # 使用学校网页提供的终端地址，宿舍路由器后面的本机地址可能不同。
    ip = data.get("v46ip") or data.get("ss5") or data.get("v4ip")
    mac = data.get("ss4") or data.get("olmac")
    if not ip or ip == "0.0.0.0":
        html = request(alias, "/")
        match = re.search(r"""\b(?:v46ip|ss5|v4ip)\s*=\s*['"]([\d.]+)['"]""", html)
        ip = match[1] if match else ""
        match = re.search(r"""\b(?:ss4|olmac)\s*=\s*['"]([a-fA-F\d:-]+)['"]""", html)
        mac = match[1] if match else mac
    if not ip or not ipaddress.IPv4Address(ip).is_private or ip == "0.0.0.0":
        raise ValueError("缺少校内地址")
    script = request(alias, "/a41.js")
    if "nanjingtiedao" not in script:
        raise ValueError("未识别认证页")
    # 学校运营商模板与普通校园网模板使用不同的账号后缀。
    carrier_page = any(ipaddress.IPv4Address(a) <= ipaddress.IPv4Address(ip) <= ipaddress.IPv4Address(b)
                       for a, b in (("172.20.0.1", "172.21.63.254"), ("172.21.64.0", "172.21.95.253"),
                                    ("172.22.0.1", "172.22.11.254")))
    suffix = CARRIERS[config["carrier"]] if carrier_page else ""
    if carrier_page and not suffix:
        return False
    if wifi()[:2] != (ssid, alias):
        raise OSError("无线网络已切换")
    mac = re.sub("[:-]", "", mac or "000000000000")
    result = jsonp(alias, "/eportal/?c=Portal&a=login", 801, login_method=1,
                   user_account=config["user"] + suffix, user_password=config["password"],
                   wlan_user_ip=ip, wlan_user_ipv6="", wlan_user_mac=mac,
                   wlan_ac_ip="", wlan_ac_name="", jsVersion="3.3.3")
    return str(result.get("result")) in ("1", "ok")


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
