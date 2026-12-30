"""macOS 安全存储（Keychain）、登录自启动（LaunchAgent）与单实例锁。"""
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys

SERVICE = "com.lvsugars.campuslink"
ACCOUNT = "campus-password"
LAUNCH_LABEL = "com.lvsugars.campuslink"


def app_support_dir():
    return Path.home() / "Library" / "Application Support" / "CampusLink"


def launch_agent_path():
    return Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_LABEL}.plist"


def save_password(password):
    """使用 macOS 登录钥匙串加密保存校园网密码，绝不明文落盘。"""
    if not password:
        delete_password()
        return
    proc = subprocess.run(
        ["/usr/bin/security", "add-generic-password", "-U", "-s", SERVICE, "-a", ACCOUNT, "-w", password],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if proc.returncode != 0:
        raise OSError("无法写入 macOS 钥匙串，请检查系统权限")


def load_password():
    proc = subprocess.run(
        ["/usr/bin/security", "find-generic-password", "-s", SERVICE, "-a", ACCOUNT, "-w"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def delete_password():
    subprocess.run(
        ["/usr/bin/security", "delete-generic-password", "-s", SERVICE, "-a", ACCOUNT],
        capture_output=True,
        text=True,
        timeout=10,
    )


def save_settings(home, data):
    home.mkdir(parents=True, exist_ok=True)
    secret = str(data.get("password", ""))
    save_password(secret)
    plain = {k: v for k, v in data.items() if k != "password"}
    cfg_path = home / "settings.json"
    tmp = cfg_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(plain, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(cfg_path)


def load_settings(home):
    cfg_path = home / "settings.json"
    if not cfg_path.exists():
        return {}
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    if data.get("user"):
        data["password"] = load_password()
    else:
        data["password"] = ""
    return data


def clear_settings(home):
    delete_password()
    (home / "settings.json").unlink(missing_ok=True)


def startup_program_args():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--background"]
    return [sys.executable, str(Path(__file__).with_name("app_mac.py").resolve()), "--background"]


def build_launch_agent_plist(program_args):
    return {
        "Label": LAUNCH_LABEL,
        "ProgramArguments": list(program_args),
        "RunAtLoad": True,
        "KeepAlive": False,
        "ProcessType": "Interactive",
    }


def startup_registered(plist_path=None):
    target = plist_path or launch_agent_path()
    if not target.exists():
        return False
    try:
        data = plistlib.loads(target.read_bytes())
        return bool(data.get("RunAtLoad")) and list(data.get("ProgramArguments") or []) == startup_program_args()
    except Exception:
        return False


def set_startup(enabled, plist_path=None):
    target = plist_path or launch_agent_path()
    if enabled:
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = plistlib.dumps(build_launch_agent_plist(startup_program_args()))
        tmp = target.with_suffix(".tmp")
        tmp.write_bytes(payload)
        tmp.replace(target)
        subprocess.run(["/bin/launchctl", "load", "-w", str(target)], capture_output=True, timeout=8)
    else:
        if target.exists():
            subprocess.run(["/bin/launchctl", "unload", "-w", str(target)], capture_output=True, timeout=8)
            target.unlink(missing_ok=True)


class SingleInstanceLock:
    """使用 POSIX fcntl.flock 防止重复启动多个 macOS 后台守护实例。"""

    def __init__(self, path):
        self.path = Path(path)
        self._fh = None

    def acquire(self):
        try:
            import fcntl
        except ImportError:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "a+", encoding="utf-8")
        try:
            fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            self._fh.close()
            self._fh = None
            return False

    def release(self):
        if self._fh:
            try:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None
