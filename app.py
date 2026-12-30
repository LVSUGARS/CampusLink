import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
import winreg
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import psutil
import win32crypt
import win32event
import win32api

import campus
import campus_profiles
import diagnostics
import monitoring
import speed_optimizer
import updates
from tray import Tray
from localization import Language

HOME = Path(os.environ["LOCALAPPDATA"]) / "NJTSCampusLink"
language = Language(HOME / "language.txt")
CONFIG = HOME / "settings.bin"
AUTH_PAUSE = HOME / "auth_pause.json"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP = "NJTSCampusLink"
PAGE = Path(__file__).with_name("index.html")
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
config = {}
history = None
tray = None
sleeping = False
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
        HOME.mkdir(exist_ok=True)
        payload = json.dumps(dict(fingerprint=_cred_fingerprint(cfg), reason=reason))
        temp = _pause_path().with_suffix(".tmp")
        temp.write_text(payload, encoding="utf-8")
        temp.replace(_pause_path())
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


def _check_internet():
    # 兼容直接 mock campus.online 的回归测试；正常运行时走多源探测。
    if getattr(campus.online, "__module__", "") != "campus":
        ok = bool(campus.online())
        return dict(
            ok=ok,
            state="ok" if ok else "failed",
            used="msft" if ok else "",
            degraded=False,
            redirect=False,
            results=[],
            detail="外网访问正常" if ok else "外网检测失败",
        )
    return campus.check_internet()


def _detect_route(alias):
    try:
        return campus.detect_route(alias)
    except Exception:
        return dict(mode="direct", vpn=False, vpn_names=[], proxy=False, proxy_reachable=None, detail="系统直连")


def _check_dns():
    try:
        return campus.check_dns()
    except Exception:
        return dict(ok=None, ms=None, detail="未检测")


def startup_command():
    args = [sys.executable]
    if not getattr(sys, "frozen", False):
        args[0] = str(Path(sys.executable).with_name("pythonw.exe"))
        args.append(str(Path(__file__).resolve()))
    return subprocess.list2cmdline(args + ["--background"])


def startup_registered():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as reg:
            return winreg.QueryValueEx(reg, APP)[0] == startup_command()
    except (FileNotFoundError, OSError):
        return False


def startup(enabled):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as reg:
        if enabled:
            winreg.SetValueEx(reg, APP, 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(reg, APP)
            except FileNotFoundError:
                pass


def _parse_credentials(form, require_valid_target=True):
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
    raw_password = str(form.get("password", ""))
    password = raw_password or (config.get("password") if name and name == config.get("user") else "")
    allowed_carriers = set(campus.CARRIERS) | set(profile_def.get("carriers", {}))
    if require_valid_target and (not names or carrier not in allowed_carriers):
        raise ValueError("请选择运营商，并指定至少一个 Wi-Fi。")
    if "@" in name:
        raise ValueError("学号无需填写 @ 后缀，请只输入纯学号。")
    return name, password, carrier, names, campus_id, portal_host, custom_suffix


def save(form):
    global config, transient_errors
    name, password, carrier, names, campus_id, portal_host, custom_suffix = _parse_credentials(
        form, require_valid_target=True
    )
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
        widget=bool(form.get("widget", True)),
        widget_mode=str(form.get("widget_mode") or config.get("widget_mode") or "smart"),
    )
    HOME.mkdir(exist_ok=True)
    blob = win32crypt.CryptProtectData(json.dumps(data).encode(), APP, None, None, None, 1)
    temp = CONFIG.with_suffix(".tmp")
    temp.write_bytes(blob)
    startup(data["startup"])
    temp.replace(CONFIG)
    config = data
    if tray:
        tray.set_widget_visible(data["widget"])
        tray.set_widget_mode(data["widget_mode"])
    _clear_auth_pause()
    transient_errors = 0
    state.update(attempts=0, failure="")
    note("设置已保存")
    wake.set()


