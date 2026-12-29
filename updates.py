"""仅接受固定 GitHub 仓库的正式版，校验发布资产摘要后才能替换程序。"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

VERSION = "1.0.0"
REPO = "LVSUGARS/CampusLink"
GH = Path(os.environ["ProgramFiles"]) / "GitHub CLI/gh.exe"
busy = threading.Lock()
info = dict(version=VERSION, latest="", message="尚未检查更新", available=False)


def fetch(endpoint, mime, limit):
    path = f"repos/{REPO}/releases/{endpoint}"
    headers = {"Accept": mime, "User-Agent": "CampusLink/" + VERSION}
    if GH.is_file():
        # 私有仓库由用户自己的 GitHub CLI 处理授权，程序不读取或保存令牌。
        proc = subprocess.run([GH, "api", "--hostname", "github.com", path, "-H", "Accept: " + mime],
                              capture_output=True, timeout=90, creationflags=subprocess.CREATE_NO_WINDOW,
                              env={**os.environ, "GH_PROMPT_DISABLED": "1"})
        if proc.returncode:
            raise OSError("GitHub CLI 不可用")
        body = proc.stdout
    else:
        req = urllib.request.Request("https://api.github.com/" + path, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as response:
            if not response.url.startswith("https://"):
                raise ValueError("不安全的下载地址")
            body = response.read(limit + 1)
    if not body or len(body) > limit:
        raise ValueError("文件大小异常")
    return body


def release():
    data = json.loads(fetch("latest", "application/vnd.github+json", 1024*1024))
    tag = data["tag_name"].removeprefix("v")
    if not re.fullmatch(r"\d+\.\d+\.\d+", tag) or data.get("prerelease") or data.get("draft"):
        raise ValueError("非正式版本")
    if tuple(map(int, tag.split("."))) <= tuple(map(int, VERSION.split("."))):
        return tag, None
    for asset in data["assets"]:
        if (asset["name"] == "CampusLink.exe" and asset["state"] == "uploaded"
                and re.fullmatch(r"sha256:[a-f0-9]{64}", asset.get("digest") or "")
                and 0 < asset["size"] <= 64*1024*1024):
            return tag, asset
    raise ValueError("缺少可验证的更新文件")


def check():
    if not busy.acquire(False):
        return
    try:
        info.update(message="正在检查 GitHub…", available=False)
        tag, asset = release()
        info.update(latest=tag, available=bool(asset), message=f"发现新版 v{tag}" if asset else "已是最新版本")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        info.update(message="未获取到正式版，请检查网络或 GitHub CLI 私有库权限")
    finally:
        busy.release()


def install():
    if not getattr(sys, "frozen", False):
        raise ValueError("请使用打包的 Windows 版本更新")
    with busy:
        tag, asset = release()
        if not asset or not info["available"] or tag != info["latest"]:
            raise ValueError("版本信息已变动，请重新检查更新")
        body = fetch("assets/" + str(int(asset["id"])), "application/octet-stream", asset["size"])
        if (len(body) != asset["size"] or not body.startswith(b"MZ") or
                "sha256:" + hashlib.sha256(body).hexdigest() != asset["digest"]):
            raise ValueError("更新校验失败，原程序已保留")
        exe = Path(sys.executable)
        pending = exe.with_suffix(".exe.update.exe")
        with tempfile.NamedTemporaryFile(dir=exe.parent, delete=False, suffix=".tmp") as f:
            f.write(body)
        try:
            os.replace(f.name, pending)
            subprocess.Popen([str(pending), "--finish-update"], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
        finally:
            Path(f.name).unlink(missing_ok=True)


def finish():
    # Windows 会锁住运行中的旧文件。由已校验的新版在旧进程退出后接替。
    pending = Path(sys.executable)
    if not getattr(sys, "frozen", False) or not pending.name.endswith(".exe.update.exe"):
        return
    exe = pending.with_name(pending.name.removesuffix(".update.exe"))
    backup = exe.with_suffix(".exe.previous")
    with tempfile.NamedTemporaryFile(dir=exe.parent, delete=False, suffix=".tmp") as f:
        f.write(pending.read_bytes())
    try:
        for _ in range(80):
            time.sleep(.25)
            try:
                os.replace(exe, backup)
                break
            except PermissionError:
                continue
        else:
            raise PermissionError("原程序仍被占用，请关闭后再更新")
        try:
            os.replace(f.name, exe)
            subprocess.Popen([str(exe)], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
        except OSError:
            os.replace(backup, exe)
            raise
    finally:
        Path(f.name).unlink(missing_ok=True)
