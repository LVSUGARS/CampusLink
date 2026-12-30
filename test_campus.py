import hashlib
import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import app
import campus
import diagnostics
import monitoring
import updates


class CampusTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(names=["NTY", "Dorm"], carrier="联通", user="test",
                        password="test +#&@密码", auto=True, allow_http=True)
        self.off = dict(result=0, v46ip="172.20.1.5", ss4="000000000000")
        self.net = ("Dorm", "WLAN", "97%")
        self.enterContext(patch.object(app, "config", self.cfg))
        self.enterContext(patch.object(app, "state", dict(app.state, events=[], attempts=0)))
        self.wifi = self.enterContext(patch.object(campus, "wifi", return_value=self.net))
        self.enterContext(patch.object(campus, "online", return_value=True))
        self.enterContext(patch.object(app.time, "sleep"))
        self.request = self.enterContext(patch.object(campus, "request"))
        self.tls = self.enterContext(patch.object(campus, "secure_status", return_value=(None, "HTTPS 证书校验失败")))

    def test_request_matches_portal(self):
        for ip, name in [("172.20.1.5", "test@unicom"), ("10.1.1.5", "test")]:
            self.request.side_effect = ["name:'nanjingtiedao'", ' dr1003({"result":1}) ']
            self.assertTrue(campus.login("Dorm", "WLAN", dict(self.off, v46ip=ip), self.cfg))
            alias, path, port = self.request.call_args.args
            params = parse_qs(urlsplit(path).query)
            self.assertEqual((alias, port, params["user_account"]), ("WLAN", 801, [name]))
            self.assertEqual(params["user_password"], [self.cfg["password"]])
            self.assertEqual(params["wlan_user_ip"], [ip])

    def test_fallback_page_and_mobile_carrier(self):
        self.cfg["carrier"] = "移动"
        self.request.side_effect = ["var ss5='172.22.1.7';", "nanjingtiedao", 'dr1003({"result":"ok"})']
        self.assertTrue(campus.login("Dorm", "WLAN", {"result": 0}, self.cfg))
        self.assertIn("test%40cmcc", self.request.call_args.args[1])

    def test_wifi_changed_before_submission(self):
        self.wifi.return_value = ("Other", "WLAN", "80%")
        self.request.return_value = "nanjingtiedao"
        with self.assertRaises(OSError):
            campus.login("Dorm", "WLAN", self.off, self.cfg)
        self.request.assert_called_once_with("WLAN", "/a41.js", 80)

    def test_unknown_portal(self):
        self.request.return_value = "<html>login</html>"
        app.probe("auto")
        self.assertEqual(app.state["portal"], "无法确认")
        self.assertEqual(self.request.call_count, 1)

    def test_other_network(self):
        self.wifi.return_value = ("Other", "WLAN", "97%")
        app.probe("repair")
        self.request.assert_not_called()

    def test_auto_recover(self):
        with patch.object(campus, "status", side_effect=[self.off, {"result": 1}]), \
                patch.object(campus, "login", return_value=True) as login:
            app.probe("auto")
            login.assert_called_once()
            self.assertEqual(app.state["portal"], "已认证")
            self.assertNotIn("password", app.snapshot()["settings"])

    def test_wifi_only_never_submits_credentials(self):
        self.cfg.update(user="", password="")
        with patch.object(campus, "status", return_value=self.off), patch.object(campus, "login") as login:
            app.probe("auto")
            app.probe("repair")
            login.assert_not_called()
            self.assertEqual(app.state["attempts"], 0)
            self.assertIn("学号", app.state["message"])

    def test_cleartext_requires_consent(self):
        self.cfg.pop("allow_http")
        with self.assertRaisesRegex(campus.LoginError, "未发送密码"):
            campus.login("Dorm", "WLAN", self.off, self.cfg)
        self.request.assert_not_called()

    def test_valid_https_is_preferred(self):
        self.tls.return_value = (self.off, "HTTPS 校验通过")
        self.request.side_effect = ["nanjingtiedao", 'dr1003({"result":1})']
        self.assertTrue(campus.login("Dorm", "WLAN", self.off, self.cfg))
        self.assertEqual([call.args[2] for call in self.request.call_args_list], [443, 443])

    def test_failure_never_echoes_server_content(self):
        for raw, label in [("密码错误", "学号"), ("欠费", "欠费"), ("在线设备数", "上限"), ("unknown", "未提供")]:
            msg = campus.rejection({"msg": raw + " private-account"})
            self.assertIn(label, msg)
            self.assertNotIn("private-account", msg)

    def test_stop_on_rejection(self):
        with patch.object(campus, "status", return_value=self.off), \
                patch.object(campus, "login", return_value=False) as login:
            app.probe("auto")
            app.probe("auto")
            login.assert_called_once()
            app.probe("repair")
            self.assertEqual(login.call_count, 2)

    def test_check_only_and_already_online(self):
        with patch.object(campus, "status", side_effect=[self.off, {"result": 1}]), \
                patch.object(campus, "login") as login:
            app.probe("check")
            app.probe("auto")
            login.assert_not_called()

    def test_wifi_reconnect(self):
        self.wifi.side_effect = [("", "WLAN", ""), self.net]
        with patch.object(campus, "reconnect", return_value=True) as reconnect, \
                patch.object(campus, "status", return_value={"result": 1}):
            app.probe("auto")
            reconnect.assert_called_once_with(self.cfg["names"])
            self.assertEqual(app.state["ssid"], "Dorm")


