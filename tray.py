"""Windows 系统托盘（动态状态图标、实时遥测菜单）与原生任务栏悬浮状态胶囊。"""
import ctypes
from ctypes import wintypes
import math
from pathlib import Path
import struct
import threading
import time

import win32api
import win32con as wc
import win32gui as gui

CALLBACK = wc.WM_APP + 10
REFRESH = wc.WM_APP + 11
TOGGLE_WIDGET = wc.WM_APP + 12
TIMER_TELEMETRY = 101

_TONE_RGB = {
    "ok": (34, 214, 170),       # 翠绿：已联网
    "vpn": (139, 92, 246),      # 紫蓝：VPN 分路径在线
    "working": (56, 189, 248),  # 天青：正在检测/重连
    "warn": (245, 158, 11),     # 琥珀：待认证/受限
    "danger": (244, 63, 94),    # 绯红：断网/异常
}


def _rgb_int(r, g, b):
    return (b << 16) | (g << 8) | r


def _format_rate(kb):
    if kb is None:
        return "0K"
    if kb >= 1024:
        return f"{kb / 1024:.1f}M"
    return f"{kb:.0f}K"


def _build_status_hicon(tone="ok", size=32):
    """生成 32x32 透明抗锯齿状态图标（蓝青底徽章 + Wi-Fi 弧 + 右下状态点）。"""
    dot_r, dot_g, dot_b = _TONE_RGB.get(tone, _TONE_RGB["ok"])
    pixels = bytearray(size * size * 4)
    cx = cy = (size - 1) / 2.0
    # Android/Windows BMP DIB is bottom-up
    for py in range(size):
        y = size - 1 - py
        for px in range(size):
            x = px
            # Rounded square background (r=8)
            dx = max(0.0, abs(x - cx) - (size / 2.0 - 8.5))
            dy = max(0.0, abs(y - cy) - (size / 2.0 - 8.5))
            dist_bg = math.hypot(dx, dy) - 7.5
            bg_a = max(0.0, min(1.0, 0.5 - dist_bg))
            if bg_a <= 0.0:
                continue

            # Subtle diagonal azure gradient
            t = (x + y) / (2.0 * size)
            r = int(18 * (1 - t) + 14 * t)
            g = int(116 * (1 - t) + 64 * t)
            b = int(232 * (1 - t) + 186 * t)
            a = int(bg_a * 255)

            # White Wi-Fi waves centered slightly lower
            wx, wy = x - cx, (y - (cy + 5.0))
            wr = math.hypot(wx, wy)
            ang = math.atan2(-wy, wx)  # upward is +pi/2
            in_cone = 0.72 <= ang <= (math.pi - 0.72)
            wave = False
            if wr <= 2.3:
                wave = True
            elif in_cone and (abs(wr - 6.8) <= 1.35 or abs(wr - 11.8) <= 1.35):
                wave = True
            if wave:
                r, g, b = 244, 250, 255

            # Bottom-right live status dot with dark rim
            dd = math.hypot(x - (size - 6.5), y - (size - 6.5))
            if dd <= 5.6:
                if dd <= 4.1:
                    r, g, b, a = dot_r, dot_g, dot_b, 255
                else:
                    r, g, b, a = 12, 24, 42, 255

            idx = (py * size + px) * 4
            pixels[idx] = b
            pixels[idx + 1] = g
            pixels[idx + 2] = r
            pixels[idx + 3] = a

    and_mask = bytes(((size + 31) // 32) * 4 * size)
    header = struct.pack(
        "<IiiHHIIiiII",
        40, size, size * 2, 1, 32, 0, len(pixels) + len(and_mask), 0, 0, 0, 0,
    )
    dib = header + bytes(pixels) + and_mask
    user32 = ctypes.windll.user32
    user32.CreateIconFromResourceEx.argtypes = [
        ctypes.c_char_p, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user32.CreateIconFromResourceEx.restype = wintypes.HICON
    hicon = user32.CreateIconFromResourceEx(dib, len(dib), True, 0x00030000, size, size, 0)
    return hicon or None


def _apply_win11_round_corners(hwnd):
    try:
        dwmapi = ctypes.windll.dwmapi
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception:
        pass


def _work_area():
    rect = wintypes.RECT()
    if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
        return rect.left, rect.top, rect.right, rect.bottom
    return 0, 0, win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1) - 48


class Tray:
    def __init__(
        self,
        show,
        reconnect,
        power,
        exit_app,
        translate=str,
        status_provider=None,
        toggle_auto=None,
        open_speed=None,
        widget_enabled=True,
        on_widget_toggle=None,
    ):
        self.translate = translate
        self.show, self.reconnect = show, reconnect
        self.power, self.exit_app = power, exit_app
        self.status_provider = status_provider
        self.toggle_auto = toggle_auto
        self.open_speed = open_speed
        self.widget_enabled = bool(widget_enabled)
        self.on_widget_toggle = on_widget_toggle

        self.text = "正在检测网络"
        self.tone = "working"
        self.hwnd = None
        self.widget_hwnd = None
        self.icon = None
        self.icons = {}
        self.pending = ""
        self.resumed = 0
        self.stopping = False
        self.class_registered = False
        self.widget_class_registered = False
        self._info = {}
        self._prev_io = None
        self._rates = (None, None)
        self._drag_origin = None
        self._widget_font = None

    def start(self):
        self.stopping = False
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def _load_icons(self):
        self.icons = {}
        for tone in _TONE_RGB:
            try:
                hicon = _build_status_hicon(tone, 32)
                if hicon:
                    self.icons[tone] = hicon
            except Exception:
                pass
        try:
            self.icon = gui.LoadImage(
                0, str(Path(__file__).with_name("app.ico")), wc.IMAGE_ICON, 24, 24, wc.LR_LOADFROMFILE
            )
        except Exception:
            self.icon = next(iter(self.icons.values()), None)

    def _active_icon(self):
        return self.icons.get(self.tone) or self.icon

    def _poll_live_info(self):
        if not self.status_provider:
            return
        try:
            snap = self.status_provider() or {}
        except Exception:
            return
        now = time.monotonic()
        rx, tx = snap.get("rx"), snap.get("tx")
        ssid = snap.get("ssid") or ""
        if self._prev_io and self._prev_io[0] == ssid and rx is not None and tx is not None:
            dt = now - self._prev_io[3]
            if 0.2 <= dt <= 5.0 and rx >= self._prev_io[1] and tx >= self._prev_io[2]:
                self._rates = (
                    (rx - self._prev_io[1]) / dt / 1024.0,
                    (tx - self._prev_io[2]) / dt / 1024.0,
                )
        elif not ssid:
            self._rates = (None, None)
        if rx is not None and tx is not None:
            self._prev_io = (ssid, rx, tx, now)

        online = bool(ssid) and snap.get("internet") == "可访问"
        route = snap.get("route") or {}
        if snap.get("busy") or snap.get("internet") == "检测中":
            tone = "working"
        elif not ssid:
            tone = "danger"
        elif snap.get("portal") == "未认证" or snap.get("internet") == "无法判断":
            tone = "warn"
        elif not online:
            tone = "danger"
        elif route.get("vpn"):
            tone = "vpn"
        else:
            tone = "ok"
        self.tone = tone
        self._info = snap

    def _tooltip_text(self):
        tr = self.translate
        snap = self._info
        if not snap:
            return (tr("校园网助手 ·") + " " + tr(self.text))[:120]
        ssid = snap.get("ssid") or ""
        sig = snap.get("signal") or ""
        online = bool(ssid) and snap.get("internet") == "可访问"
        route = (snap.get("route") or {}).get("detail") or "系统直连"
        q = snap.get("quality") or {}
        lat = f"{q['latency']}ms" if q.get("latency") is not None else "—"
        if not ssid:
            line1 = f"CampusLink · {tr('Wi-Fi 未连接')}"
            line2 = tr(self.text)
        elif online:
            net_tag = f"{ssid} {sig}".strip()
            line1 = f"CampusLink · {net_tag}"
            dn, up = self._rates
            line2 = f"↓{_format_rate(dn)}/s ↑{_format_rate(up)}/s · {lat}"
        else:
            line1 = f"CampusLink · {ssid}"
            line2 = tr(snap.get("portal") or self.text)
        return f"{line1}\n{line2}\n{tr(route)}"[:125]

    def _widget_line(self):
        tr = self.translate
        snap = self._info
        if not snap:
            return tr(self.text)[:28]
        ssid = snap.get("ssid") or ""
        sig = snap.get("signal") or ""
        online = bool(ssid) and snap.get("internet") == "可访问"
        route = snap.get("route") or {}
        q = snap.get("quality") or {}
        if snap.get("busy"):
            return tr("正在重连…") if ssid else tr("正在检测网络")
        if not ssid:
            return tr("Wi-Fi 未连接")
        if snap.get("portal") == "未认证":
            return f"{ssid[:10]} · {tr('待认证')}"
        if not online:
            return f"{ssid[:10]} · {tr('网络连接异常')}"
        dn, up = self._rates
        lat = f" {q['latency']}ms" if q.get("latency") is not None else ""
        prefix = "VPN · " if route.get("vpn") else ""
        short_ssid = ssid[:9]
        if dn is not None:
            return f"{prefix}{short_ssid}  ↓{_format_rate(dn)} ↑{_format_rate(up)}{lat}"
        return f"{prefix}{short_ssid} {sig}{lat}".strip()

    def _create_widget(self, hinst):
        if not self.widget_class_registered:
            wcls = gui.WNDCLASS()
            wcls.hInstance = hinst
            wcls.lpszClassName = "CampusLinkTaskbarPill"
            wcls.lpfnWndProc = self._widget_proc
            wcls.hCursor = gui.LoadCursor(0, wc.IDC_ARROW)
            wcls.style = wc.CS_DBLCLKS
            try:
                gui.RegisterClass(wcls)
            except gui.error:
                pass
            self.widget_class_registered = True

        _, _, wr, wb = _work_area()
        w, h = 232, 32
        x = max(12, wr - w - 12)
        y = max(12, wb - h - 8)
        ex_style = wc.WS_EX_TOOLWINDOW | wc.WS_EX_TOPMOST | wc.WS_EX_LAYERED | wc.WS_EX_NOACTIVATE
        self.widget_hwnd = gui.CreateWindowEx(
            ex_style, "CampusLinkTaskbarPill", "CampusLink", wc.WS_POPUP, x, y, w, h, 0, 0, hinst, None
        )
        gui.SetLayeredWindowAttributes(self.widget_hwnd, 0, 238, wc.LWA_ALPHA)
        _apply_win11_round_corners(self.widget_hwnd)
        lf = gui.LOGFONT()
        lf.lfHeight = -13
        lf.lfWeight = 600
        lf.lfQuality = 5  # CLEARTYPE_QUALITY
        lf.lfFaceName = "Segoe UI"
        self._widget_font = gui.CreateFontIndirect(lf)
        if self.widget_enabled:
            gui.ShowWindow(self.widget_hwnd, wc.SW_SHOWNOACTIVATE)
            gui.InvalidateRect(self.widget_hwnd, None, True)

    def _paint_widget(self, hwnd):
        hdc, ps = gui.BeginPaint(hwnd)
        try:
            left, top, right, bottom = gui.GetClientRect(hwnd)
            # Deep translucent slate card
            bg_brush = gui.CreateSolidBrush(_rgb_int(14, 27, 47))
            border_pen = gui.CreatePen(wc.PS_SOLID, 1, _rgb_int(42, 74, 112))
            old_b = gui.SelectObject(hdc, bg_brush)
            old_p = gui.SelectObject(hdc, border_pen)
            gui.Rectangle(hdc, left, top, right, bottom)
            gui.SelectObject(hdc, old_b)
            gui.SelectObject(hdc, old_p)
            gui.DeleteObject(bg_brush)
            gui.DeleteObject(border_pen)

            # Live colored status dot with subtle outer halo
            dr, dg, db = _TONE_RGB.get(self.tone, _TONE_RGB["ok"])
            halo_r = int(14 * 0.72 + dr * 0.28)
            halo_g = int(27 * 0.72 + dg * 0.28)
            halo_b = int(47 * 0.72 + db * 0.28)
            halo_brush = gui.CreateSolidBrush(_rgb_int(halo_r, halo_g, halo_b))
            halo_pen = gui.CreatePen(wc.PS_SOLID, 1, _rgb_int(halo_r, halo_g, halo_b))
            ob0 = gui.SelectObject(hdc, halo_brush)
            op0 = gui.SelectObject(hdc, halo_pen)
            gui.Ellipse(hdc, 8, 8, 24, 24)
            gui.SelectObject(hdc, ob0)
            gui.SelectObject(hdc, op0)
            gui.DeleteObject(halo_brush)
            gui.DeleteObject(halo_pen)

            dot_brush = gui.CreateSolidBrush(_rgb_int(dr, dg, db))
            dot_pen = gui.CreatePen(wc.PS_SOLID, 1, _rgb_int(dr, dg, db))
            ob = gui.SelectObject(hdc, dot_brush)
            op = gui.SelectObject(hdc, dot_pen)
            gui.Ellipse(hdc, 11, 11, 21, 21)
            gui.SelectObject(hdc, ob)
            gui.SelectObject(hdc, op)
            gui.DeleteObject(dot_brush)
            gui.DeleteObject(dot_pen)

            # Crisp live status text
            gui.SetBkMode(hdc, wc.TRANSPARENT)
            gui.SetTextColor(hdc, _rgb_int(234, 245, 255))
            old_f = gui.SelectObject(hdc, self._widget_font) if self._widget_font else None
            gui.DrawText(
                hdc,
                self._widget_line(),
                -1,
                (30, 0, right - 10, bottom),
                wc.DT_LEFT | wc.DT_VCENTER | wc.DT_SINGLELINE | wc.DT_END_ELLIPSIS,
            )
            if old_f:
                gui.SelectObject(hdc, old_f)
        finally:
            gui.EndPaint(hwnd, ps)

    def _widget_proc(self, hwnd, msg, wp, lp):
        if msg == wc.WM_ERASEBKGND:
            return 1
        if msg == wc.WM_PAINT:
            self._paint_widget(hwnd)
            return 0
        if msg == wc.WM_LBUTTONDBLCLK:
            self.show()
            return 0
        if msg == wc.WM_LBUTTONDOWN:
            gui.SetCapture(hwnd)
            cx, cy = gui.GetCursorPos()
            l, t, _, _ = gui.GetWindowRect(hwnd)
            self._drag_origin = (cx - l, cy - t)
            return 0
        if msg == wc.WM_MOUSEMOVE and self._drag_origin:
            cx, cy = gui.GetCursorPos()
            l, t, r, b = gui.GetWindowRect(hwnd)
            gui.MoveWindow(hwnd, cx - self._drag_origin[0], cy - self._drag_origin[1], r - l, b - t, True)
            return 0
        if msg == wc.WM_LBUTTONUP:
            if self._drag_origin:
                self._drag_origin = None
                try:
                    gui.ReleaseCapture()
                except gui.error:
                    pass
            return 0
        if msg == wc.WM_RBUTTONUP:
            self.menu()
            return 0
        return gui.DefWindowProc(hwnd, msg, wp, lp)

    def _sync_widget_visibility(self):
        if not self.widget_hwnd:
            return
        if self.widget_enabled:
            gui.ShowWindow(self.widget_hwnd, wc.SW_SHOWNOACTIVATE)
            gui.InvalidateRect(self.widget_hwnd, None, True)
        else:
            gui.ShowWindow(self.widget_hwnd, wc.SW_HIDE)

    def set_widget_visible(self, visible):
        self.widget_enabled = bool(visible)
        if self.hwnd:
            gui.PostMessage(self.hwnd, TOGGLE_WIDGET, 0, 0)

    def _run_once(self):
        hinst = win32api.GetModuleHandle(None)
        cls = gui.WNDCLASS()
        cls.hInstance = hinst
        cls.lpszClassName = "CampusLinkTray"
        cls.lpfnWndProc = self.dispatch
        self.recreate = gui.RegisterWindowMessage("TaskbarCreated")
        if not self.class_registered:
            try:
                gui.RegisterClass(cls)
            except gui.error:
                pass
            self.class_registered = True
        self._load_icons()
        self.hwnd = gui.CreateWindow(
            cls.lpszClassName, "校园网助手", 0, 0, 0, 0, 0, 0, 0, hinst, None
        )
        self._create_widget(hinst)
        self._poll_live_info()
        self.refresh(gui.NIM_ADD)
        ctypes.windll.user32.SetTimer(self.hwnd, TIMER_TELEMETRY, 1000, None)
        gui.PumpMessages()

    def run(self):
        while not self.stopping:
            try:
                self._run_once()
                if self.stopping:
                    break
            except Exception:
                self.hwnd = None
                self.widget_hwnd = None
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
            gui.Shell_NotifyIcon(
                operation,
                (
                    self.hwnd,
                    1,
                    flags,
                    CALLBACK,
                    self._active_icon(),
                    self._tooltip_text(),
                    self.translate(self.pending)[:120],
                    10000,
                    self.translate("校园网需要处理"),
                    gui.NIIF_WARNING,
                ),
            )
            self.pending = ""
        except gui.error:
            pass
        if self.widget_hwnd and self.widget_enabled:
            gui.InvalidateRect(self.widget_hwnd, None, False)

    def menu(self):
        tr = self.translate
        self._poll_live_info()
        snap = self._info
        menu = gui.CreatePopupMenu()
        try:
            ssid = snap.get("ssid") or ""
            sig = snap.get("signal") or ""
            portal = snap.get("portal") or ""
            route = (snap.get("route") or {}).get("detail") or "系统直连"
            q = snap.get("quality") or {}
            auto_on = bool((snap.get("settings") or {}).get("auto"))
            dot = "●" if self.tone in ("ok", "vpn") else "○"
            head = f"{dot} {ssid} {sig} · {tr(portal)}" if ssid else f"{dot} {tr(self.text)}"
            gui.AppendMenu(menu, wc.MF_GRAYED, 0, head[:56].replace("&", "&&"))
            dn, up = self._rates
            if ssid and dn is not None:
                lat = f" · {q['latency']}ms" if q.get("latency") is not None else ""
                speed_line = f"↓ {_format_rate(dn)}/s  ↑ {_format_rate(up)}/s{lat} · {tr(route)}"
                gui.AppendMenu(menu, wc.MF_GRAYED, 0, speed_line[:56].replace("&", "&&"))
            gui.AppendMenu(menu, wc.MF_SEPARATOR, 0, "")
            gui.AppendMenu(menu, wc.MF_STRING, 1, tr("打开面板"))
            gui.SetMenuDefaultItem(menu, 1, 0)
            gui.AppendMenu(menu, wc.MF_STRING, 2, tr("立即重连"))
            if self.open_speed:
                gui.AppendMenu(menu, wc.MF_STRING, 5, tr("网速优化"))
            gui.AppendMenu(menu, wc.MF_SEPARATOR, 0, "")
            gui.AppendMenu(
                menu,
                wc.MF_STRING | (wc.MF_CHECKED if self.widget_enabled else 0),
                4,
                tr("任务栏悬浮状态栏"),
            )
            if self.toggle_auto:
                gui.AppendMenu(
                    menu,
                    wc.MF_STRING | (wc.MF_CHECKED if auto_on else 0),
                    6,
                    tr("断线后自动重连"),
                )
            gui.AppendMenu(menu, wc.MF_SEPARATOR, 0, "")
            gui.AppendMenu(menu, wc.MF_STRING, 3, tr("退出程序"))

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
            self._poll_live_info()
            self.refresh(gui.NIM_MODIFY)
        elif msg == TOGGLE_WIDGET:
            self._sync_widget_visibility()
        elif msg == wc.WM_TIMER and wp == TIMER_TELEMETRY:
            self._poll_live_info()
            self.refresh(gui.NIM_MODIFY)
        elif msg == CALLBACK:
            if lp in (wc.WM_LBUTTONUP, wc.WM_USER + 5):
                self.show()
            elif lp == wc.WM_RBUTTONUP:
                self.menu()
        elif msg == wc.WM_COMMAND:
            cmd = wp & 0xFFFF
            if cmd == 1:
                self.show()
            elif cmd == 2:
                self.reconnect()
            elif cmd == 3:
                self.exit_app()
            elif cmd == 4:
                self.widget_enabled = not self.widget_enabled
                self._sync_widget_visibility()
                if self.on_widget_toggle:
                    self.on_widget_toggle(self.widget_enabled)
            elif cmd == 5 and self.open_speed:
                self.open_speed()
            elif cmd == 6 and self.toggle_auto:
                self.toggle_auto()
        elif msg == wc.WM_POWERBROADCAST:
            if wp == wc.PBT_APMSUSPEND:
                self.power("sleep")
            elif wp in (wc.PBT_APMRESUMEAUTOMATIC, wc.PBT_APMRESUMESUSPEND):
                if time.monotonic() - self.resumed > 3:
                    self.resumed = time.monotonic()
                    self.power("resume")
            return 1
        elif msg == wc.WM_DESTROY:
            try:
                ctypes.windll.user32.KillTimer(hwnd, TIMER_TELEMETRY)
            except Exception:
                pass
            if self.widget_hwnd:
                try:
                    gui.DestroyWindow(self.widget_hwnd)
                except gui.error:
                    pass
                self.widget_hwnd = None
            if self._widget_font:
                try:
                    gui.DeleteObject(self._widget_font)
                except gui.error:
                    pass
                self._widget_font = None
            try:
                gui.Shell_NotifyIcon(gui.NIM_DELETE, (hwnd, 1))
            except gui.error:
                pass
            self.hwnd = None
            for hicon in self.icons.values():
                try:
                    gui.DestroyIcon(hicon)
                except gui.error:
                    pass
            self.icons.clear()
            if self.icon:
                try:
                    gui.DestroyIcon(self.icon)
                except gui.error:
                    pass
                self.icon = None
            gui.PostQuitMessage(0)
        else:
            return gui.DefWindowProc(hwnd, msg, wp, lp)
        return 0

    def close(self):
        self.stopping = True
        if self.hwnd:
            gui.PostMessage(self.hwnd, wc.WM_CLOSE, 0, 0)
            self.thread.join(2)
