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
        release = json.dumps(dict(tag_name="v1.2.0", assets=[asset])).encode()
        with TemporaryDirectory() as folder, patch.object(updates.sys, "frozen", True, create=True), \
                patch.object(updates, "info", dict(available=True, latest="1.2.0")):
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


if __name__ == "__main__":
    unittest.main()
