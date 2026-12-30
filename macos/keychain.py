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


def _password_query():
    import Security as sec
    return {
        sec.kSecClass: sec.kSecClassGenericPassword,
        sec.kSecAttrService: SERVICE,
        sec.kSecAttrAccount: ACCOUNT,
    }


def save_password(password):
    """Use the existing Keychain identity without putting secrets in process arguments."""
    import Security as sec
    from Foundation import NSData

    if not password:
        delete_password()
        return
    raw = password.encode("utf-8")
    values = {sec.kSecValueData: NSData.dataWithBytes_length_(raw, len(raw))}
    query = _password_query()
    status = sec.SecItemUpdate(query, values)
    if status == sec.errSecItemNotFound:
        status, _ = sec.SecItemAdd({**query, **values}, None)
    if status != sec.errSecSuccess:
        raise OSError("无法写入 macOS 钥匙串，请检查系统权限")


def load_password():
    import Security as sec
    status, value = sec.SecItemCopyMatching({**_password_query(), sec.kSecReturnData: True}, None)
    if status != sec.errSecSuccess:
        raise OSError("无法读取 macOS 钥匙串，请检查系统权限")
    return bytes(value).decode("utf-8")


def delete_password():
    import Security as sec
    if sec.SecItemDelete(_password_query()) not in (sec.errSecSuccess, sec.errSecItemNotFound):
        raise OSError("无法清除 macOS 钥匙串中的密码")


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


def _launchctl(*args):
    try:
        return subprocess.run(["/bin/launchctl", *args], capture_output=True, timeout=8).returncode == 0
    except subprocess.TimeoutExpired as exc:
        raise OSError("登录项操作超时") from exc


def startup_registered(plist_path=None):
    target = plist_path or launch_agent_path()
    if not target.exists():
        return False
    try:
        data = plistlib.loads(target.read_bytes())
        return (bool(data.get("RunAtLoad")) and data.get("ProgramArguments") == startup_program_args()
                and _launchctl("print", f"gui/{os.getuid()}/{LAUNCH_LABEL}"))
    except Exception:
        return False


def set_startup(enabled, plist_path=None):
    target = plist_path or launch_agent_path()
    domain = f"gui/{os.getuid()}"
    service = f"{domain}/{LAUNCH_LABEL}"
    if enabled:
        if startup_registered(target):
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        previous = target.read_bytes() if target.exists() else None
        payload = plistlib.dumps(build_launch_agent_plist(startup_program_args()))
        tmp = target.with_suffix(".tmp")
        tmp.write_bytes(payload)
        tmp.replace(target)
        try:
            if not _launchctl("enable", service):
                raise OSError("无法启用登录项")
            if not _launchctl("print", service) and not _launchctl("bootstrap", domain, str(target)):
                raise OSError("无法加载登录项")
            if not startup_registered(target):
                raise OSError("无法确认登录项")
        except OSError:
            if previous is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(previous)
            raise
    elif target.exists():
        # Keep the current menu-bar process alive while it finishes saving settings.
        if not _launchctl("disable", service):
            raise OSError("无法停用登录项")
        target.unlink()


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
