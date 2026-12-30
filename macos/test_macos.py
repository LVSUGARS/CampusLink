"""CampusLink macOS Beta 跨平台单元测试（可在 Windows 与 macOS CI 上运行）。"""
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch

from macos import campus_mac, diagnostics_mac, keychain


class MacWifiAndRouteTests(unittest.TestCase):
    def test_parse_ipconfig_summary_normal_and_redacted(self):
        sample = """
        <dictionary> {
          LinkStatusActive : TRUE
          RSSI : -55
          SSID : NTY
        }
        """
        active, ssid, rssi = campus_mac.parse_ipconfig_summary(sample)
        self.assertTrue(active)
        self.assertEqual(ssid, "NTY")
        self.assertEqual(rssi, -55)
        self.assertEqual(campus_mac.rssi_to_percent(rssi), "80%")

        redacted = """
        <dictionary> {
          LinkStatusActive : TRUE
          RSSI : -62
          SSID : <redacted>
        }
        """
        active2, ssid2, rssi2 = campus_mac.parse_ipconfig_summary(redacted)
        self.assertTrue(active2)
        self.assertEqual(ssid2, "<redacted>")
        self.assertEqual(campus_mac.rssi_to_percent(rssi2), "66%")

    def test_wifi_falls_back_to_networksetup_and_handles_redacted(self):
        with patch.object(campus_mac, "wifi_device", return_value="en0"):
            with patch.object(
                campus_mac,
                "_run_cmd",
                side_effect=[
                    (0, "LinkStatusActive : TRUE\nRSSI : -50\nSSID : <redacted>\n", ""),
                    (0, "Current Wi-Fi Network: NTY\n", ""),
                ],
            ):
                self.assertEqual(campus_mac.wifi(), ("NTY", "en0", "90%"))

            with patch.object(
                campus_mac,
                "_run_cmd",
                side_effect=[
                    (0, "LinkStatusActive : TRUE\nRSSI : -60\nSSID : <redacted>\n", ""),
                    (0, "Current Wi-Fi Network: <redacted>\n", ""),
                ],
            ):
                self.assertEqual(campus_mac.wifi(), ("WLAN（未授定位）", "en0", "70%"))

    def test_parse_scutil_proxy(self):
        out = """
        <dictionary> {
          HTTPEnable : 1
          HTTPPort : 7890
          HTTPProxy : 127.0.0.1
          ProxyAutoConfigEnable : 0
        }
        """
        px = campus_mac.parse_scutil_proxy(out)
        self.assertTrue(px["enabled"])
        self.assertEqual(px["host"], "127.0.0.1")
        self.assertEqual(px["port"], "7890")
        self.assertEqual(px["pac"], "")

    def test_cleartext_login_requires_explicit_consent(self):
        cfg = {"user": "2024001", "password": "secret", "carrier": "联通", "names": ["NTY"], "allow_http": False}
        with patch.object(campus_mac, "secure_status", return_value=(None, "HTTPS 证书校验失败")):
            with self.assertRaises(campus_mac.LoginError) as ctx:
                campus_mac.login("NTY", "en0", {"result": 0, "v46ip": "172.20.1.10"}, cfg)
            self.assertIn("未发送密码", str(ctx.exception))

    def test_redacted_ssid_checks_portal_fingerprint(self):
        cfg = {"names": ["NTY"]}
        with patch.object(campus_mac, "request", return_value="/* nanjingtiedao portal */"):
            self.assertTrue(campus_mac.is_trusted_network("WLAN（未授定位）", "en0", cfg))
        with patch.object(campus_mac, "request", return_value="/* coffee shop */"):
            self.assertFalse(campus_mac.is_trusted_network("WLAN（未授定位）", "en0", cfg))


class MacStorageAndLaunchAgentTests(unittest.TestCase):
    def test_launch_agent_plist_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            plist_path = Path(tmp) / "com.lvsugars.campuslink.plist"
            with patch("subprocess.run") as run_mock:
                keychain.set_startup(True, plist_path=plist_path)
                self.assertTrue(plist_path.exists())
                parsed = plistlib.loads(plist_path.read_bytes())
                self.assertEqual(parsed["Label"], keychain.LAUNCH_LABEL)
                self.assertTrue(parsed["RunAtLoad"])
                self.assertTrue(keychain.startup_registered(plist_path=plist_path))
                self.assertTrue(run_mock.called)

                keychain.set_startup(False, plist_path=plist_path)
                self.assertFalse(plist_path.exists())
                self.assertFalse(keychain.startup_registered(plist_path=plist_path))

    def test_settings_never_write_plaintext_password_to_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with patch.object(keychain, "save_password") as save_pw, patch.object(
                keychain, "load_password", return_value="s3cr3t"
            ):
                keychain.save_settings(home, {"user": "2024001", "password": "s3cr3t", "names": ["NTY"], "carrier": "联通"})
                save_pw.assert_called_once_with("s3cr3t")
                raw = (home / "settings.json").read_text(encoding="utf-8")
                self.assertNotIn("s3cr3t", raw)
                loaded = keychain.load_settings(home)
                self.assertEqual(loaded["password"], "s3cr3t")


class MacDiagnosticsTests(unittest.TestCase):
    def test_inspect_hosts_detects_probe_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            hosts = Path(tmp) / "hosts"
            hosts.write_text("127.0.0.1 localhost\n127.0.0.1 www.msftconnecttest.com\n", encoding="utf-8")
            lvl, _ = diagnostics_mac.inspect_hosts(hosts)
            self.assertEqual(lvl, "warn")

            hosts.write_text("127.0.0.1 localhost\n255.255.255.255 broadcasthost\n", encoding="utf-8")
            lvl2, _ = diagnostics_mac.inspect_hosts(hosts)
            self.assertEqual(lvl2, "ok")

    def test_scan_returns_all_eight_expected_keys(self):
        with patch.object(campus_mac, "wifi_device", return_value="en0"), patch.object(
            campus_mac, "wifi", return_value=("NTY", "en0", "85%")
        ), patch.object(diagnostics_mac, "_ipv4_of", return_value="10.10.1.5"), patch.object(
            diagnostics_mac, "_default_gateway", return_value="10.10.1.1"
        ), patch.object(
            diagnostics_mac, "_run", return_value=(0, "DHCP Configuration\n", "")
        ), patch.object(
            campus_mac, "check_dns", return_value={"ok": True, "ms": 8, "detail": "域名解析正常（8 ms）"}
        ), patch.object(
            diagnostics_mac, "inspect_hosts", return_value=("ok", "未发现自定义域名映射")
        ), patch.object(
            diagnostics_mac, "inspect_proxy", return_value=("ok", "未设置手动代理或 PAC 地址")
        ):
            rows = diagnostics_mac.scan()
            self.assertEqual(
                set(rows.keys()),
                {"hardware", "address", "dhcp", "dns", "hosts", "lsp", "proxy", "env"},
            )
            self.assertEqual(rows["hardware"]["level"], "ok")
            self.assertEqual(rows["address"]["level"], "ok")


if __name__ == "__main__":
    unittest.main()
