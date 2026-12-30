"""CampusLink macOS Beta 主程序入口。

复用仓库根目录的旗舰双语界面 index.html 与 locales/en.json，
在 macOS 上提供本地 127.0.0.1 控制面板、Keychain 加密凭据、LaunchAgent 自启动、
VPN 分路径校园网自动认证、多源外网探测与 8 项只读网络诊断。
"""
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import sys
import threading
import time
import urllib.request
import webbrowser

import psutil

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import campus_profiles  # noqa: E402
from localization import Language  # noqa: E402
import speed_optimizer  # noqa: E402

try:
    from . import campus_mac as campus
    from . import diagnostics_mac as diagnostics
    from . import keychain
    from . import monitoring_mac as monitoring
    from .menubar import MenuBar
except ImportError:
    import campus_mac as campus
    import diagnostics_mac as diagnostics
    import keychain
    import monitoring_mac as monitoring
    from menubar import MenuBar

VERSION = "1.2.0-beta.2"
REPO = "LVSUGARS/CampusLink"
HOME = keychain.app_support_dir()
PAGE = ROOT / "index.html"
language = Language(HOME / "language.txt")

key = secrets.token_urlsafe(32)
lock = threading.Lock()
fix_lock = threading.Lock()
wake = threading.Event()
stop_event = threading.Event()

state = dict(
    ssid="",
    signal="",
    portal="检测中",
    internet="检测中",
    busy=False,
    events=[],
    checked="—",
    alias="",
    attempts=0,
    failure="",
    message="正在检查网络",
    dns=dict(ok=None, ms=None, detail="等待检测"),
    route=dict(mode="direct", vpn=False, vpn_names=[], proxy=False, proxy_reachable=None, detail="系统直连"),
    probes=dict(ok=None, state="idle", used="", degraded=False, redirect=False, results=[], detail="等待检测"),
)
update_info = dict(version=VERSION, latest="", message="macOS Beta · 未经实机验证", available=False)
config = {}
history = None
menubar = None
failures = 0
transient_errors = 0
last_repair = 0
notified = False
last_ssid = ""
last_scan = {}
session_io_base = {}


def note(text):
    if not state["events"] or state["events"][0][1] != text:
        state["events"] = [[time.strftime("%H:%M:%S"), text], *state["events"][:199]]
    state["message"] = text


def _cred_fingerprint(cfg):
    raw = "\0".join([str(cfg.get("user", "")), str(cfg.get("password", "")), str(cfg.get("carrier", ""))])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _pause_path():
    return HOME / "auth_pause.json"


def _save_auth_pause(cfg, reason):
    if not cfg.get("user"):
        return
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(dict(fingerprint=_cred_fingerprint(cfg), reason=reason))
        tmp = _pause_path().with_suffix(".tmp")
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(_pause_path())
    except OSError:
        pass


def _clear_auth_pause():
    try:
        _pause_path().unlink(missing_ok=True)
    except OSError:
        pass


def _load_auth_pause(cfg):
    if not cfg.get("user"):
        return False
    try:
        saved = json.loads(_pause_path().read_text(encoding="utf-8"))
        if saved.get("fingerprint") == _cred_fingerprint(cfg):
            state.update(attempts=3, failure=str(saved.get("reason") or "上次认证被拒绝，请核对账号后重试"))
            return True
    except (OSError, ValueError, TypeError):
        pass
    return False


def _parse_credentials(form):
    name = str(form.get("user", "")).strip()
    carrier = str(form.get("carrier", ""))
    campus_id = str(form.get("campus_id") or config.get("campus_id") or campus_profiles.DEFAULT_ID)
    if campus_id not in campus_profiles.PROFILES:
        campus_id = campus_profiles.DEFAULT_ID
    profile_def = campus_profiles.PROFILES[campus_id]
    portal_host = ""
    if profile_def.get("allow_custom_portal"):
        portal_host = campus_profiles.validate_portal_host(form.get("portal_host", "")) or profile_def["portal_host"]
    custom_suffix = campus_profiles.validate_custom_suffix(form.get("custom_suffix", ""))
    default_ssid = profile_def.get("default_ssid") or "NTY"
    names = campus_profiles.parse_wifi_names(
        raw_dorms=form.get("dorms"),
        include_default=bool(form.get("school")),
        default_ssid=default_ssid,
        legacy_dorm=str(form.get("dorm", "")),
    )
    if campus.UNKNOWN_SSID in names:
        raise ValueError("无法读取 Wi-Fi 名称，请手动填写真实名称。")
    raw_password = str(form.get("password", ""))
    password = raw_password or (config.get("password") if name and name == config.get("user") else "")
    allowed_carriers = set(campus.CARRIERS) | set(profile_def.get("carriers", {}))
    if not names or carrier not in allowed_carriers:
        raise ValueError("请选择运营商，并指定至少一个 Wi-Fi。")
    if "@" in name:
        raise ValueError("学号无需填写 @ 后缀，请只输入纯学号。")
    return name, password, carrier, names, campus_id, portal_host, custom_suffix


