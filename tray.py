"""Windows 通知区域和电源事件共用一个隐藏的顶层窗口。"""
from pathlib import Path
import threading
import time

import win32api
import win32con as wc
import win32gui as gui

CALLBACK = wc.WM_APP + 10
REFRESH = wc.WM_APP + 11


class Tray:
    def __init__(self, show, reconnect, power, exit_app, translate=str):
        self.translate = translate
        self.show, self.reconnect = show, reconnect
        self.power, self.exit_app = power, exit_app
        self.text = "正在检测网络"
        self.hwnd = None
        self.icon = None
        self.pending = ""
        self.resumed = 0
        self.stopping = False
        self.class_registered = False

    def start(self):
        self.stopping = False
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def _run_once(self):
        cls = gui.WNDCLASS()
        cls.hInstance = win32api.GetModuleHandle(None)
        cls.lpszClassName = "CampusLinkTray"
        cls.lpfnWndProc = self.dispatch
        self.recreate = gui.RegisterWindowMessage("TaskbarCreated")
        if not self.class_registered:
            try:
                gui.RegisterClass(cls)
            except gui.error:
                pass
            self.class_registered = True
        self.icon = gui.LoadImage(0, str(Path(__file__).with_name("app.ico")), wc.IMAGE_ICON,
                                  24, 24, wc.LR_LOADFROMFILE)
        self.hwnd = gui.CreateWindow(cls.lpszClassName, "校园网助手", 0, 0, 0, 0, 0, 0, 0,
                                     cls.hInstance, None)
        self.refresh(gui.NIM_ADD)
        gui.PumpMessages()

    def run(self):
        while not self.stopping:
            try:
                self._run_once()
                if self.stopping:
                    break
            except Exception:
                self.hwnd = None
                if self.stopping:
                    break
                time.sleep(2)

    def update(self, text, alert=""):
        self.text = text
        if alert:
            self.pending = alert
        if self.hwnd:
            gui.PostMessage(self.hwnd, REFRESH, 0, 0)

    def refresh(self, operation):
        flags = gui.NIF_ICON | gui.NIF_MESSAGE | gui.NIF_TIP
        if self.pending:
            flags |= gui.NIF_INFO
        try:
            gui.Shell_NotifyIcon(operation, (self.hwnd, 1, flags, CALLBACK, self.icon,
                                 self.translate("校园网助手 ·") + " " + self.translate(self.text)[:48], self.translate(self.pending)[:120],
                                 10000, self.translate("校园网需要处理"), gui.NIIF_WARNING))
            self.pending = ""
        except gui.error:
            # 登录时 Explorer 可能尚未启动，收到 TaskbarCreated 后再添加。
            pass

    def menu(self):
        menu = gui.CreatePopupMenu()
        try:
            gui.AppendMenu(menu, wc.MF_GRAYED, 0, self.translate(self.text)[:55].replace("&", "&&"))
            gui.AppendMenu(menu, wc.MF_SEPARATOR, 0, "")
            for i, text in enumerate(("打开面板", "立即重连", "退出程序"), 1):
                gui.AppendMenu(menu, wc.MF_STRING, i, self.translate(text))
            gui.SetForegroundWindow(self.hwnd)
            x, y = gui.GetCursorPos()
            gui.TrackPopupMenu(menu, wc.TPM_RIGHTBUTTON, x, y, 0, self.hwnd, None)
            gui.PostMessage(self.hwnd, wc.WM_NULL, 0, 0)
        finally:
            gui.DestroyMenu(menu)

    def dispatch(self, hwnd, msg, wp, lp):
        if msg == self.recreate:
            self.refresh(gui.NIM_ADD)
        elif msg == REFRESH:
            self.refresh(gui.NIM_MODIFY)
        elif msg == CALLBACK:
            if lp in (wc.WM_LBUTTONUP, wc.WM_USER + 5):
                self.show()
            elif lp == wc.WM_RBUTTONUP:
                self.menu()
        elif msg == wc.WM_COMMAND:
            {1: self.show, 2: self.reconnect, 3: self.exit_app}[wp & 0xffff]()
        elif msg == wc.WM_POWERBROADCAST:
            if wp == wc.PBT_APMSUSPEND:
                self.power("sleep")
            elif wp in (wc.PBT_APMRESUMEAUTOMATIC, wc.PBT_APMRESUMESUSPEND):
                if time.monotonic() - self.resumed > 3:
                    self.resumed = time.monotonic()
                    self.power("resume")
            return 1
        elif msg == wc.WM_DESTROY:
            gui.Shell_NotifyIcon(gui.NIM_DELETE, (hwnd, 1))
            self.hwnd = None
            gui.DestroyIcon(self.icon)
            gui.PostQuitMessage(0)
        else:
            return gui.DefWindowProc(hwnd, msg, wp, lp)
        return 0

    def close(self):
        self.stopping = True
        if self.hwnd:
            gui.PostMessage(self.hwnd, wc.WM_CLOSE, 0, 0)
            self.thread.join(2)
