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
import diagnostics
import monitoring
import updates
from tray import Tray

HOME = Path(os.environ["LOCALAPPDATA"]) / "NJTSCampusLink"
CONFIG = HOME / "settings.bin"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP = "NJTSCampusLink"
PAGE = Path(__file__).with_name("index.html")
key = secrets.token_urlsafe(32)
lock = threading.Lock()
fix_lock = threading.Lock()
wake = threading.Event()
state = dict(ssid="", signal="", portal="检测中", internet="检测中", busy=False,
             events=[], checked="—", alias="", attempts=0, message="正在检查网络")
config = {}
history = None
tray = None
sleeping = False
failures = 0
last_repair = 0
notified = False


def note(text):
    if not state["events"] or state["events"][0][1] != text:
        state["events"] = [[time.strftime("%H:%M:%S"), text], *state["events"][:19]]
    state["message"] = text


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
    except FileNotFoundError:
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


def save(form):
    global config
    name = form["user"].strip()
    carrier = form["carrier"]
    dorm = form["dorm"].strip()
    names = (["NTY"] if form["school"] else []) + ([dorm] if dorm and dorm != "NTY" else [])
    password = form["password"] or (config.get("password") if name == config.get("user") else "")
    if not names or carrier not in campus.CARRIERS:
        raise ValueError("请选择运营商，并指定至少一个 Wi-Fi。")
    if bool(name) != bool(password) or "@" in name or (config.get("user") and not name):
        raise ValueError("请同时填写学号和密码，学号无需后缀。移除账号请使用“清除账号”。")
    data = dict(user=name, password=password, names=names, carrier=carrier,
                auto=bool(form["auto"]), startup=bool(form["startup"]),
                allow_http=bool(form.get("allow_http")), heal=bool(form.get("heal", True)),
                notify=bool(form.get("notify", True)), updates=bool(form.get("updates", True)))
    blob = win32crypt.CryptProtectData(json.dumps(data).encode(), APP, None, None, None, 1)
    temp = CONFIG.with_suffix(".tmp")
    temp.write_bytes(blob)
    startup(data["startup"])
    temp.replace(CONFIG)
    config = data
    state.update(attempts=0, failure="")
    note("设置已保存")
    wake.set()


def probe(action):
    manual = action == "repair"
    automate = action != "check" and config.get("auto", False)
    ssid, alias, signal = campus.wifi()
    if history and not ssid and history.tracking:
        history.update(dict(ssid=""), config.get("names", []), int(time.time()))
    if not ssid and config and (manual or automate):
        note("正在连接已保存的 Wi-Fi")
        if campus.reconnect(config["names"]):
            time.sleep(2)
            ssid, alias, signal = campus.wifi()
    state.update(ssid=ssid, alias=alias, signal=signal, portal="未检测", internet="未检测")
    if not ssid:
        note("Wi-Fi 未连接，请检查无线开关、系统位置权限和已保存的网络")
        return
    allowed = ssid in config.get("names", [])
    if allowed or (not config and action == "check"):
        try:
            data = campus.status(alias)
            if str(data["result"]) == "1":
                state.update(portal="已认证", attempts=0, failure="")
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
                    if str(campus.status(alias)["result"]) == "1":
                        state.update(portal="已认证", attempts=0)
                        note("校园网认证成功")
                    elif not accepted:
                        state["attempts"] = 3
        except campus.LoginError as error:
            state.update(attempts=3, failure=str(error))
        except (OSError, ValueError, http.client.HTTPException, EOFError):
            state["portal"] = "无法确认"
    elif not allowed:
        state["portal"] = "未配置" if not config else "范围外"
    ok = campus.online()
    state["internet"] = "可访问" if ok else "检测失败"
    if not config:
        note("请先设置校园网账号和允许自动连接的 Wi-Fi")
    elif not allowed:
        note("当前 Wi-Fi 不在列表中，已跳过自动登录")
    elif not config.get("user") and state["portal"] == "未认证":
        note("请填写学号和密码以启用网页认证")
    elif state["portal"] == "未认证":
        if state["attempts"] >= 3:
            note((state.get("failure") or "多次登录未成功，请核对账号和运营商") + "。已暂停重试")
        else:
            note("校园网尚未认证，请稍后重试或点击立即重连")
    elif state["portal"] == "无法确认":
        note("无法确认学校认证状态，请检查校内网络或 VPN")
    elif not ok:
        note("已认证，外网检测失败。请检查运营商服务、DNS 或 VPN")
    elif not config.get("user"):
        note("填写一次学号和密码，即可在认证失效后自动登录")
    else:
        note("网络正常，无需修复" if manual else "校园网和互联网连接正常")


