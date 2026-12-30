"""Windows 系统托盘（动态状态图标、实时遥测菜单）与原生 Windows 任务栏右侧嵌入式状态栏。"""
import ctypes
from ctypes import wintypes
import math
from pathlib import Path
import struct
import threading
import time
import winreg

import win32api
import win32con as wc
import win32gui as gui

CALLBACK = wc.WM_APP + 10
REFRESH = wc.WM_APP + 11
TOGGLE_WIDGET = wc.WM_APP + 12
SET_MODE = wc.WM_APP + 13
TIMER_TELEMETRY = 101

WIDGET_MODES = ("smart", "speed", "signal", "compact")
_MODE_LABELS = {
    "smart": "智能综合（网络 + 网速）",
    "speed": "实时网速（下载 / 上传）",
    "signal": "信号与延迟（信号 + 路由）",
    "compact": "精简状态（仅状态点 + 名称）",
}

_TONE_RGB = {
    "ok": (34, 214, 170),       # 翠绿：已联网
    "vpn": (139, 92, 246),      # 紫蓝：VPN 分路径在线
    "working": (56, 189, 248),  # 天青：正在检测/重连
    "warn": (245, 158, 11),     # 琥珀：待认证/受限
    "danger": (244, 63, 94),    # 绯红：断网/异常
}

_COLORKEY_RGB = (1, 2, 3)
_TASKBAR_BRIDGE = "Windows.UI.Composition.DesktopWindowContentBridge"
_SKIP_SIBLING_CLASSES = frozenset(
    {
        "TrayNotifyWnd",
        _TASKBAR_BRIDGE,
        "Windows.UI.Input.InputSite.WindowClass",
        "Windows.UI.Core.CoreWindow",
        "CampusLinkTaskbarBand",
    }
)


def _rgb_int(r, g, b):
    return (b << 16) | (g << 8) | r


def _enable_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _is_light_taskbar():
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "SystemUsesLightTheme")
            return bool(val)
    except OSError:
        return False


def _format_rate(kb, with_unit=False):
    if kb is None:
        return "0 KB/s" if with_unit else "0K"
    if kb >= 1024:
        return f"{kb / 1024:.2f} MB/s" if with_unit else f"{kb / 1024:.1f}M"
    return f"{kb:.0f} KB/s" if with_unit else f"{kb:.0f}K"


def _dist_seg(px, py, ax, ay, bx, by):
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    c1 = vx * wx + vy * wy
    if c1 <= 0:
        return math.hypot(px - ax, py - ay)
    c2 = vx * vx + vy * vy
    if c2 <= c1:
        return math.hypot(px - bx, py - by)
    t = c1 / c2
    return math.hypot(px - (ax + t * vx), py - (ay + t * vy))


def _dist_link1(x, y):
    d = min(_dist_seg(x, y, 13.0, 20.0, 23.0, 10.0), _dist_seg(x, y, 33.0, 20.0, 28.0, 25.0))
    cx, cy, r = 28.0, 15.0, 7.0710678
    if (x - cx) - (y - cy) >= 0:
        d = min(d, abs(math.hypot(x - cx, y - cy) - r))
    return d


def _dist_link2(x, y):
    d = min(_dist_seg(x, y, 27.0, 20.0, 17.0, 30.0), _dist_seg(x, y, 7.0, 20.0, 12.0, 15.0))
    cx, cy, r = 12.0, 25.0, 7.0710678
    if (x - cx) - (y - cy) <= 0:
        d = min(d, abs(math.hypot(x - cx, y - cy) - r))
    return d