def test_login(form):
    """在账号设置旁提供受控单次验证，绝不主动注销已在线会话或无提示降级 HTTP。"""
    name, password, carrier, names, campus_id, portal_host, custom_suffix = _parse_credentials(
        form, require_valid_target=True
    )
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

    if not name and not password:
        ssid, _, _ = campus.wifi()
        if not ssid:
            return dict(
                ok=False,
                status="wifi_only_offline",
                message="当前为仅重连 Wi-Fi 模式（未填写账号），且未连接 Wi-Fi。请先检查无线开关、系统位置权限并在 Windows 中保存目标网络。",
            )
        if ssid not in names:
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

    ssid, alias, _ = campus.wifi()
    if not ssid:
        return dict(
            ok=False,
            status="no_wifi",
            message="当前未连接 Wi-Fi。请先打开无线开关、确认系统位置权限已开启，并连接已保存的 NTY 或宿舍 Wi-Fi。",
        )
    if ssid not in names:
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

    net = _check_internet()
    if authed and net["ok"]:
        _clear_auth_pause()
        state.update(portal="已认证", internet="可访问", attempts=0, failure="", probes=net)
        note("测试自动登录成功，校园网和互联网连接正常")
        return dict(ok=True, status="success", message="测试自动登录成功：已完成校园网认证，且外网连通性校验通过。")
    if authed:
        state.update(portal="已认证", probes=net)
        return dict(
            ok=False,
            status="authed_no_internet",
            message="校园网认证已通过，但外网检测尚未通过。请检查 DNS、VPN/代理设置，或稍后在状态页复查。",
        )
    return dict(ok=False, status="not_authenticated", message="提交后学校仍返回未认证，请核对学号、密码与运营商模板。")