def save(form):
    global config, transient_errors
    name, password, carrier, names, campus_id, portal_host, custom_suffix = _parse_credentials(form)
    if bool(name) != bool(password) or (config.get("user") and not name):
        raise ValueError("请同时填写学号和密码，学号无需后缀。移除账号请使用“清除账号”。")
    data = dict(
        user=name,
        password=password,
        names=names,
        carrier=carrier,
        campus_id=campus_id,
        portal_host=portal_host,
        custom_suffix=custom_suffix,
        auto=bool(form.get("auto")),
        startup=bool(form.get("startup")),
        allow_http=bool(form.get("allow_http")),
        heal=bool(form.get("heal", True)),
        notify=bool(form.get("notify", True)),
        updates=bool(form.get("updates", True)),
    )
    keychain.save_settings(HOME, data)
    config = data
    _clear_auth_pause()
    transient_errors = 0
    state.update(attempts=0, failure="")
    try:
        keychain.set_startup(data["startup"])
    except OSError as exc:
        config["startup"] = keychain.startup_registered()
        wake.set()
        raise ValueError("网络配置已保存，但登录启动设置失败。请检查系统设置中的登录项。") from exc
    note("设置已保存")
    wake.set()


def test_login(form):
    name, password, carrier, names, campus_id, portal_host, custom_suffix = _parse_credentials(form)
    allow_http = bool(form.get("allow_http"))
    test_cfg = dict(
        user=name,
        password=password,
        carrier=carrier,
        names=names,
        campus_id=campus_id,
        portal_host=portal_host,
        custom_suffix=custom_suffix,
        allow_http=allow_http,
    )
    profile = campus_profiles.resolve_profile(test_cfg)
    custom_host = profile["portal_host"] if profile["portal_host"] != campus.PORTAL else None
    ssid, alias, _ = campus.wifi()

    if not name and not password:
        if not ssid:
            return dict(
                ok=False,
                status="wifi_only_offline",
                message="当前未连接 Wi-Fi。请先打开无线开关并连接 NTY 或宿舍 Wi-Fi。",
            )
        if not campus.is_trusted_network(ssid, alias, test_cfg):
            return dict(
                ok=False,
                status="wrong_wifi",
                message=f"当前已连到 {ssid}，不在允许的校园 Wi-Fi 列表中。仅重连模式不会抢占其他网络。",
            )
        return dict(
            ok=True,
            status="wifi_only_ok",
            message=f"当前为仅重连 Wi-Fi 模式，已连接指定网络 {ssid}，不会向学校提交登录凭据。",
        )

    if bool(name) != bool(password):
        raise ValueError("请同时填写学号和密码后再测试自动登录。")
    if not ssid:
        return dict(
            ok=False,
            status="no_wifi",
            message="当前未连接 Wi-Fi。请先打开无线开关并连接 NTY 或宿舍 Wi-Fi。",
        )
    if not campus.is_trusted_network(ssid, alias, test_cfg):
        return dict(
            ok=False,
            status="wrong_wifi",
            message=f"当前连接的 {ssid} 不在你勾选的校园 Wi-Fi 列表中，已跳过登录测试。",
        )

    try:
        portal_data = campus.status(alias, host=custom_host) if custom_host else campus.status(alias)
    except (OSError, ValueError, http.client.HTTPException, EOFError):
        return dict(
            ok=False,
            status="portal_unreachable",
            message="无法连接学校认证状态接口，请确认已连入校园网且未受异常代理拦截。",
        )

    if str(portal_data.get("result")) == "1":
        return dict(
            ok=False,
            status="already_online",
            message="当前已认证，尚未验证新密码。程序不会主动注销现有会话，也不会把当前在线状态当作新密码验证成功。",
        )

    secure, tls_reason = campus.secure_status(alias, host=custom_host) if custom_host else campus.secure_status(alias)
    if secure is None and not allow_http:
        return dict(
            ok=False,
            status="https_blocked",
            message=tls_reason + "，且尚未勾选允许 HTTP 明文登录，未发送密码。",
        )

    try:
        accepted = campus.login(ssid, alias, portal_data, test_cfg)
    except campus.LoginError as err:
        return dict(ok=False, status="rejected", message=str(err))
    except (OSError, ValueError, http.client.HTTPException, EOFError):
        return dict(ok=False, status="network_error", message="登录请求未完成，请确认当前 Wi-Fi 未切换后重试。")

    time.sleep(2 if accepted else 1)
    try:
        after = campus.status(alias, host=custom_host) if custom_host else campus.status(alias)
        authed = str(after.get("result")) == "1"
    except (OSError, ValueError, http.client.HTTPException, EOFError):
        authed = False

    net = campus.check_internet()
    if authed and net["ok"]:
        _clear_auth_pause()
        state.update(portal="已认证", internet="可访问", attempts=0, failure="", probes=net)
        note("测试自动登录成功，校园网和互联网连接正常")
        return dict(ok=True, status="ok", message="测试自动登录成功：已完成校园网认证，且外网连通性校验通过。")
    if authed:
        return dict(
            ok=False,
            status="authed_no_internet",
            message="校园网认证已通过，但外网检测尚未通过。请检查 DNS、VPN/代理设置，或稍后在状态页复查。",
        )
    return dict(ok=False, status="still_unauthed", message="提交后学校仍返回未认证，请核对学号、密码与运营商模板。")