def _build_status_hicon(tone="ok", size=32):
    """生成 32x32 透明抗锯齿新版 CampusLink 双环 Logo 托盘图标 + 右下实时状态点。"""
    dot_r, dot_g, dot_b = _TONE_RGB.get(tone, _TONE_RGB["ok"])
    pixels = bytearray(size * size * 4)
    scale = 46.0 / size
    stroke_r = 3.4
    aa = max(0.45, 1.15 * scale)
    for py in range(size):
        y_top = size - 1 - py
        vy = -3.0 + (y_top + 0.5) * scale
        for px in range(size):
            vx = -3.0 + (px + 0.5) * scale
            dx = max(0.0, abs(vx - 20.0) - (23.0 - 11.5))
            dy = max(0.0, abs(vy - 20.0) - (23.0 - 11.5))
            d_bg = math.hypot(dx, dy) - 11.5
            bg_a = max(0.0, min(1.0, 0.5 - d_bg / aa))
            if bg_a <= 0.0:
                continue

            # Frosted azure-white rounded squircle matching app.ico & dashboard brand
            t = (vx + vy + 6.0) / 92.0
            r = 248.0 * (1 - t) + 228.0 * t
            g = 252.0 * (1 - t) + 243.0 * t
            b = 255.0
            a = int(round(bg_a * 255))

            # Link 1 (#3dd6fa cyan)
            d1 = _dist_link1(vx, vy) - stroke_r
            a1 = max(0.0, min(1.0, 0.5 - d1 / aa))
            if a1 > 0:
                r = r * (1 - a1) + 61.0 * a1
                g = g * (1 - a1) + 214.0 * a1
                b = b * (1 - a1) + 250.0 * a1

            # Link 2 (#2668ff royal blue)
            d2 = _dist_link2(vx, vy) - stroke_r
            a2 = max(0.0, min(1.0, 0.5 - d2 / aa))
            if a2 > 0:
                r = r * (1 - a2) + 38.0 * a2
                g = g * (1 - a2) + 104.0 * a2
                b = b * (1 - a2) + 255.0 * a2

            # Bottom-right live status dot with crisp dark rim
            dd = math.hypot(px - (size - 6.2), y_top - (size - 6.2))
            if dd <= 5.8:
                if dd <= 4.1:
                    r, g, b, a = dot_r, dot_g, dot_b, 255
                else:
                    r, g, b, a = 15, 29, 51, 255

            idx = (py * size + px) * 4
            pixels[idx] = int(round(b))
            pixels[idx + 1] = int(round(g))
            pixels[idx + 2] = int(round(r))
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


def _taskbar_visible(bar_rect, monitor, foreground=None, auto_hide=False):
    """自动隐藏时保持子窗口随任务栏滑动，不等下次定时刷新才显示。"""
    bl, bt, br, bb = bar_rect
    ml, mt, mr, mb = monitor
    if br - bl < 300 or not 24 <= bb - bt < br - bl:
        return False
    if bl < ml or br > mr or bb <= mt or bt >= mb:
        return False
    if not auto_hide and (bt < mt or bb > mb):
        return False
    if foreground:
        l, t, r, b = foreground
        if l <= ml and t <= mt and r >= mr and b >= mb:
            return False
    return True


def _taskbar_gap(bar_rect, tray_rect, siblings, width_ratio):
    bl, bt, br, bb = bar_rect
    tl, tt, tr, tb = tray_rect
    if not bl < tl < tr <= br or tt >= bb or tb <= bt:
        return None
    left, right = (bl + br) // 2 + 40, tl
    height = bb - bt
    preferred = max(92, min(192, round(height * width_ratio)))
    # 从托盘向左找空位，给系统按钮和第三方组件留出间距。
    for l, t, r, b in sorted(siblings, key=lambda rect: rect[2], reverse=True):
        if t >= bb or b <= bt or r <= left or l >= right or r <= l:
            continue
        if right - r >= 84 + 14:
            left = r + 8
            break
        right = l
    width = min(preferred, right - left - 6)
    if width < 84:
        return None
    return right - width - 6, bt, width, height