class WindowsTests(unittest.TestCase):
    def test_auto_repair_batches_and_rechecks(self):
        before = dict(hardware=dict(level="ok"), dhcp=dict(level="warn", action="dhcp"),
                      address=dict(level="warn", action="renew", index=21),
                      dns=dict(level="warn", action="flush"), proxy=dict(level="warn", action="proxy"))
        after = {**before, "dhcp": dict(level="ok"), "address": dict(level="ok")}
        with patch.object(diagnostics, "scan", side_effect=[before, after]), \
                patch.object(diagnostics, "elevated", return_value="Windows 未能完成操作") as run:
            rows, message = diagnostics.auto_repair()
            run.assert_called_once()
            script = run.call_args.args[1]
            for part in ("Start-Service Dhcp", "InterfaceIndex=21", "RenewDHCPLease", "Clear-DnsClientCache"):
                self.assertIn(part, script)
            self.assertNotIn("proxy", script)
            self.assertEqual(rows, after)
            self.assertIn("2 项恢复正常", message)
            self.assertIn("未能完成", message)

    def test_auto_repair_skips_manual_actions_and_healthy_checks(self):
        rows = dict(hardware=dict(level="ok"), address=dict(level="ok", action="renew"),
                    hosts=dict(level="info", action="hosts"), lsp=dict(level="warn", action="winsock"),
                    proxy=dict(level="warn", action="proxy"))
        with patch.object(diagnostics, "scan", return_value=rows), \
                patch.object(diagnostics, "elevated") as run:
            self.assertEqual(diagnostics.auto_repair()[0], rows)
            run.assert_not_called()

    def test_auto_repair_cancelled(self):
        rows = dict(dns=dict(level="warn", action="dns"))
        with patch.object(diagnostics, "scan", return_value=rows), \
                patch.object(diagnostics, "elevated", return_value="已取消管理员授权") as run:
            self.assertEqual(diagnostics.auto_repair(), (rows, "已取消管理员授权"))
            self.assertIn("Start-Service Dnscache", run.call_args.args[1])

    def test_background_repairs_are_scoped_and_never_elevated(self):
        rows = dict(hardware=dict(level="ok"), dhcp=dict(level="warn", action="dhcp"),
                    address=dict(level="warn", action="renew", index=7),
                    dns=dict(level="warn", action="flush"))
        with patch.object(diagnostics, "scan", return_value=rows), \
                patch.object(diagnostics, "adapters", return_value=[dict(name="WLAN", state="Up", gateway="", index=7)]), \
                patch.object(diagnostics, "elevated") as admin, patch.object(diagnostics, "run") as run:
            diagnostics.auto_repair("Elsewhere")
            run.assert_not_called()
            diagnostics.auto_repair("WLAN")
            admin.assert_not_called()
            self.assertIn("Clear-DnsClientCache", run.call_args.args[-1])
            self.assertIn("RenewDHCPLease", run.call_args.args[-1])
            self.assertNotIn("Start-Service", run.call_args.args[-1])

    def test_read_only_scan(self):
        with patch.object(diagnostics, "adapters", return_value=[]), \
                patch.object(diagnostics, "winsock", return_value=("ok", "")), \
                patch.object(diagnostics, "inspect_hosts", return_value=("info", "")), \
                patch.object(diagnostics.psutil, "win_service_get") as service, \
                patch.object(diagnostics, "elevated") as elevated:
            service.return_value.status.return_value = "stopped"
            rows = diagnostics.scan()
            self.assertEqual(len(rows), 8)
            for name in ("hardware", "dhcp", "dns"):
                self.assertEqual(rows[name]["level"], "warn")
            elevated.assert_not_called()

    def test_system_actions_are_limited(self):
        with patch.object(diagnostics, "elevated", return_value="操作完成") as elevated:
            for name, args in [("dhcp", "start Dhcp"), ("dns", "start Dnscache"),
                               ("flush", "/flushdns"), ("winsock", "winsock reset")]:
                diagnostics.repair(name, None)
                self.assertEqual(elevated.call_args.args[1], args)
            with self.assertRaises(ValueError):
                diagnostics.repair("unknown", None)
            self.assertEqual(elevated.call_count, 4)

    def test_renew_excludes_static_ips(self):
        device = dict(index=5, state="Up", dhcp=False, gateway="10.0.0.1")
        with patch.object(diagnostics, "adapters", return_value=[device]), \
                patch.object(diagnostics, "elevated") as elevated:
            diagnostics.repair("renew", None)
            elevated.assert_not_called()
            device["dhcp"] = True
            diagnostics.repair("renew", None)
            self.assertIn("InterfaceIndex=5", elevated.call_args.args[1])

    def test_startup(self):
        with patch.object(app.winreg, "CreateKey"), patch.object(app.winreg, "SetValueEx") as write, \
                patch.object(app.winreg, "DeleteValue") as delete:
            app.startup(True)
            self.assertTrue(write.call_args.args[-1].endswith("--background"))
            app.startup(False)
            delete.assert_called_once()

    def test_startup_checks_actual_command(self):
        with patch.object(app.winreg, "OpenKey"), patch.object(app.winreg, "QueryValueEx") as read:
            read.return_value = (app.startup_command(), 1)
            self.assertTrue(app.startup_registered())
            read.return_value = ("old.exe --background", 1)
            self.assertFalse(app.startup_registered())
            read.side_effect = FileNotFoundError
            self.assertFalse(app.startup_registered())

    def test_background_starts_monitor_without_opening_browser(self):
        with TemporaryDirectory() as folder, patch.object(app, "HOME", Path(folder)), \
                patch.object(app, "CONFIG", Path(folder) / "settings.bin"), \
                patch.object(app.sys, "argv", ["CampusLink.exe", "--background"]), \
                patch.object(app.win32event, "CreateMutex"), patch.object(app.win32api, "GetLastError", return_value=0), \
                patch.object(app.webbrowser, "open") as browser, patch.object(app, "ThreadingHTTPServer"), \
                patch.object(app, "Tray"), patch.object(app, "history", None), patch.object(app, "tray", None), \
                patch.object(app.threading, "Thread") as worker:
            app.main()
            browser.assert_not_called()
            worker.assert_any_call(target=app.monitor, daemon=True)
            self.assertEqual(worker.return_value.start.call_count, 2)


