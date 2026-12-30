import sys
import unittest
from unittest.mock import patch

if sys.platform == "win32":
    import tray


@unittest.skipUnless(sys.platform == "win32", "Windows taskbar")
class TaskbarTests(unittest.TestCase):
    monitor = (0, 0, 2560, 1440)
    bar = (0, 1392, 2560, 1440)
    notify = (2283, 1392, 2560, 1440)

    def test_auto_hide_and_fullscreen_on_same_monitor(self):
        self.assertFalse(tray._taskbar_visible((0, 1438, 2560, 1486), self.monitor))
        for y in (1438, 1406, 1392, -46):
            self.assertTrue(tray._taskbar_visible((0, y, 2560, y + 48), self.monitor, auto_hide=True))
        self.assertFalse(tray._taskbar_visible((0, 1440, 2560, 1488), self.monitor, auto_hide=True))
        self.assertFalse(tray._taskbar_visible(self.bar, self.monitor, self.monitor, auto_hide=True))
        self.assertFalse(tray._taskbar_visible((0, -20, 2560, 28), self.monitor))
        self.assertFalse(tray._taskbar_visible(self.bar, self.monitor, self.monitor))
        self.assertTrue(tray._taskbar_visible(self.bar, self.monitor, (-1920, 0, 0, 1080)))
        self.assertTrue(tray._taskbar_visible(self.bar, self.monitor))

    def test_neighbours_and_no_room(self):
        siblings = [(906, 1392, 1479, 1440), (2145, 1392, 2281, 1440)]
        self.assertEqual(tray._taskbar_gap(self.bar, self.notify, siblings, 3.15), (1988, 1392, 151, 48))
        siblings.append((906, 1392, 2070, 1440))
        self.assertIsNone(tray._taskbar_gap(self.bar, self.notify, siblings, 3.15))

    def test_negative_origin_and_stale_tray(self):
        bar = (-1920, 0, 0, 60)
        self.assertIsNone(tray._taskbar_gap(bar, self.notify, [], 3.15))
        self.assertEqual(tray._taskbar_gap(bar, (-240, 0, 0, 60), [], 3.15), (-435, 0, 189, 60))

    def test_display_change_and_reposition_after_explorer_moves_widget(self):
        widget = tray.Tray(None, None, None, None)
        widget.recreate = 0xC000
        widget.widget_hwnd, widget.taskbar_hwnd = 99, 11
        with patch.object(tray, "gui") as gui, patch.object(widget, "_ensure_fonts"), \
                patch.object(tray, "_find_taskbar_slot", return_value=(11, 1600, 0, 140, 48)):
            gui.GetWindow.return_value = 0
            gui.GetWindowRect.return_value = (1500, 1032, 1640, 1080)
            gui.ClientToScreen.return_value = (1600, 1032)
            widget._ensure_widget()
            gui.SetWindowPos.assert_called_once()
            widget.dispatch(1, tray.wc.WM_DISPLAYCHANGE, 0, 0)
            gui.DestroyWindow.assert_called_once_with(99)
            self.assertIsNone(widget.widget_hwnd)

    def test_background_covers_correctly_positioned_widget(self):
        widget = tray.Tray(None, None, None, None)
        widget.widget_hwnd, widget.taskbar_hwnd = 99, 11
        with patch.object(tray, "gui") as gui, patch.object(widget, "_ensure_fonts"), \
                patch.object(tray, "_find_taskbar_slot", return_value=(11, 1600, 0, 140, 48)):
            gui.GetWindowRect.return_value = (1600, 1032, 1740, 1080)
            gui.ClientToScreen.return_value = (1600, 1032)
            gui.GetWindow.side_effect = [15, 16, 15, 0]
            gui.GetClassName.side_effect = ["OtherWidget", tray._TASKBAR_BRIDGE, "OtherWidget"]
            widget._ensure_widget()
            widget._ensure_widget()
            gui.SetWindowPos.assert_called_once_with(
                99, tray.wc.HWND_TOP, 1600, 0, 140, 48, tray.wc.SWP_NOACTIVATE | tray.wc.SWP_SHOWWINDOW
            )