def _find_taskbar_slot(width_ratio=3.15):
    try:
        bar = gui.FindWindow("Shell_TrayWnd", None)
        if not bar or not gui.IsWindowVisible(bar):
            return None
        display = win32api.MonitorFromWindow(bar, wc.MONITOR_DEFAULTTONULL)
        if not display:
            return None
        info = win32api.GetMonitorInfo(display)
        monitor = info["Monitor"]
        rect = gui.GetWindowRect(bar)
        fg = gui.GetForegroundWindow()
        foreground = None
        if fg and gui.GetClassName(fg) not in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            # 最大化的普通窗口也可能占满自动隐藏任务栏的显示器。
            style = gui.GetWindowLong(fg, wc.GWL_STYLE)
            if not (style & wc.WS_MAXIMIZE and style & wc.WS_CAPTION):
                foreground = gui.GetWindowRect(fg)
        if not _taskbar_visible(rect, monitor, foreground, auto_hide=info["Work"] == monitor):
            return None
        tray = gui.FindWindowEx(bar, 0, "TrayNotifyWnd", None)
        if not tray or not gui.IsWindowVisible(tray):
            return None
        siblings = []

        def collect(hwnd, _):
            if gui.IsWindowVisible(hwnd) and gui.GetClassName(hwnd) not in _SKIP_SIBLING_CLASSES:
                siblings.append(gui.GetWindowRect(hwnd))
            return True

        gui.EnumChildWindows(bar, collect, None)
        gap = _taskbar_gap(rect, gui.GetWindowRect(tray), siblings, width_ratio)
        if not gap or gui.GetWindowRect(bar) != rect:
            return None
        sx, sy, w, h = gap
        x, y = gui.ScreenToClient(bar, (sx, sy))
        return bar, x, y, w, h
    except gui.error:
        # Explorer may recreate the taskbar during a display change.
        return None


def _behind_taskbar_background(hwnd):
    # Explorer 重新显示任务栏时，背景层可能盖在状态条上。
    sibling = gui.GetWindow(hwnd, wc.GW_HWNDPREV)
    while sibling:
        if gui.GetClassName(sibling) == _TASKBAR_BRIDGE:
            return True
        sibling = gui.GetWindow(sibling, wc.GW_HWNDPREV)
    return False