def probe(action):
    global transient_errors, last_ssid
    manual = action == "repair"
    automate = action != "check" and config.get("auto", False)
    if manual:
        _clear_auth_pause()
        state.update(attempts=0, failure="")
        transient_errors = 0

    ssid, alias, signal = campus.wifi()
    if ssid and ssid != last_ssid:
        transient_errors = 0
        if last_ssid and state.get("attempts", 0) < 3:
            state["attempts"] = 0
    last_ssid = ssid

    if history and not ssid and history.tracking:
        history.update(dict(ssid=""), config.get("names", []), int(time.time()))
    if not ssid and config and (manual or automate):
        note("正在连接已保存的 Wi-Fi")
        if campus.reconnect(config["names"]):
            time.sleep(2)
            ssid, alias, signal = campus.wifi()

    route = _detect_route(alias)
    state.update(ssid=ssid, alias=alias, signal=signal, portal="未检测", internet="未检测", route=route)
    if not ssid:
        state["dns"] = dict(ok=False, ms=None, detail="Wi-Fi 未连接")
        state["probes"] = dict(ok=False, state="failed", used="", degraded=False, redirect=False, results=[], detail="Wi-Fi 未连接")
        note("Wi-Fi 未连接，请检查无线开关、系统位置权限和已保存的网络")
        return

    allowed = ssid in config.get("names", [])
    profile = campus_profiles.resolve_profile(config)
    custom_host = profile["portal_host"] if profile["portal_host"] != campus.PORTAL else None
    portal_transient = False
    if allowed or (not config and action == "check"):
        try:
            data = campus.status(alias, host=custom_host) if custom_host else campus.status(alias)
            if str(data["result"]) == "1":
                state.update(portal="已认证", attempts=0, failure="")
                _clear_auth_pause()
            else:
                state["portal"] = "未认证"
                if history:
                    history.update(state, config.get("names", []), int(time.time()))
                if allowed and config.get("user") and (manual or (automate and state["attempts"] < 3)):
                    note("正在登录校园网")
                    state["failure"] = ""
                    state["attempts"] += 1
                    accepted = campus.login(ssid, alias, data, config)
                    time.sleep(3 if accepted else 1)
                    after = campus.status(alias, host=custom_host) if custom_host else campus.status(alias)
                    if str(after["result"]) == "1":
                        state.update(portal="已认证", attempts=0, failure="")
                        _clear_auth_pause()
                        note("校园网认证成功")
                    elif not accepted:
                        state["attempts"] = 3
                        _save_auth_pause(config, state.get("failure") or "学校未接受当前凭据")
        except campus.LoginError as error:
            reason = str(error)
            state.update(attempts=3, failure=reason)
            _save_auth_pause(config, reason)
        except (OSError, ValueError, http.client.HTTPException, EOFError):
            state["portal"] = "无法确认"
            portal_transient = True
    elif not allowed:
        state["portal"] = "未配置" if not config else "范围外"

    net = _check_internet()
    ok = bool(net["ok"])
    dns_info = dict(ok=True, ms=None, detail="外网正常") if ok else _check_dns()
    state["dns"] = dns_info
    state["probes"] = net

    indeterminate = (
        allowed
        and state["portal"] == "无法确认"
        and not ok
        and not net.get("redirect")
    )
    if ok:
        state["internet"] = "可访问"
        transient_errors = 0
    elif net.get("redirect"):
        state["internet"] = "重定向至认证页"
    elif indeterminate:
        state["internet"] = "无法判断"
        transient_errors = min(transient_errors + 1, 5)
    else:
        state["internet"] = "检测失败"
        if portal_transient or net.get("state") == "failed":
            transient_errors = min(transient_errors + 1, 5)

    if not config:
        note("请先设置校园网账号和允许自动连接的 Wi-Fi")
    elif not allowed:
        note("当前 Wi-Fi 不在列表中，已跳过自动登录")
    elif not config.get("user") and state["portal"] == "未认证":
        note("请填写学号和密码以启用网页认证")
    elif state["portal"] == "未认证":
        if state["attempts"] >= 3:
            note((state.get("failure") or "多次登录未成功，请核对账号和运营商") + "。已暂停重试")
        elif net.get("redirect"):
            note("外网请求被重定向至认证页，请稍后重试或点击立即重连")
        else:
            note("校园网尚未认证，请稍后重试或点击立即重连")
    elif indeterminate:
        note("暂时无法判断故障来源：校内认证接口和外网探测均无明确回复。请检查浏览器能否打开网页、VPN/代理设置或运行断网修复")
    elif state["portal"] == "无法确认":
        if ok:
            note("系统外网可访问，但校内认证接口暂无法确认（可能受代理或校内路由影响）")
        else:
            note("无法确认学校认证状态，请检查校内网络或 VPN")
    elif not ok:
        if route.get("vpn"):
            note("校内已认证，当前外网走 VPN 路径且探测未通过，请核对 VPN 节点或规则")
        elif route.get("proxy") and route.get("proxy_reachable") is False:
            note("校内已认证，检测到本机系统代理端口不通，请启动代理软件或关闭手动代理")
        elif dns_info.get("ok") is False:
            note("校内已认证，但域名解析失败。可前往断网修复刷新 DNS 缓存")
        else:
            note("校内已认证，多源外网探测未通过。请核对本机 DNS、VPN/代理或运行断网修复")
    elif not config.get("user"):
        note("填写一次学号和密码，即可在认证失效后自动登录")
    elif route.get("vpn"):
        note("校内认证正常，系统外网经 VPN 正常访问")
    elif net.get("degraded"):
        note("校园网和互联网连接正常（主探测地址受限，备用外网访问正常）")
    else:
        note("网络正常，无需修复" if manual else "校园网和互联网连接正常")


def power(event):
    global sleeping, transient_errors
    sleeping = event == "sleep"
    if sleeping:
        if history:
            history.finish(int(time.time()), "进入睡眠")
    else:
        transient_errors = 0
        wake.set()