class MonitoringTests(unittest.TestCase):
    def test_history_coalesces_failures_and_omits_personal_data(self):
        now = int(time.time())
        with TemporaryDirectory() as folder:
            path = Path(folder) / "outages.json"
            history = monitoring.History(path)
            state = dict(ssid="private-name", portal="已认证", internet="检测失败")
            names = [state["ssid"]]
            history.update(state, names, now)
            history.update(state, names, now+30)
            self.assertEqual(history.summary(now+31)["count"], 1)
            state["internet"] = "可访问"
            history.update(state, names, now+40)
            saved = monitoring.History(path).summary(now+60)
            self.assertEqual((saved["recovered"], saved["seconds"]), (1, 40))
            self.assertNotIn(state["ssid"], path.read_text())

    def test_resume_wakes_monitor(self):
        with patch.object(app, "history"), patch.object(app, "wake") as event:
            app.power("sleep")
            app.power("resume")
            event.set.assert_called_once()
            self.assertFalse(app.sleeping)

    def test_alert_once_and_repair_cooldown(self):
        state = dict(ssid="NTY", alias="WLAN", internet="检测失败", portal="已认证", message="离线")
        with patch.object(app, "state", state), patch.object(app, "history"), \
                patch.object(app, "config", dict(auto=True, names=["NTY"])), \
                patch.object(app, "tray") as tray, patch.object(app, "probe"), patch.object(app, "note"), \
                patch.object(app, "last_repair", 0), patch.object(app, "failures", 0), \
                patch.object(app, "notified", False), patch.object(campus, "wifi", return_value=("NTY", "WLAN", "")), \
                patch.object(diagnostics, "auto_repair", return_value=({}, "已检查")) as repair:
            for _ in range(4):
                app.after_probe("auto")
            repair.assert_called_once_with("WLAN")
            self.assertEqual([c.args[1] for c in tray.update.call_args_list], ["", "", "离线", ""])


