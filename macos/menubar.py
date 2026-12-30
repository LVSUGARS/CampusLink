"""macOS 菜单栏状态图标与系统通知（Beta）。

优先使用 rumps 提供原生 macOS 菜单栏常驻图标（打开面板 / 立即重连 / 退出程序）；
在无 GUI 或测试环境下自动退化为仅发送系统通知（osascript），保证零崩溃。
"""
import subprocess


def notify(title, message):
    try:
        safe_title = str(title).replace("\\", "\\\\").replace('"', '\\"')
        safe_msg = str(message).replace("\\", "\\\\").replace('"', '\\"')
        subprocess.run(
            ["/usr/bin/osascript", "-e", f'display notification "{safe_msg}" with title "{safe_title}"'],
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        pass


class MenuBar:
    def __init__(self, show, reconnect, exit_app, translate=str):
        self.show = show
        self.reconnect = reconnect
        self.exit_app = exit_app
        self.translate = translate
        self.text = "正在检测网络"
        self.bar_title = "CL"
        self._app = None
        self._status_item = None

    def update(self, text, alert="", bar_title=""):
        self.text = text
        if bar_title:
            self.bar_title = bar_title
        if self._status_item is not None:
            try:
                self._status_item.title = self.translate(text)[:48]
            except Exception:
                pass
        if self._app is not None and bar_title:
            try:
                self._app.title = bar_title[:24]
            except Exception:
                pass
        if alert:
            notify(self.translate("校园网需要处理"), self.translate(alert)[:120])

    def run_blocking(self):
        """在主线程启动原生 macOS 菜单栏（macOS AppKit 要求 UI 运行在主线程）。"""
        try:
            import rumps
        except ImportError:
            return False

        tr = self.translate
        status_item = rumps.MenuItem(tr(self.text)[:48])
        status_item.set_callback(None)
        self._status_item = status_item

        open_item = rumps.MenuItem(tr("打开面板"), callback=lambda _: self.show())
        reconnect_item = rumps.MenuItem(tr("立即重连"), callback=lambda _: self.reconnect())
        quit_item = rumps.MenuItem(tr("退出程序"), callback=lambda _: self._quit(rumps))

        app = rumps.App("CampusLink", title=self.bar_title, quit_button=None)
        app.menu = [status_item, None, open_item, reconnect_item, None, quit_item]
        self._app = app
        app.run()
        return True

    def _quit(self, rumps_mod):
        try:
            self.exit_app()
        finally:
            rumps_mod.quit_application()

    def close(self):
        if self._app is not None:
            try:
                import rumps
                rumps.quit_application()
            except Exception:
                pass
            self._app = None