def after_probe(action):
    global failures, last_repair, notified
    names = config.get("names", [])
    history.update(state, names, int(time.time()))
    bad = state["internet"] in ("检测失败", "重定向至认证页", "无法判断") or state["portal"] == "未认证" or not state["ssid"]
    watched = state["ssid"] in names or (not state["ssid"] and history.tracking)
    if not watched or not bad:
        failures, notified = 0, False
    elif action != "check":
        failures += 1
    if (
        failures >= 2
        and action == "auto"
        and config.get("auto")
        and config.get("heal", True)
        and state["portal"] != "未认证"
        and state["internet"] == "检测失败"
        and state["ssid"]
        and not state.get("route", {}).get("vpn")
        and time.time() - last_repair >= 600
        and fix_lock.acquire(False)
    ):
        try:
            last_repair = time.time()
            if campus.wifi()[:2] == (state["ssid"], state["alias"]):
                _, message = diagnostics.auto_repair(state["alias"])
                note(message)
                probe("check")
                history.update(state, names, int(time.time()))
                if state["internet"] == "可访问":
                    failures, notified = 0, False
        finally:
            fix_lock.release()
    alert = ""
    if (
        watched
        and failures
        and not notified
        and config.get("auto")
        and config.get("notify", True)
        and (failures >= 3 or state.get("failure"))
    ):
        alert = state["message"]
        notified = True
    if tray:
        tray.update(state["message"], alert)


def _backoff_interval():
    if transient_errors <= 0:
        return 30
    return min(300, 30 * (2 ** min(transient_errors, 4)))


def _wait_next_cycle(seconds):
    deadline = time.monotonic() + seconds
    while not stop_event.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        chunk = min(remaining, 5 if not sleeping else 15)
        if wake.wait(chunk):
            return
        if not sleeping:
            try:
                cur_ssid = campus.wifi()[0]
                if cur_ssid != last_ssid:
                    return
            except Exception:
                pass


def monitor():
    checked_updates = 0
    while not stop_event.is_set():
        wake.clear()
        if sleeping:
            wake.wait(30)
            continue
        with lock:
            action = state.pop("action", "auto")
            state["busy"] = True
            try:
                probe(action)
                if not sleeping:
                    after_probe(action)
                if (
                    state["internet"] == "可访问"
                    and config.get("updates", True)
                    and time.time() - checked_updates >= 86400
                ):
                    checked_updates = time.time()
                    threading.Thread(target=updates.check, daemon=True).start()
            except Exception as error:
                note("网络检测未完成，请重试（" + type(error).__name__ + "）")
            finally:
                state.update(busy=False, checked=time.strftime("%H:%M:%S"))
        _wait_next_cycle(_backoff_interval())


def snapshot():
    settings = {k: v for k, v in config.items() if k != "password"}
    settings["startup"] = startup_registered()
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
        update=updates.info.copy(),
        history=history.summary(int(time.time())) if history else {},
        rx=io.bytes_recv if io else None,
        tx=io.bytes_sent if io else None,
        session_rx=session_rx,
        session_tx=session_tx,
    )