class UpdateTests(unittest.TestCase):
    def test_upgrade_checks_hash_and_preserves_previous(self):
        asset = dict(name="CampusLink.exe", id=42, state="uploaded", size=5,
                     digest="sha256:"+hashlib.sha256(b"MZnew").hexdigest())
        release = json.dumps(dict(tag_name="v9.9.0", assets=[asset])).encode()
        with TemporaryDirectory() as folder, patch.object(updates.sys, "frozen", True, create=True), \
                patch.object(updates, "info", dict(available=True, latest="9.9.0")):
            exe = Path(folder) / "CampusLink.exe"
            exe.write_bytes(b"MZold")
            with patch.object(updates.sys, "executable", str(exe)), \
                    patch.object(updates, "fetch", side_effect=[release, b"MZbad", release, b"MZnew"]):
                with self.assertRaisesRegex(ValueError, "校验失败"):
                    updates.install()
                self.assertEqual(exe.read_bytes(), b"MZold")
                with patch.object(updates.subprocess, "Popen") as launch:
                    updates.install()
                    self.assertEqual(launch.call_args.args[0][1], "--finish-update")
                    with patch.object(updates.sys, "executable", launch.call_args.args[0][0]):
                        updates.finish()
                self.assertEqual(exe.read_bytes(), b"MZnew")
                self.assertEqual(exe.with_suffix(".exe.previous").read_bytes(), b"MZold")

    def test_no_downgrade(self):
        with patch.object(updates, "fetch", return_value=b'{"tag_name":"v0.9.9"}'):
            self.assertIsNone(updates.release()[1])