def check_updates():
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{REPO}/releases/latest",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "CampusLink-macOS-Beta/" + VERSION},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read(512 * 1024).decode("utf-8"))
        tag = str(data.get("tag_name") or "").removeprefix("v")
        update_info.update(latest=tag, available=False, message=f"GitHub 最新正式版 v{tag}（当前为 macOS Beta）" if tag else "macOS Beta")
    except Exception:
        update_info.update(message="无法检查更新（macOS Beta 暂不支持原地自动替换）", available=False)


def probe(action):
    global transient_errors
    names = config.get("names", [])
    ssid, alias, signal = campus.wifi()
    auto = bool(config.get("auto")) or action == "repair"

    if not ssid and auto and action != "check" and names:
        note("正在连接已保存的 Wi-Fi")
        campus.reconnect(names)
        ssid, alias, signal = campus.wifi()

    state.update(ssid=ssid, alias=alias, signal=signal)
    if not ssid:
        transient_errors = 0
        state.update(portal="未认证", internet="检测失败")
        return note("Wi-Fi 未连接，请检查无线开关并连接已保存的校园网络")

    route = campus.detect_route(alias)
    dns = campus.check_dns()
    state.update(route=route, dns=dns)

    if not names:
        net = campus.check_internet()
        state.update(portal="未配置", internet="可访问" if net["ok"] else "检测失败", probes=net)
        return note("请先设置校园网账号和允许自动连接的 Wi-Fi")

    if not campus.is_trusted_network(ssid, alias, config):
        net = campus.check_internet()
        state.update(portal="范围外", internet="可访问" if net["ok"] else "检测失败", probes=net)
        return note("当前 Wi-Fi 不在列表中，已跳过自动登录")

    host = campus_profiles.resolve_profile(config)["portal_host"]
    portal_data = None
    portal_err = False
    try:
        portal_data = campus.status(alias, host=host)
        authed = str(portal_data.get("result")) == "1"
    except (OSError, ValueError, http.client.HTTPException, EOFError):
        authed = None
        portal_err = True

    if action == "repair":
        state["attempts"] = 0
        state["failure"] = ""
        _clear_auth_pause()

    if authed is False and auto and action != "check" and config.get("user") and state["attempts"] < 3:
        note("正在登录校园网")
        try:
            if campus.login(ssid, alias, portal_data, config):
                state["attempts"] = 0
                state["failure"] = ""
                _clear_auth_pause()
                note("校园网认证成功")
                time.sleep(2)
                portal_data = campus.status(alias, host=host)
                authed = str(portal_data.get("result")) == "1"
        except campus.LoginError as err:
            state["attempts"] = 3
            state["failure"] = str(err)
            _save_auth_pause(config, str(err))
            state.update(portal="未认证", internet="检测失败")
            return note(str(err) + "。已暂停重试")
        except (OSError, ValueError, http.client.HTTPException, EOFError):
            state["attempts"] += 1
            transient_errors += 1

    net = campus.check_internet()
    state["probes"] = net
    if authed is True:
        state["portal"] = "已认证"
        if net["ok"]:
            transient_errors = 0
            state["internet"] = "可访问"
            if route["vpn"]:
                return note("校内认证正常，系统外网经 VPN 正常访问")
            if net["degraded"]:
                return note("校园网和互联网连接正常（主探测地址受限，备用外网访问正常）")
            return note("校园网和互联网连接正常")
        state["internet"] = "检测失败"
        if route["vpn"]:
            return note("校内已认证，当前外网走 VPN 路径且探测未通过，请核对 VPN 节点或规则")
        if route["proxy"] and route["proxy_reachable"] is False:
            return note("校内已认证，检测到本机系统代理端口不通，请启动代理软件或关闭手动代理")
        if dns["ok"] is False:
            return note("校内已认证，但域名解析失败。可前往断网修复刷新 DNS 缓存")
        return note("校内已认证，多源外网探测未通过。请核对本机 DNS、VPN/代理或运行断网修复")

    if authed is False:
        state["portal"] = "未认证"
        state["internet"] = "重定向至认证页" if net["redirect"] else ("可访问" if net["ok"] else "检测失败")
        if not config.get("user"):
            return note("请填写学号和密码以启用网页认证")
        if state["attempts"] >= 3:
            return note((state["failure"] or "多次登录未成功，请核对账号和运营商") + "。已暂停重试")
        return note("校园网尚未认证，请稍后重试或点击立即重连")

    # portal_err
    state["portal"] = "无法确认"
    if net["ok"]:
        state["internet"] = "可访问"
        return note("系统外网可访问，但校内认证接口暂无法确认（可能受代理或校内路由影响）")
    state["internet"] = "无法判断" if portal_err else "检测失败"
    return note("暂时无法判断故障来源：校内认证接口和外网探测均无明确回复。请检查浏览器能否打开网页、VPN/代理设置或运行断网修复")