def export_report():
    """导出严格脱敏的诊断与运行日志报告（不含密码、原始学号或面板密钥）。"""
    snap = snapshot()
    user = str(config.get("user") or "")
    masked_user = (user[:3] + "****" + user[-2:]) if len(user) > 5 else ("***" if user else "")
    return dict(
        exported_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        version=updates.VERSION,
        platform="Windows",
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
        self.reply(language.panel(PAGE.read_bytes()))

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
            self.server.shutdown()
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 8192:
                return self.reply({}, 400)
            form = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/language":
                with lock:
                    language.select(form.get("language"))
                    if tray:
                        tray.update(state["message"])
                return self.reply({})
            if self.path == "/https":
                ssid, alias, _ = campus.wifi()
                names = config.get("names", [])
                if not ssid or (names and ssid not in names):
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
                updates.check()
                return self.reply(updates.info.copy())
            if self.path == "/install":
                try:
                    updates.install()
                except (OSError, subprocess.SubprocessError, KeyError, TypeError):
                    raise ValueError("更新失败，请检查仓库权限、网络或程序目录写入权限")
                self.reply({})
                stop_event.set()
                wake.set()
                self.server.shutdown()
                return
            if self.path == "/scan":
                rows = diagnostics.scan()
                last_scan.clear()
                last_scan.update(rows)
                return self.reply(rows)
            if self.path == "/speed-audit":
                return self.reply(speed_optimizer.audit_windows())
            if self.path == "/speed-apply":
                if not fix_lock.acquire(blocking=False):
                    return self.reply({"error": "已有修复任务在运行，请稍候。"}, 409)
                try:
                    msg = speed_optimizer.apply_windows(str(form.get("mode", "")), str(form.get("preset", "")))
                    wake.set()
                    return self.reply({"message": msg, "audit": speed_optimizer.audit_windows()})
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
                    net = _check_internet()
                    wake.set()
                    return self.reply({"rows": rows, "message": message, "online": net["ok"], "detail": net["detail"]})
                finally:
                    fix_lock.release()
            with lock:
                if self.path == "/save":
                    save(form)
                elif self.path == "/forget":
                    startup(False)
                    CONFIG.unlink(missing_ok=True)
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
    global config, history, tray, transient_errors
    stop_event.clear()
    transient_errors = 0
    HOME.mkdir(exist_ok=True)
    link = HOME / "panel.txt"
    background = "--background" in sys.argv
    mutex = win32event.CreateMutex(None, False, "Local\\" + APP)
    if win32api.GetLastError() == 183:
        if not background and link.exists():
            webbrowser.open(link.read_text())
        return
    if CONFIG.exists():
        try:
            config = json.loads(win32crypt.CryptUnprotectData(CONFIG.read_bytes(), None, None, None, 1)[1])
            _load_auth_pause(config)
        except Exception:
            note("无法读取本机配置，请重新保存账号")
    with ThreadingHTTPServer(("127.0.0.1", 0), Panel) as server:
        server.address = "127.0.0.1:" + str(server.server_port)
        url = "http://" + server.address + "/#" + key
        link.write_text(url)
        history = monitoring.History(HOME / "outages.json")

        def reconnect():
            state["action"] = "repair"
            wake.set()

        def toggle_auto():
            with lock:
                if not config.get("names"):
                    webbrowser.open(url)
                    return
                config["auto"] = not bool(config.get("auto"))
                try:
                    HOME.mkdir(exist_ok=True)
                    blob = win32crypt.CryptProtectData(json.dumps(config).encode(), APP, None, None, None, 1)
                    temp = CONFIG.with_suffix(".tmp")
                    temp.write_bytes(blob)
                    temp.replace(CONFIG)
                except Exception:
                    pass
                note("已开启自动重连" if config["auto"] else "已暂停自动重连")
                wake.set()

        def on_widget_toggle(visible):
            with lock:
                if not config:
                    return
                config["widget"] = bool(visible)
                try:
                    HOME.mkdir(exist_ok=True)
                    blob = win32crypt.CryptProtectData(json.dumps(config).encode(), APP, None, None, None, 1)
                    temp = CONFIG.with_suffix(".tmp")
                    temp.write_bytes(blob)
                    temp.replace(CONFIG)
                except Exception:
                    pass

        def on_widget_mode(mode):
            with lock:
                if not config:
                    return
                config["widget_mode"] = str(mode)
                try:
                    HOME.mkdir(exist_ok=True)
                    blob = win32crypt.CryptProtectData(json.dumps(config).encode(), APP, None, None, None, 1)
                    temp = CONFIG.with_suffix(".tmp")
                    temp.write_bytes(blob)
                    temp.replace(CONFIG)
                except Exception:
                    pass

        def shutdown():
            stop_event.set()
            wake.set()
            server.shutdown()

        tray = Tray(
            lambda: webbrowser.open(url),
            reconnect,
            power,
            shutdown,
            language.translate,
            status_provider=snapshot,
            toggle_auto=toggle_auto,
            open_speed=lambda: webbrowser.open(url),
            widget_enabled=config.get("widget", True),
            on_widget_toggle=on_widget_toggle,
            widget_mode=config.get("widget_mode", "smart"),
            on_widget_mode=on_widget_mode,
        )
        tray.start()
        threading.Thread(target=monitoring.sample, args=(state, stop_event), daemon=True).start()
        threading.Thread(target=monitor, daemon=True).start()
        if not background:
            webbrowser.open(url)
        try:
            server.serve_forever()
        finally:
            stop_event.set()
            wake.set()
            tray.close()
            history.finish(int(time.time()), "停止监测")
            link.unlink(missing_ok=True)
            mutex.Close()


if __name__ == "__main__":
    if "--finish-update" in sys.argv:
        updates.finish()
    else:
        main()