class V11StabilityTests(unittest.TestCase):
    def test_healthy_primary_probe_skips_fallbacks(self):
        with patch.object(campus, "probe_endpoint", return_value=dict(state="ok", code=200, portal_redirect=False, detail="访问正常")) as pe:
            res = campus.check_internet()
            self.assertTrue(res["ok"])
            self.assertFalse(res["degraded"])
            self.assertEqual(pe.call_count, 1)

    def test_single_probe_failure_uses_fallback_without_false_offline(self):
        cfg = dict(names=["NTY"], carrier="联通", user="u1", password="p1", auto=True, allow_http=True, heal=True)
        st = dict(app.state, events=[], attempts=0, failure="")
        side = [
            dict(state="error", code=None, portal_redirect=False, detail="超时"),
            dict(state="ok", code=204, portal_redirect=False, detail="访问正常"),
        ]
        with patch.object(campus, "probe_endpoint", side_effect=side), \
                patch.object(campus, "wifi", return_value=("NTY", "WLAN", "90%")), \
                patch.object(campus, "status", return_value={"result": 1}), \
                patch.object(campus, "detect_route", return_value=dict(mode="direct", vpn=False, vpn_names=[], proxy=False, proxy_reachable=None, detail="系统直连")), \
                patch.object(campus, "login") as login, \
                patch.object(diagnostics, "auto_repair") as repair, \
                patch.object(app, "config", cfg), patch.object(app, "state", st), \
                patch.object(app, "history", None), patch.object(app, "tray", None):
            app.probe("auto")
            self.assertEqual(st["internet"], "可访问")
            self.assertTrue(st["probes"]["degraded"])
            login.assert_not_called()
            repair.assert_not_called()

    def test_captive_redirect_distinguished_from_online(self):
        side = [
            dict(state="redirect", code=302, portal_redirect=True, detail="重定向至认证页"),
            dict(state="redirect", code=302, portal_redirect=True, detail="重定向至认证页"),
            dict(state="redirect", code=302, portal_redirect=True, detail="重定向至认证页"),
        ]
        with patch.object(campus, "probe_endpoint", side_effect=side):
            res = campus.check_internet()
            self.assertFalse(res["ok"])
            self.assertEqual(res["state"], "redirect")
            self.assertTrue(res["redirect"])

    def test_vpn_coexistence_and_no_background_repair_on_vpn(self):
        cfg = dict(names=["NTY"], carrier="联通", user="u1", password="p1", auto=True, heal=True)
        vpn_route = dict(mode="vpn", vpn=True, vpn_names=["WireGuard"], proxy=False, proxy_reachable=None, detail="VPN 隧道已开启")
        st = dict(app.state, events=[], attempts=0, failure="")
        with patch.object(campus, "wifi", return_value=("NTY", "WLAN", "90%")), \
                patch.object(campus, "status", return_value={"result": 1}), \
                patch.object(campus, "detect_route", return_value=vpn_route), \
                patch.object(campus, "check_internet", return_value=dict(ok=True, state="ok", used="msft", degraded=False, redirect=False, results=[], detail="ok")), \
                patch.object(app, "config", cfg), patch.object(app, "state", st), \
                patch.object(app, "history", None):
            app.probe("auto")
            self.assertEqual(st["portal"], "已认证")
            self.assertEqual(st["internet"], "可访问")
            self.assertIn("VPN", st["message"])

        # VPN 外网异常时不触发后台物理网卡修复
        st_bad = dict(app.state, ssid="NTY", alias="WLAN", portal="已认证", internet="检测失败", route=vpn_route, message="vpn fail")
        with patch.object(app, "state", st_bad), patch.object(app, "config", cfg), \
                patch.object(app, "history"), patch.object(app, "tray"), \
                patch.object(app, "failures", 2), patch.object(app, "last_repair", 0), \
                patch.object(diagnostics, "auto_repair") as repair:
            app.after_probe("auto")
            repair.assert_not_called()

    def test_indeterminate_fault_never_blames_without_evidence(self):
        cfg = dict(names=["NTY"], carrier="联通", user="u1", password="p1", auto=True)
        st = dict(app.state, events=[], attempts=0, failure="")
        with patch.object(campus, "wifi", return_value=("NTY", "WLAN", "85%")), \
                patch.object(campus, "status", side_effect=OSError("timeout")), \
                patch.object(campus, "detect_route", return_value=dict(mode="direct", vpn=False, vpn_names=[], proxy=False, proxy_reachable=None, detail="系统直连")), \
                patch.object(campus, "check_dns", return_value=dict(ok=True, ms=12, detail="ok")), \
                patch.object(campus, "check_internet", return_value=dict(ok=False, state="failed", used="", degraded=False, redirect=False, results=[], detail="失败")), \
                patch.object(app, "config", cfg), patch.object(app, "state", st), \
                patch.object(app, "history", None):
            app.probe("auto")
            self.assertEqual(st["internet"], "无法判断")
            self.assertIn("暂时无法判断", st["message"])
            for banned in ("欠费", "运营商", "学校服务器"):
                self.assertNotIn(banned, st["message"])

    def test_ping_blocked_while_http_online_marks_probe_limited(self):
        st = dict(ssid="NTY", internet="可访问")
        stop = app.threading.Event()
        calls = 0

        def fake_ping():
            nonlocal calls
            calls += 1
            if calls >= 2:
                stop.set()
            return None

        with patch.object(monitoring, "ping", side_effect=fake_ping), \
                patch.object(stop, "wait", side_effect=lambda _: stop.is_set()):
            monitoring.sample(st, stop)
        self.assertTrue(st["quality"]["limited"])
        self.assertEqual(st["internet"], "可访问")

    def test_login_test_already_online_and_guarded_submission(self):
        form = dict(user="24001", password="secret", carrier="联通", dorm="Dorm", school=True, allow_http=False)
        with patch.object(campus, "wifi", return_value=("NTY", "WLAN", "90%")), \
                patch.object(campus, "status", return_value={"result": 1}), \
                patch.object(campus, "login") as login:
            res = app.test_login(form)
            self.assertEqual(res["status"], "already_online")
            self.assertIn("尚未验证新密码", res["message"])
            login.assert_not_called()

        # 未认证且 HTTPS 校验失败，未授权 HTTP 时绝不发送密码
        with patch.object(campus, "wifi", return_value=("NTY", "WLAN", "90%")), \
                patch.object(campus, "status", return_value={"result": 0}), \
                patch.object(campus, "secure_status", return_value=(None, "HTTPS 证书校验失败")), \
                patch.object(campus, "login") as login:
            res = app.test_login(form)
            self.assertEqual(res["status"], "https_blocked")
            self.assertIn("未发送密码", res["message"])
            login.assert_not_called()

        # 明确授权 HTTP 后仅提交一次并复查认证与外网
        form_http = dict(form, allow_http=True)
        with patch.object(campus, "wifi", return_value=("NTY", "WLAN", "90%")), \
                patch.object(campus, "status", side_effect=[{"result": 0}, {"result": 1}]), \
                patch.object(campus, "secure_status", return_value=(None, "HTTPS 证书校验失败")), \
                patch.object(campus, "login", return_value=True) as login, \
                patch.object(campus, "online", return_value=True), \
                patch.object(app.time, "sleep"):
            res = app.test_login(form_http)
            self.assertTrue(res["ok"])
            self.assertEqual(res["status"], "success")
            login.assert_called_once()

    def test_login_test_wifi_only_and_wrong_wifi(self):
        form_wifi_only = dict(user="", password="", carrier="校园网", dorm="", school=True, allow_http=False)
        with patch.object(campus, "wifi", return_value=("NTY", "WLAN", "92%")), \
                patch.object(campus, "login") as login:
            res = app.test_login(form_wifi_only)
            self.assertTrue(res["ok"])
            self.assertEqual(res["status"], "wifi_only_ok")
            login.assert_not_called()

        form = dict(user="24001", password="secret", carrier="联通", dorm="Dorm", school=True, allow_http=True)
        with patch.object(campus, "wifi", return_value=("PhoneHotspot", "WLAN", "92%")), \
                patch.object(campus, "login") as login:
            res = app.test_login(form)
            self.assertFalse(res["ok"])
            self.assertEqual(res["status"], "wrong_wifi")
            login.assert_not_called()

    def test_rejection_persists_across_restart_without_plaintext(self):
        cfg = dict(names=["NTY"], carrier="联通", user="24001", password="wrong-password", auto=True, allow_http=True)
        st = dict(app.state, events=[], attempts=0, failure="")
        with TemporaryDirectory() as folder, patch.object(app, "HOME", Path(folder)), \
                patch.object(app, "config", cfg), patch.object(app, "state", st), \
                patch.object(app, "history", None), \
                patch.object(campus, "wifi", return_value=("NTY", "WLAN", "90%")), \
                patch.object(campus, "status", return_value={"result": 0}), \
                patch.object(campus, "login", side_effect=campus.LoginError("学号或密码不正确")), \
                patch.object(campus, "online", return_value=False):
            app.probe("auto")
            self.assertEqual(st["attempts"], 3)
            pause_file = Path(folder) / "auth_pause.json"
            self.assertTrue(pause_file.exists())
            raw = pause_file.read_text(encoding="utf-8")
            self.assertNotIn("wrong-password", raw)
            self.assertNotIn("24001", raw)

            # 模拟重启后重新加载：相同凭据应保持暂停，不重复提交
            st.update(attempts=0, failure="")
            self.assertTrue(app._load_auth_pause(cfg))
            self.assertEqual(st["attempts"], 3)

            # 更换密码后不再命中旧暂停记录
            st.update(attempts=0, failure="")
            self.assertFalse(app._load_auth_pause(dict(cfg, password="new-password")))
            self.assertEqual(st["attempts"], 0)

    def test_transient_backoff_cap_and_resume_reset(self):
        with patch.object(app, "transient_errors", 0):
            self.assertEqual(app._backoff_interval(), 30)
        with patch.object(app, "transient_errors", 2):
            self.assertEqual(app._backoff_interval(), 120)
        with patch.object(app, "transient_errors", 10):
            self.assertEqual(app._backoff_interval(), 300)
        with patch.object(app, "transient_errors", 4), patch.object(app, "history"), patch.object(app, "wake"):
            app.power("resume")
            self.assertEqual(app.transient_errors, 0)

    def test_hosts_backup_list_and_restore_validation(self):
        with TemporaryDirectory() as folder:
            home = Path(folder)
            (home / "hosts-20261228-101010.bak").write_text("old", encoding="utf-8")
            (home / "hosts-20261229-203000.bak").write_text("new", encoding="utf-8")
            (home / "random.txt").write_text("ignore", encoding="utf-8")
            items = diagnostics.list_backups(home)
            self.assertEqual([i["name"] for i in items], ["hosts-20261229-203000.bak", "hosts-20261228-101010.bak"])
            with self.assertRaises(ValueError):
                diagnostics.restore_hosts(home, "..\\evil.bak")
            with patch.object(diagnostics, "elevated", return_value="操作完成，请重新检查") as elev:
                msg = diagnostics.restore_hosts(home, "hosts-20261229-203000.bak")
                self.assertIn("已从备份", msg)
                self.assertIn("hosts-20261229-203000.bak", elev.call_args.args[1])

    def test_tray_recovers_after_error_and_stops_cleanly(self):
        from tray import Tray
        t = Tray(lambda: None, lambda: None, lambda _: None, lambda: None)
        calls = 0

        def fake_once():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError("transient explorer crash")
            t.stopping = True

        with patch.object(t, "_run_once", side_effect=fake_once), patch("tray.time.sleep"):
            t.run()
        self.assertEqual(calls, 2)