def _menubar_title():
    ssid = (state.get("ssid") or "")[:10]
    q = state.get("quality") or {}
    lat = q.get("latency")
    if state.get("busy"):
        return "↻ CL"
    if state.get("internet") == "可访问":
        dot = "◆" if (state.get("route") or {}).get("vpn") else "●"
        suffix = f" {lat}ms" if lat is not None else ""
        return f"{dot} {ssid or 'CL'}{suffix}"
    if state.get("portal") == "未认证" and ssid:
        return f"◐ {ssid}"
    return "○ CL"


def after_probe(action):
    global failures, notified, last_ssid
    now = int(time.time())
    names = config.get("names", [])
    if state["ssid"] != last_ssid:
        if last_ssid and state["ssid"]:
            note("无线网络已切换")
        last_ssid = state["ssid"]
        failures = 0
        notified = False
    if history:
        history.update(state, names, now)
    online = state["internet"] == "可访问"
    bar_title = _menubar_title()
    if online:
        failures = 0
        notified = False
        if menubar:
            menubar.update(state["message"], "", bar_title)
    else:
        failures += 1
        alert = ""
        if config.get("notify", True) and not notified and (failures >= 2 or state["attempts"] >= 3):
            alert = state["message"]
            notified = True
        if menubar:
            menubar.update(state["message"], alert, bar_title)


def monitor():
    while not stop_event.is_set():
        wake.clear()
        with lock:
            action = state.pop("action", "auto")
            state["busy"] = True
            try:
                probe(action)
                after_probe(action)
            except Exception as error:
                note("网络检测未完成，请重试（" + type(error).__name__ + "）")
            finally:
                state.update(busy=False, checked=time.strftime("%H:%M:%S"))
        interval = 30 if state["internet"] == "可访问" else min(60, 8 * (2 ** min(transient_errors, 3)))
        deadline = time.monotonic() + interval
        while time.monotonic() < deadline:
            if wake.wait(min(5, max(0.1, deadline - time.monotonic()))) or stop_event.is_set():
                break
            try:
                cur = campus.wifi()[0]
                if cur and cur != last_ssid:
                    break
            except Exception:
                pass