class _TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("hwndTrack", wintypes.HWND),
        ("dwHoverTime", wintypes.DWORD),
    ]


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
        widget_mode="smart",
        on_widget_mode=None,
    ):
        self.translate = translate
        self.show, self.reconnect = show, reconnect
        self.power, self.exit_app = power, exit_app
        self.status_provider = status_provider
        self.toggle_auto = toggle_auto
        self.open_speed = open_speed
        self.widget_enabled = bool(widget_enabled)
        self.on_widget_toggle = on_widget_toggle
        self.widget_mode = widget_mode if widget_mode in WIDGET_MODES else "smart"
        self.on_widget_mode = on_widget_mode

        self.text = "正在检测网络"
        self.tone = "working"
        self.hwnd = None
        self.widget_hwnd = None
        self.taskbar_hwnd = None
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
        self._hover = False
        self._font_main = None
        self._font_sub = None
        self._font_height = 0
        self._light_bar = False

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

    def _band_lines(self):
        """返回任务栏右侧状态栏的 (top_line, bottom_line) 两行紧凑遥测文案。"""
        tr = self.translate
        snap = self._info
        mode = self.widget_mode
        if not snap:
            return "CampusLink", tr(self.text)[:16]
        ssid = snap.get("ssid") or ""
        sig = snap.get("signal") or ""
        online = bool(ssid) and snap.get("internet") == "可访问"
        route = snap.get("route") or {}
        q = snap.get("quality") or {}
        dn, up = self._rates
        lat = f"{q['latency']}ms" if q.get("latency") is not None else ""

        if snap.get("busy"):
            return tr("正在重连…") if ssid else tr("正在检测"), (ssid[:12] or "CampusLink")
        if not ssid:
            return tr("Wi-Fi 断开"), tr("点击打开")
        if snap.get("portal") == "未认证":
            return f"{ssid[:8]}·{tr('待认证')}", tr("点击认证")
        if not online:
            return f"{ssid[:8]}·{tr('异常')}", tr("点击重连")

        short_ssid = ssid[:9]
        if mode == "compact":
            label = f"VPN·{short_ssid}" if route.get("vpn") else short_ssid
            return label, ""
        if mode == "speed":
            return f"↓ {_format_rate(dn, True)}", f"↑ {_format_rate(up, True)}"
        if mode == "signal":
            route_tag = "VPN" if route.get("vpn") else (tr("代理") if route.get("proxy") else tr("直连"))
            top = f"{short_ssid} {sig}".strip()
            bot = f"{lat} · {route_tag}".strip(" ·") if lat else route_tag
            return top, bot
        # default: smart
        prefix = "VPN" if route.get("vpn") else short_ssid
        top = f"{prefix} · {lat}" if lat else (f"{prefix} {sig}".strip())
        bot = f"↓{_format_rate(dn)}  ↑{_format_rate(up)}"
        return top, bot

    def _widget_line(self):
        top, bot = self._band_lines()
        return f"{top} {bot}".strip()

    def _mode_width_ratio(self):
        return {"smart": 3.05, "speed": 2.95, "signal": 2.95, "compact": 2.05}.get(self.widget_mode, 3.05)

    def _ensure_fonts(self, bar_h):
        if self._font_height == bar_h and self._font_main and self._font_sub:
            return
        for f in (self._font_main, self._font_sub):
            if f:
                try:
                    gui.DeleteObject(f)
                except gui.error:
                    pass
        self._font_height = bar_h
        main_sz = max(12, int(round(bar_h * 0.31)))
        sub_sz = max(11, int(round(bar_h * 0.27)))

        lf1 = gui.LOGFONT()
        lf1.lfHeight = -main_sz
        lf1.lfWeight = 600
        lf1.lfQuality = 5  # CLEARTYPE_QUALITY
        lf1.lfFaceName = "Segoe UI"
        self._font_main = gui.CreateFontIndirect(lf1)

        lf2 = gui.LOGFONT()
        lf2.lfHeight = -sub_sz
        lf2.lfWeight = 500
        lf2.lfQuality = 5
        lf2.lfFaceName = "Segoe UI"
        self._font_sub = gui.CreateFontIndirect(lf2)

    def _destroy_widget(self):
        if self.widget_hwnd:
            try:
                gui.DestroyWindow(self.widget_hwnd)
            except gui.error:
                pass
            self.widget_hwnd = None
        self.taskbar_hwnd = None

    def _ensure_widget(self):
        if not self.widget_enabled:
            if self.widget_hwnd:
                try:
                    gui.ShowWindow(self.widget_hwnd, wc.SW_HIDE)
                except gui.error:
                    pass
            return

        slot = _find_taskbar_slot(self._mode_width_ratio())
        if not slot:
            if self.widget_hwnd:
                try:
                    gui.ShowWindow(self.widget_hwnd, wc.SW_HIDE)
                except gui.error:
                    pass
            return
        bar, x, y, w, h = slot

        if self.widget_hwnd and (not gui.IsWindow(self.widget_hwnd) or self.taskbar_hwnd != bar):
            self._destroy_widget()

        if not self.widget_hwnd:
            hinst = win32api.GetModuleHandle(None)
            if not self.widget_class_registered:
                wcls = gui.WNDCLASS()
                wcls.hInstance = hinst
                wcls.lpszClassName = "CampusLinkTaskbarBand"
                wcls.lpfnWndProc = self._widget_proc
                wcls.hCursor = gui.LoadCursor(0, wc.IDC_HAND)
                try:
                    gui.RegisterClass(wcls)
                except gui.error:
                    pass
                self.widget_class_registered = True

            style = wc.WS_CHILD | wc.WS_VISIBLE | wc.WS_CLIPSIBLINGS
            ex_style = wc.WS_EX_NOACTIVATE | wc.WS_EX_LAYERED
            try:
                self.widget_hwnd = gui.CreateWindowEx(
                    ex_style, "CampusLinkTaskbarBand", "", style, x, y, w, h, bar, 0, hinst, None
                )
                self.taskbar_hwnd = bar
                gui.SetLayeredWindowAttributes(
                    self.widget_hwnd, _rgb_int(*_COLORKEY_RGB), 255, wc.LWA_COLORKEY
                )
            except gui.error:
                self.widget_hwnd = None
                self.taskbar_hwnd = None
                return

        self._ensure_fonts(h)
        try:
            l, t, r, b = gui.GetWindowRect(self.widget_hwnd)
            if (_behind_taskbar_background(self.widget_hwnd)
                    or (l, t) != gui.ClientToScreen(bar, (x, y)) or (r - l, b - t) != (w, h)):
                gui.SetWindowPos(
                    self.widget_hwnd, wc.HWND_TOP, x, y, w, h,
                    wc.SWP_NOACTIVATE | wc.SWP_SHOWWINDOW,
                )
            elif not gui.IsWindowVisible(self.widget_hwnd):
                gui.ShowWindow(self.widget_hwnd, wc.SW_SHOWNOACTIVATE)
        except gui.error:
            self._destroy_widget()

    def _paint_widget(self, hwnd):
        hdc, ps = gui.BeginPaint(hwnd)
        try:
            left, top, right, bottom = gui.GetClientRect(hwnd)
            w, h = right - left, bottom - top
            self._ensure_fonts(max(32, h))
            light = self._light_bar

            # Double buffer to guarantee zero flicker on 1-second updates
            mem_dc = gui.CreateCompatibleDC(hdc)
            bmp = gui.CreateCompatibleBitmap(hdc, max(1, w), max(1, h))
            old_bmp = gui.SelectObject(mem_dc, bmp)
            try:
                # Transparent colorkey outer fill so corners blend seamlessly into Win11 taskbar
                ck_brush = gui.CreateSolidBrush(_rgb_int(*_COLORKEY_RGB))
                gui.FillRect(mem_dc, (left, top, right, bottom), ck_brush)
                gui.DeleteObject(ck_brush)

                # Native Windows 11 taskbar tile (matches taskbar theme; brightens on hover)
                if light:
                    bg_rgb = (224, 234, 246) if self._hover else (238, 243, 249)
                    bd_rgb = (176, 198, 224) if self._hover else (210, 220, 232)
                    fg_main = (18, 34, 58)
                    fg_sub = (68, 92, 120)
                else:
                    bg_rgb = (47, 56, 70) if self._hover else (31, 37, 46)
                    bd_rgb = (82, 102, 128) if self._hover else (48, 58, 72)
                    fg_main = (242, 248, 255)
                    fg_sub = (152, 184, 214)

                pad_y = max(4, h // 10)
                rad = max(8, h // 5)
                tile_brush = gui.CreateSolidBrush(_rgb_int(*bg_rgb))
                tile_pen = gui.CreatePen(wc.PS_SOLID, 1, _rgb_int(*bd_rgb))
                ob = gui.SelectObject(mem_dc, tile_brush)
                op = gui.SelectObject(mem_dc, tile_pen)
                gui.RoundRect(mem_dc, 1, pad_y, w - 1, h - pad_y, rad, rad)
                gui.SelectObject(mem_dc, ob)
                gui.SelectObject(mem_dc, op)
                gui.DeleteObject(tile_brush)
                gui.DeleteObject(tile_pen)

                # Glowing live status dot on left
                dr, dg, db = _TONE_RGB.get(self.tone, _TONE_RGB["ok"])
                cy = h // 2
                dot_r = max(4, h // 10)
                dot_cx = max(14, h // 3)
                halo_r = dot_r + 3
                hr = int(bg_rgb[0] * 0.68 + dr * 0.32)
                hg = int(bg_rgb[1] * 0.68 + dg * 0.32)
                hb = int(bg_rgb[2] * 0.68 + db * 0.32)

                h_brush = gui.CreateSolidBrush(_rgb_int(hr, hg, hb))
                h_pen = gui.CreatePen(wc.PS_SOLID, 1, _rgb_int(hr, hg, hb))
                ob0 = gui.SelectObject(mem_dc, h_brush)
                op0 = gui.SelectObject(mem_dc, h_pen)
                gui.Ellipse(mem_dc, dot_cx - halo_r, cy - halo_r, dot_cx + halo_r, cy + halo_r)
                gui.SelectObject(mem_dc, ob0)
                gui.SelectObject(mem_dc, op0)
                gui.DeleteObject(h_brush)
                gui.DeleteObject(h_pen)

                d_brush = gui.CreateSolidBrush(_rgb_int(dr, dg, db))
                d_pen = gui.CreatePen(wc.PS_SOLID, 1, _rgb_int(dr, dg, db))
                ob1 = gui.SelectObject(mem_dc, d_brush)
                op1 = gui.SelectObject(mem_dc, d_pen)
                gui.Ellipse(mem_dc, dot_cx - dot_r, cy - dot_r, dot_cx + dot_r, cy + dot_r)
                gui.SelectObject(mem_dc, ob1)
                gui.SelectObject(mem_dc, op1)
                gui.DeleteObject(d_brush)
                gui.DeleteObject(d_pen)

                # Text lines (two-line Windows 11 taskbar density, or single-line compact mode)
                gui.SetBkMode(mem_dc, wc.TRANSPARENT)
                text_l = dot_cx + halo_r + 6
                text_r = w - 8
                top_line, bot_line = self._band_lines()

                if not bot_line:
                    gui.SetTextColor(mem_dc, _rgb_int(*fg_main))
                    of = gui.SelectObject(mem_dc, self._font_main)
                    gui.DrawText(
                        mem_dc, top_line, -1, (text_l, pad_y, text_r, h - pad_y),
                        wc.DT_LEFT | wc.DT_VCENTER | wc.DT_SINGLELINE | wc.DT_END_ELLIPSIS,
                    )
                    gui.SelectObject(mem_dc, of)
                else:
                    top_color = (56, 189, 248) if (self.widget_mode == "speed" and not light) else fg_main
                    bot_color = (34, 214, 170) if (self.widget_mode == "speed" and not light) else fg_sub
                    mid = h // 2
                    gui.SetTextColor(mem_dc, _rgb_int(*top_color))
                    of1 = gui.SelectObject(mem_dc, self._font_main)
                    gui.DrawText(
                        mem_dc, top_line, -1, (text_l, pad_y + 1, text_r, mid + 1),
                        wc.DT_LEFT | wc.DT_BOTTOM | wc.DT_SINGLELINE | wc.DT_END_ELLIPSIS,
                    )
                    gui.SelectObject(mem_dc, of1)

                    gui.SetTextColor(mem_dc, _rgb_int(*bot_color))
                    of2 = gui.SelectObject(mem_dc, self._font_sub)
                    gui.DrawText(
                        mem_dc, bot_line, -1, (text_l, mid, text_r, h - pad_y - 1),
                        wc.DT_LEFT | wc.DT_TOP | wc.DT_SINGLELINE | wc.DT_END_ELLIPSIS,
                    )
                    gui.SelectObject(mem_dc, of2)

                gui.BitBlt(hdc, 0, 0, w, h, mem_dc, 0, 0, wc.SRCCOPY)
            finally:
                gui.SelectObject(mem_dc, old_bmp)
                gui.DeleteObject(bmp)
                gui.DeleteDC(mem_dc)
        finally:
            gui.EndPaint(hwnd, ps)

    def _track_mouse_leave(self, hwnd):
        try:
            tme = _TRACKMOUSEEVENT(ctypes.sizeof(_TRACKMOUSEEVENT), 0x00000002, hwnd, 0)  # TME_LEAVE
            ctypes.windll.user32.TrackMouseEvent(ctypes.byref(tme))
        except Exception:
            pass

    def _cycle_mode(self):
        idx = WIDGET_MODES.index(self.widget_mode) if self.widget_mode in WIDGET_MODES else 0
        next_mode = WIDGET_MODES[(idx + 1) % len(WIDGET_MODES)]
        self._apply_mode(next_mode, notify_callback=True)

    def _apply_mode(self, mode, notify_callback=False):
        if mode not in WIDGET_MODES:
            return
        self.widget_mode = mode
        self._ensure_widget()
        if self.widget_hwnd and self.widget_enabled:
            gui.InvalidateRect(self.widget_hwnd, None, False)
        if notify_callback and self.on_widget_mode:
            self.on_widget_mode(mode)

    def _widget_proc(self, hwnd, msg, wp, lp):
        if msg == wc.WM_ERASEBKGND:
            return 1
        if msg == wc.WM_PAINT:
            self._paint_widget(hwnd)
            return 0
        if msg == wc.WM_MOUSEMOVE:
            if not self._hover:
                self._hover = True
                self._track_mouse_leave(hwnd)
                gui.InvalidateRect(hwnd, None, False)
            return 0
        if msg == 0x02A3:  # WM_MOUSELEAVE
            if self._hover:
                self._hover = False
                gui.InvalidateRect(hwnd, None, False)
            return 0
        if msg == wc.WM_LBUTTONUP:
            self.show()
            return 0
        if msg == wc.WM_MBUTTONUP:
            self._cycle_mode()
            return 0
        if msg == wc.WM_RBUTTONUP:
            self.menu()
            return 0
        return gui.DefWindowProc(hwnd, msg, wp, lp)

    def set_widget_visible(self, visible):
        self.widget_enabled = bool(visible)
        if self.hwnd:
            gui.PostMessage(self.hwnd, TOGGLE_WIDGET, 0, 0)

    def set_widget_mode(self, mode):
        if mode in WIDGET_MODES:
            self.widget_mode = mode
            if self.hwnd:
                gui.PostMessage(self.hwnd, SET_MODE, WIDGET_MODES.index(mode), 0)

    def _run_once(self):
        _enable_dpi_awareness()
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
        self._light_bar = _is_light_taskbar()
        self._poll_live_info()
        self._ensure_widget()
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
        if self.widget_enabled:
            self._ensure_widget()
            if self.widget_hwnd:
                gui.InvalidateRect(self.widget_hwnd, None, False)

    def menu(self):
        tr = self.translate
        self._poll_live_info()
        snap = self._info
        menu = gui.CreatePopupMenu()
        mode_sub = gui.CreatePopupMenu()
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
                tr("任务栏右侧状态栏"),
            )
            for idx, mkey in enumerate(WIDGET_MODES):
                gui.AppendMenu(
                    mode_sub,
                    wc.MF_STRING | (wc.MF_CHECKED if self.widget_mode == mkey else 0),
                    10 + idx,
                    tr(_MODE_LABELS[mkey]),
                )
            gui.AppendMenu(menu, wc.MF_POPUP, mode_sub, tr("任务栏显示内容"))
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
            self._destroy_widget()
            self._ensure_widget()
            self.refresh(gui.NIM_ADD)
        elif msg == wc.WM_DISPLAYCHANGE:
            self._destroy_widget()  # 等下一次定时刷新时读取 Explorer 的新布局
        elif msg == REFRESH:
            self._poll_live_info()
            self.refresh(gui.NIM_MODIFY)
        elif msg == TOGGLE_WIDGET:
            self._ensure_widget()
            if self.widget_hwnd and self.widget_enabled:
                gui.InvalidateRect(self.widget_hwnd, None, False)
        elif msg == SET_MODE:
            if 0 <= wp < len(WIDGET_MODES):
                self._apply_mode(WIDGET_MODES[wp], notify_callback=False)
        elif msg == wc.WM_TIMER and wp == TIMER_TELEMETRY:
            self._light_bar = _is_light_taskbar()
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
                self._ensure_widget()
                if self.widget_hwnd and self.widget_enabled:
                    gui.InvalidateRect(self.widget_hwnd, None, False)
                if self.on_widget_toggle:
                    self.on_widget_toggle(self.widget_enabled)
            elif cmd == 5 and self.open_speed:
                self.open_speed()
            elif cmd == 6 and self.toggle_auto:
                self.toggle_auto()
            elif 10 <= cmd < 10 + len(WIDGET_MODES):
                self._apply_mode(WIDGET_MODES[cmd - 10], notify_callback=True)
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
            self._destroy_widget()
            for f in (self._font_main, self._font_sub):
                if f:
                    try:
                        gui.DeleteObject(f)
                    except gui.error:
                        pass
            self._font_main = self._font_sub = None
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
