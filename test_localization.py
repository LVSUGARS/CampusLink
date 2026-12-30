import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from localization import ENGLISH, Language


class LanguageTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "language.txt"
        self.language = Language(self.path)

    def test_language_is_persistent_and_validated(self):
        self.assertEqual(self.language.code, "zh")
        self.language.select("en")
        self.assertEqual(Language(self.path).translate("打开面板"), "Open dashboard")
        with self.assertRaises(ValueError):
            self.language.select("invalid")
        self.assertEqual(self.path.read_bytes(), b"en")
        self.language.select("zh")
        self.assertEqual(Language(self.path).translate("打开面板"), "打开面板")

    def test_panel_receives_only_language_and_escaped_strings(self):
        with patch.dict(ENGLISH, {"test": "</script>"}):
            payload = self.language.panel(b"/*LANGUAGE*/{}")
            self.assertNotIn(b"</script>", payload)
            self.assertEqual(json.loads(payload), {"strings": ENGLISH, "language": "zh"})

    def test_tray_translates_rejection_without_changing_login_state(self):
        self.language.select("en")
        self.assertEqual(self.language.translate("认证被拒绝。已暂停重试"), "Sign-in rejected. Retries paused.")
        self.assertEqual(self.language.translate("NTY"), "NTY")