def snapshot():
    settings = {k: v for k, v in config.items() if k != "password"}
    settings.setdefault("startup", False)
    profile = campus_profiles.resolve_profile(config)
    settings.setdefault("campus_id", profile["id"])
    settings.setdefault("portal_host", profile["portal_host"])
    alias = state["alias"]
    io = psutil.net_io_counters(pernic=True).get(alias)
    session_rx = session_tx = None
    if io and alias:
        base = session_io_base.get(alias)
        if not base or io.bytes_recv < base[0] or io.bytes_sent < base[1]:
            session_io_base[alias] = (io.bytes_recv, io.bytes_sent)
            base = session_io_base[alias]
        session_rx = io.bytes_recv - base[0]
        session_tx = io.bytes_sent - base[1]
    return dict(
        state,
        settings=settings,
        campus_profile=dict(id=profile["id"], name=profile["name"], short_name=profile.get("short_name", profile["name"]), portal_host=profile["portal_host"], default_ssid=profile.get("default_ssid", "")),
        campuses=campus_profiles.list_profiles(),
        update=update_info.copy(),
        history=history.summary(int(time.time())) if history else {},
        rx=io.bytes_recv if io else None,
        tx=io.bytes_sent if io else None,
        session_rx=session_rx,
        session_tx=session_tx,
    )


def export_report():
    snap = snapshot()
    user = str(config.get("user") or "")
    masked_user = (user[:3] + "****" + user[-2:]) if len(user) > 5 else ("***" if user else "")
    return dict(
        exported_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        version=VERSION,
        platform="macOS (Beta)",
        campus_profile=snap.get("campus_profile"),
        account=dict(configured=bool(user), masked_id=masked_user, carrier=config.get("carrier", ""), trusted_count=len(config.get("names", [])), allow_http=bool(config.get("allow_http"))),
        connection=dict(
            ssid=snap.get("ssid"),
            alias=snap.get("alias"),
            signal=snap.get("signal"),
            portal=snap.get("portal"),
            internet=snap.get("internet"),
            checked=snap.get("checked"),
            message=snap.get("message"),
            route=snap.get("route"),
            dns=snap.get("dns"),
            probes=snap.get("probes"),
            quality=snap.get("quality"),
            session_rx_bytes=snap.get("session_rx"),
            session_tx_bytes=snap.get("session_tx"),
        ),
        outages_summary=snap.get("history"),
        diagnostics=last_scan,
        events=snap.get("events", []),
    )


