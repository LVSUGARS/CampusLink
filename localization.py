"""Presentation strings shared by the desktop panel, tray and Android app."""
import json
from pathlib import Path

ENGLISH = json.loads((Path(__file__).parent / "locales" / "en.json").read_text(encoding="utf-8"))


class Language:
    def __init__(self, path):
        self.path = path
        self.code = "zh"
        try:
            if path.read_bytes() == b"en":
                self.code = "en"
        except OSError:
            pass

    def select(self, code):
        if code not in ("zh", "en"):
            raise ValueError("Invalid language")
        self.path.write_bytes(code.encode("ascii"))
        self.code = code

    def panel(self, template, platform=None):
        # Only ship the built-in catalog. Never interpolate account or network data.
        data = {"language": self.code, "strings": ENGLISH}
        if platform:
            data["platform"] = platform
        payload = json.dumps(data, ensure_ascii=False)
        return template.replace(b"/*LANGUAGE*/{}", payload.replace("<", r"\u003c").encode())

    def translate(self, text):
        if self.code != "en":
            return text
        if text.endswith("。已暂停重试"):
            reason = text.removesuffix("。已暂停重试")
            return ENGLISH.get(reason, reason) + ". Retries paused."
        return ENGLISH.get(text, text)