def power(event):
    global sleeping
    sleeping = event == "sleep"
    if sleeping:
        if history:
            history.finish(int(time.time()), "进入睡眠")
    else:
        wake.set()


def after_probe(action):
    global failures, last_repair, notified
    names = config.get("names", [])
    history.update(state, names, int(time.time()))
    bad = state["internet"] == "检测失败" or state["portal"] == "未认证" or not state["ssid"]
    watched = state["ssid"] in names or (not state["ssid"] and history.tracking)
    if not watched or not bad:
        failures, notified = 0, False
    elif action != "check":
        failures += 1
    if (failures >= 2 and action == "auto" and config.get("auto") and config.get("heal", True)
            and state["portal"] != "未认证" and state["ssid"] and time.time()-last_repair >= 600
            and fix_lock.acquire(False)):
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
    if (watched and failures and not notified and config.get("auto") and config.get("notify", True)
            and (failures >= 3 or state.get("failure"))):
        alert = state["message"]
        notified = True
    tray.update(state["message"], alert)


def monitor():
    checked_updates = 0
    while True:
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
                if (state["internet"] == "可访问" and config.get("updates", True)
                        and time.time()-checked_updates >= 86400):
                    checked_updates = time.time()
                    threading.Thread(target=updates.check, daemon=True).start()
            except Exception as error:
                note("网络检测未完成，请重试（" + type(error).__name__ + "）")
            finally:
                state.update(busy=False, checked=time.strftime("%H:%M:%S"))
        wake.wait(30)


def snapshot():
    settings = {k: v for k, v in config.items() if k != "password"}
    settings["startup"] = startup_registered()
    io = psutil.net_io_counters(pernic=True).get(state["alias"])
    return dict(state, settings=settings, update=updates.info.copy(),
                history=history.summary(int(time.time())) if history else {},
                rx=io.bytes_recv if io else None,
                tx=io.bytes_sent if io else None)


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
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.headers.get("Host") != self.server.address or self.path != "/":
            return self.reply({}, 404)
        self.reply(PAGE.read_bytes())

    def do_POST(self):
        if (self.headers.get("Host") != self.server.address or
                self.headers.get("Origin") != "http://" + self.server.address or
                not secrets.compare_digest(self.headers.get("X-Panel-Key", ""), key)):
            return self.reply({}, 403)
        if self.path == "/status":
            return self.reply(snapshot())
        if self.path == "/exit":
            self.reply({})
            self.server.shutdown()
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 8192:
                return self.reply({}, 400)
            form = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/https":
                ssid, alias, _ = campus.wifi()
                if not ssid or ssid not in config.get("names", []):
                    raise ValueError("请先连接已保存的校园 Wi-Fi")
                return self.reply({"message": campus.secure_status(alias)[1]})
            if self.path == "/updates":
                updates.check()
                return self.reply(updates.info.copy())
            if self.path == "/install":
                try:
                    updates.install()
                except (OSError, subprocess.SubprocessError, KeyError, TypeError):
                    raise ValueError("更新失败，请检查仓库权限、网络或程序目录写入权限")
                self.reply({})
                self.server.shutdown()
                return
            if self.path == "/scan":
                return self.reply(diagnostics.scan())
            if self.path in ("/fix", "/auto-fix"):
                if not fix_lock.acquire(blocking=False):
                    return self.reply({"error": "已有修复任务在运行，请稍候。"}, 409)
                try:
                    if self.path == "/fix":
                        return self.reply({"message": diagnostics.repair(form["action"], HOME)})
                    rows, message = diagnostics.auto_repair()
                    online = campus.online()
                    wake.set()
                    return self.reply({"rows": rows, "message": message, "online": online})
                finally:
                    fix_lock.release()
            with lock:
                if self.path == "/save":
                    save(form)
                elif self.path == "/forget":
                    startup(False)
                    CONFIG.unlink(missing_ok=True)
                    config.clear()
                    state.update(attempts=0, events=[], failure="")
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
    global config, history, tray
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

        tray = Tray(lambda: webbrowser.open(url), reconnect, power, server.shutdown)
        tray.start()
        threading.Thread(target=monitoring.sample, args=(state,), daemon=True).start()
        threading.Thread(target=monitor, daemon=True).start()
        if not background:
            webbrowser.open(url)
        try:
            server.serve_forever()
        finally:
            tray.close()
            history.finish(int(time.time()), "停止监测")
            link.unlink(missing_ok=True)
            mutex.Close()


if __name__ == "__main__":
    if "--finish-update" in sys.argv:
        updates.finish()
    else:
        main()