class Panel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, obj, code=200):
        html = isinstance(obj, bytes)
        content = obj if html else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.headers.get("Host") != self.server.address or self.path != "/":
            return self.reply({}, 404)
        self.reply(language.panel(PAGE.read_bytes(), platform="macos"))

    def do_POST(self):
        if (
            self.headers.get("Host") != self.server.address
            or self.headers.get("Origin") != "http://" + self.server.address
            or not secrets.compare_digest(self.headers.get("X-Panel-Key", ""), key)
        ):
            return self.reply({}, 403)
        if self.path == "/status":
            return self.reply(snapshot())
        if self.path == "/exit":
            self.reply({})
            stop_event.set()
            wake.set()
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            if menubar:
                menubar.close()
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 8192:
                return self.reply({}, 400)
            form = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/language":
                with lock:
                    language.select(form.get("language"))
                    if menubar:
                        menubar.update(state["message"])
                return self.reply({})
            if self.path == "/https":
                ssid, alias, _ = campus.wifi()
                names = config.get("names", [])
                if not ssid or (names and not campus.is_trusted_network(ssid, alias, config)):
                    raise ValueError("请先连接已保存的校园 Wi-Fi")
                profile = campus_profiles.resolve_profile(config)
                custom_host = profile["portal_host"] if profile["portal_host"] != campus.PORTAL else None
                res = campus.secure_status(alias, host=custom_host) if custom_host else campus.secure_status(alias)
                return self.reply({"message": res[1]})
            if self.path == "/export":
                return self.reply(export_report())
            if self.path == "/test-login":
                with lock:
                    return self.reply(test_login(form))
            if self.path == "/backups":
                return self.reply({"items": diagnostics.list_backups(HOME)})
            if self.path == "/updates":
                check_updates()
                return self.reply(update_info.copy())
            if self.path == "/install":
                raise ValueError("macOS Beta 暂不支持原地自动更新，请从 GitHub Releases 下载新版。")
            if self.path == "/scan":
                rows = diagnostics.scan()
                last_scan.clear()
                last_scan.update(rows)
                return self.reply(rows)
            if self.path == "/speed-audit":
                return self.reply(speed_optimizer.audit_macos())
            if self.path == "/speed-apply":
                if not fix_lock.acquire(blocking=False):
                    return self.reply({"error": "已有修复任务在运行，请稍候。"}, 409)
                try:
                    msg = speed_optimizer.apply_macos(str(form.get("mode", "")), str(form.get("preset", "")))
                    wake.set()
                    return self.reply({"message": msg, "audit": speed_optimizer.audit_macos()})
                finally:
                    fix_lock.release()
            if self.path in ("/fix", "/auto-fix"):
                if not fix_lock.acquire(blocking=False):
                    return self.reply({"error": "已有修复任务在运行，请稍候。"}, 409)
                try:
                    if self.path == "/fix":
                        return self.reply(
                            {"message": diagnostics.repair(form["action"], HOME, str(form.get("backup", "")))}
                        )
                    rows, message = diagnostics.auto_repair()
                    net = campus.check_internet()
                    wake.set()
                    return self.reply({"rows": rows, "message": message, "online": net["ok"], "detail": net["detail"]})
                finally:
                    fix_lock.release()
            with lock:
                if self.path == "/save":
                    save(form)
                elif self.path == "/forget":
                    keychain.set_startup(False)
                    keychain.clear_settings(HOME)
                    _clear_auth_pause()
                    config.clear()
                    state.update(attempts=0, events=[], failure="")
                    if history:
                        history.active = None
                        history.records = []
                        history.path.unlink(missing_ok=True)
                    note("账号已清除，自动启动已关闭")
                    wake.set()
                elif self.path in ("/repair", "/check"):
                    state["action"] = self.path[1:]
                    wake.set()
                else:
                    return self.reply({}, 404)
            self.reply({})
        except ValueError as error:
            self.reply({"error": str(error)}, 400)
        except Exception:
            self.reply({"error": "操作失败，请检查本机文件和启动项权限。"}, 500)


def main():
    global config, history, menubar, transient_errors
    stop_event.clear()
    transient_errors = 0
    HOME.mkdir(parents=True, exist_ok=True)
    link = HOME / "panel.txt"
    background = "--background" in sys.argv

    instance_lock = keychain.SingleInstanceLock(HOME / "app.lock")
    if not instance_lock.acquire():
        if not background and link.exists():
            webbrowser.open(link.read_text(encoding="utf-8").strip())
        return

    try:
        config = keychain.load_settings(HOME)
        if config:
            config["startup"] = keychain.startup_registered()
            config["names"] = [name for name in config.get("names", []) if name != campus.UNKNOWN_SSID]
            _load_auth_pause(config)
    except Exception:
        note("无法读取本机配置，请重新保存账号")

    with ThreadingHTTPServer(("127.0.0.1", 0), Panel) as server:
        server.address = "127.0.0.1:" + str(server.server_port)
        url = "http://" + server.address + "/#" + key
        link.write_text(url, encoding="utf-8")
        history = monitoring.History(HOME / "outages.json")

        def reconnect():
            state["action"] = "repair"
            wake.set()

        def shutdown():
            stop_event.set()
            wake.set()
            threading.Thread(target=server.shutdown, daemon=True).start()

        menubar = MenuBar(lambda: webbrowser.open(url), reconnect, shutdown, language.translate)
        threading.Thread(target=monitoring.sample, args=(state, stop_event), daemon=True).start()
        threading.Thread(target=monitor, daemon=True).start()
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

        if not background:
            webbrowser.open(url)

        try:
            ran_menubar = menubar.run_blocking()
            if not ran_menubar:
                while not stop_event.is_set() and server_thread.is_alive():
                    stop_event.wait(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            stop_event.set()
            wake.set()
            server.shutdown()
            if history:
                history.finish(int(time.time()), "停止监测")
            link.unlink(missing_ok=True)
            instance_lock.release()


if __name__ == "__main__":
    main()
