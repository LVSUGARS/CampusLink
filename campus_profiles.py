"""多校区 / 通用 Dr.COM 档案加载与安全校验（Windows 与 macOS 共用）。"""
import ipaddress
import json
from pathlib import Path
import re
import sys

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
DEFAULT_PROFILES = {
    "default": "njts-pukou",
    "profiles": [
        {
            "id": "njts-pukou",
            "name": "南京铁道职院 · 浦口校区",
            "short_name": "浦口校区",
            "description": "默认适配浦口校区教学区 NTY 与宿舍运营商网段，校验校内认证页特征。",
            "portal_host": "192.168.138.198",
            "http_port": 80,
            "https_port": 443,
            "login_port": 801,
            "default_ssid": "NTY",
            "verify_script": "/a41.js",
            "verify_token": "nanjingtiedao",
            "allow_custom_portal": False,
            "carriers": {"联通": "@unicom", "移动": "@cmcc", "校园网": ""},
            "carrier_ip_ranges": [
                ["172.20.0.1", "172.21.63.254"],
                ["172.21.64.0", "172.21.95.253"],
                ["172.22.0.1", "172.22.11.254"],
            ],
        }
    ],
}

_HOST_RE = re.compile(r"^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$")
_SUFFIX_RE = re.compile(r"^[A-Za-z0-9@._-]{0,32}$")


def load_catalog():
    for candidate in (ROOT / "campuses.json", Path(__file__).resolve().with_name("campuses.json")):
        if candidate.is_file():
            try:
                data = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("profiles"):
                    return data
            except (OSError, ValueError):
                pass
    return DEFAULT_PROFILES


CATALOG = load_catalog()
PROFILES = {p["id"]: p for p in CATALOG["profiles"]}
DEFAULT_ID = CATALOG.get("default", "njts-pukou")


def list_profiles():
    return [
        dict(
            id=p["id"],
            name=p["name"],
            short_name=p.get("short_name", p["name"]),
            description=p.get("description", ""),
            portal_host=p["portal_host"],
            default_ssid=p.get("default_ssid", ""),
            allow_custom_portal=bool(p.get("allow_custom_portal")),
            carriers=list(p.get("carriers", {}).keys()),
        )
        for p in CATALOG["profiles"]
    ]


def validate_portal_host(host):
    """仅允许私网 IPv4（RFC1918/CGNAT/链路本地）或校内域名（.edu.cn / .local / 内网单段名），防止 SSRF。"""
    value = str(host or "").strip()
    if not value:
        return ""
    if len(value) > 120 or any(c in value for c in "/:\\?#@ \t\r\n"):
        raise ValueError("认证网关地址格式无效，请仅填写私网 IP 或校内域名（无需 http://）。")
    try:
        ip = ipaddress.IPv4Address(value)
        if ip.is_private or ip.is_link_local or (ipaddress.IPv4Address("100.64.0.0") <= ip <= ipaddress.IPv4Address("100.127.255.255")):
            return str(ip)
        raise ValueError("认证网关 IP 必须为校园内网私网地址。")
    except ipaddress.AddressValueError:
        pass
    low = value.lower()
    if not _HOST_RE.fullmatch(low):
        raise ValueError("认证网关域名格式无效。")
    if low.endswith(".edu.cn") or low.endswith(".local") or low.endswith(".lan") or "." not in low:
        return low
    raise ValueError("自定义认证网关仅支持私网 IP 或 .edu.cn / 内网域名。")


def validate_custom_suffix(suffix):
    value = str(suffix or "").strip()
    if not _SUFFIX_RE.fullmatch(value):
        raise ValueError("自定义运营商后缀仅支持字母、数字及 @ . _ - 字符。")
    return value


def resolve_profile(config=None):
    cfg = config or {}
    pid = str(cfg.get("campus_id") or DEFAULT_ID)
    base = dict(PROFILES.get(pid, PROFILES[DEFAULT_ID]))
    base["carriers"] = dict(base.get("carriers", {}))
    if base.get("allow_custom_portal") and cfg.get("portal_host"):
        base["portal_host"] = validate_portal_host(cfg["portal_host"]) or base["portal_host"]
    if cfg.get("custom_suffix"):
        base["custom_suffix"] = validate_custom_suffix(cfg["custom_suffix"])
    else:
        base["custom_suffix"] = ""
    return base


def parse_wifi_names(raw_dorms=None, include_default=False, default_ssid="NTY", legacy_dorm=""):
    """解析多个自定义 Wi-Fi（支持列表或逗号/顿号/分号/换行分隔），保持顺序去重。"""
    items = []
    if include_default and default_ssid:
        items.append(default_ssid)

    def _consume(val):
        if isinstance(val, (list, tuple)):
            for x in val:
                _consume(x)
        elif isinstance(val, str):
            for part in re.split(r"[,，、;\n\r]+", val):
                cleaned = part.strip()
                if cleaned:
                    items.append(cleaned)

    _consume(raw_dorms)
    _consume(legacy_dorm)

    result = []
    seen = set()
    for ssid in items:
        if len(ssid) > 32:
            raise ValueError(f"Wi-Fi 名称过长（最多 32 个字符）：{ssid[:20]}…")
        if ssid not in seen:
            seen.add(ssid)
            result.append(ssid)
        if len(result) >= 12:
            break
    return result