class ProMultiCampusAndWifiTests(unittest.TestCase):
    def test_parse_multiple_dorm_wifis_and_deduplicate(self):
        import campus_profiles

        names = campus_profiles.parse_wifi_names(
            raw_dorms=["Dorm-5G", "Dorm-2.4G"],
            include_default=True,
            default_ssid="NTY",
            legacy_dorm="Dorm-5G、Lab-WiFi, Dorm-3F",
        )
        self.assertEqual(names, ["NTY", "Dorm-5G", "Dorm-2.4G", "Lab-WiFi", "Dorm-3F"])

    def test_reconnect_prefers_strongest_visible_trusted_wifi(self):
        scan_out = """
SSID 1 : Dorm-2.4G
    BSSID 1 : aa:bb:cc:dd:ee:01
        Signal : 42%
SSID 2 : Dorm-5G
    BSSID 1 : aa:bb:cc:dd:ee:02
        Signal : 91%
SSID 3 : Stranger-WiFi
    BSSID 1 : aa:bb:cc:dd:ee:03
        Signal : 99%
"""
        calls = []

        def fake_wlan(*args):
            calls.append(args)
            if args[:2] == ("show", "networks"):
                return scan_out
            return ""

        with patch.object(campus, "wlan", side_effect=fake_wlan), \
                patch.object(campus, "wifi", side_effect=[("", "WLAN", ""), ("Dorm-5G", "WLAN", "91%")]), \
                patch("campus.time.sleep"):
            self.assertTrue(campus.reconnect(["Dorm-2.4G", "Dorm-5G"]))
        connect_calls = [c for c in calls if c and c[0] == "connect"]
        self.assertEqual(connect_calls[0], ("connect", "name=Dorm-5G"))

    def test_multi_campus_portal_validation_blocks_public_ssrf(self):
        import campus_profiles

        self.assertEqual(campus_profiles.validate_portal_host("10.0.0.55"), "10.0.0.55")
        self.assertEqual(campus_profiles.validate_portal_host("portal.njts.edu.cn"), "portal.njts.edu.cn")
        with self.assertRaises(ValueError):
            campus_profiles.validate_portal_host("8.8.8.8")
        with self.assertRaises(ValueError):
            campus_profiles.validate_portal_host("evil.example.com")
        with self.assertRaises(ValueError):
            campus_profiles.validate_portal_host("http://192.168.138.198/test")

    def test_custom_campus_profile_login_uses_custom_host_and_suffix(self):
        cfg = {
            "user": "2024888",
            "password": "pw",
            "carrier": "电信",
            "names": ["Campus-B"],
            "campus_id": "custom-drcom",
            "portal_host": "10.10.0.1",
            "custom_suffix": "@ctcc",
            "allow_http": True,
        }
        with patch.object(campus, "secure_status", return_value=(None, "HTTPS 不可用")), \
                patch.object(campus, "wifi", return_value=("Campus-B", "WLAN", "85%")), \
                patch.object(campus, "request", return_value='dr1003({"result":1})') as req:
            self.assertTrue(campus.login("Campus-B", "WLAN", {"result": 0, "v46ip": "10.10.1.9"}, cfg))
            self.assertEqual(req.call_args.kwargs.get("host"), "10.10.0.1")
            self.assertIn("2024888%40ctcc", req.call_args.args[1])

    def test_export_report_sanitizes_credentials(self):
        old_cfg = dict(app.config)
        try:
            app.config.clear()
            app.config.update(
                user="2024001234",
                password="SUPER_SECRET_PASSWORD",
                carrier="联通",
                names=["NTY", "Dorm-5G", "Dorm-2.4G"],
                campus_id="njts-pukou",
                allow_http=False,
            )
            with patch.object(app, "startup_registered", return_value=True):
                report = app.export_report()
            raw = json.dumps(report, ensure_ascii=False)
            self.assertNotIn("SUPER_SECRET_PASSWORD", raw)
            self.assertNotIn("2024001234", raw)
            self.assertEqual(report["account"]["masked_id"], "202****34")
            self.assertEqual(report["account"]["trusted_count"], 3)
        finally:
            app.config.clear()
            app.config.update(old_cfg)

    def test_speed_optimizer_parsers_and_dns_whitelist(self):
        import speed_optimizer

        wifi_5g = """
    SSID                   : NTY
    Radio type             : 802.11ax
    Channel                : 149
    Receive rate (Mbps)    : 866.7
    Transmit rate (Mbps)   : 866.7
    Signal                 : 92%
"""
        info_5g = speed_optimizer.parse_windows_wifi_link(wifi_5g)
        self.assertEqual(info_5g["band"], "5 GHz")
        self.assertEqual(info_5g["channel"], 149)
        self.assertEqual(info_5g["level"], "ok")

        wifi_24 = """
    SSID                   : Dorm-2.4G
    无线电类型             : 802.11n
    信道                   : 6
    接收速率(Mbps)         : 72.2
    传输速率(Mbps)         : 72.2
    信号                   : 70%
"""
        info_24 = speed_optimizer.parse_windows_wifi_link(wifi_24)
        self.assertEqual(info_24["band"], "2.4 GHz")
        self.assertEqual(info_24["level"], "warn")

        tcp_bad = """
Receive-Side Scaling State          : disabled
Receive Window Auto-Tuning Level    : disabled
ECN Capability                      : enabled
"""
        tcp = speed_optimizer.parse_windows_tcp_global(tcp_bad)
        self.assertFalse(tcp["optimal"])
        self.assertEqual(len(tcp["issues"]), 3)

        with patch.object(speed_optimizer, "probe_dns_server", side_effect=[25, 11, 18, None, 40]):
            ranked = speed_optimizer.benchmark_dns()
            self.assertEqual(ranked[0]["id"], "dnspod")
            self.assertEqual(ranked[0]["ms"], 11)
            self.assertIsNone(ranked[-1]["ms"])

        with self.assertRaises(ValueError):
            speed_optimizer.apply_windows("dns", "evil-injection")

    def test_tray_dynamic_icons_tooltip_and_widget_format(self):
        import tray

        for tone in ("ok", "vpn", "working", "warn", "danger"):
            hicon = tray._build_status_hicon(tone)
            self.assertTrue(hicon)
            tray.gui.DestroyIcon(hicon)

        snap = dict(
            ssid="NTY",
            signal="92%",
            portal="已认证",
            internet="可访问",
            busy=False,
            route=dict(vpn=False),
            quality=dict(latency=14, limited=False),
            message="校园网和互联网连接正常",
        )
        t_obj = tray.Tray(
            show=lambda: None,
            reconnect=lambda: None,
            power=lambda _: None,
            exit_app=lambda: None,
            status_provider=lambda: snap,
            widget_enabled=False,
        )
        t_obj._poll_live_info()
        self.assertEqual(t_obj.tone, "ok")
        tip = t_obj._tooltip_text()
        self.assertIn("CampusLink", tip)
        self.assertIn("NTY", tip)
        self.assertIn("14ms", tip)
        pill = t_obj._widget_line()
        self.assertIn("NTY", pill)
        self.assertIn("14ms", pill)

        for mode in tray.WIDGET_MODES:
            t_obj.widget_mode = mode
            top, bot = t_obj._band_lines()
            self.assertTrue(top)
        t_obj.widget_mode = "smart"

        snap["route"] = dict(vpn=True)
        t_obj._poll_live_info()
        self.assertEqual(t_obj.tone, "vpn")

        snap["busy"] = True
        t_obj._poll_live_info()
        self.assertEqual(t_obj.tone, "working")

        snap["busy"] = False
        snap["ssid"] = ""
        snap["internet"] = "检测失败"
        t_obj._poll_live_info()
        self.assertEqual(t_obj.tone, "danger")


