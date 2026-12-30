"""Automated unit & live Win11 25H2 pixel-level verification tests."""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.database import TodoDatabase
from src.models import AppSettings
from src.win32_layer import (
    IS_WINDOWS,
    DesktopLayerController,
    discover_desktop_shell,
    gdi32,
    get_window_screen_rect,
    parse_hotkey_string,
    user32,
)


def _print_window_pixel(target_hwnd: int, x: int, y: int):
    rc = get_window_screen_rect(target_hwnd)
    if not rc:
        return None
    hdc_src = user32.GetWindowDC(target_hwnd)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_src)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_src, rc[2], rc[3])
    old = gdi32.SelectObject(hdc_mem, hbmp)
    ok = user32.PrintWindow(target_hwnd, hdc_mem, 2)
    col = gdi32.GetPixel(hdc_mem, x, y)
    gdi32.SelectObject(hdc_mem, old)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(target_hwnd, hdc_src)
    return (ok, col & 0xFF, (col >> 8) & 0xFF, (col >> 16) & 0xFF)


class TestTodoDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_todo.db"
        self.db = TodoDatabase(self.db_path)

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_add_auto_timestamp_complete_archive_and_restore(self) -> None:
        item = self.db.add_todo("完成季度项目复盘", note="补充数据图表", category="工作", priority=2)
        self.assertIsNotNone(item.id)
        self.assertEqual(item.status, "active")
        self.assertEqual(len(item.created_at), 19)

        done = self.db.toggle_complete(item.id)
        self.assertEqual(done.status, "completed")
        self.assertIsNotNone(done.completed_at)

        self.assertEqual(self.db.archive_all_completed(), 1)
        fetched = self.db.get_todo(item.id)
        self.assertEqual(fetched.status, "archived")
        self.assertIsNotNone(fetched.archived_at)

        restored = self.db.restore_todo(item.id, to_status="active")
        self.assertEqual(restored.status, "active")
        self.assertIsNone(restored.archived_at)

    def test_review_analytics_calendar_summary_and_markdown_export(self) -> None:
        t1 = self.db.add_todo("设计 Apple 玻璃 UI", category="工作", priority=1)
        self.db.add_todo("阅读架构文档", category="学习", priority=0)
        self.db.toggle_complete(t1.id)
        self.db.archive_todo(t1.id)
        self.db.save_review_note("day", t1.created_date(), "今天专注度很高！")

        review = self.db.get_review_data()
        self.assertEqual(review["stats"]["total"], 2)
        self.assertEqual(review["stats"]["archived"], 1)
        self.assertAlmostEqual(review["stats"]["completion_rate"], 50.0)

        now = datetime.now()
        cal_summary = self.db.get_month_day_summary(now.year, now.month)
        self.assertIn(t1.created_date(), cal_summary)
        info = cal_summary[t1.created_date()]
        self.assertEqual(info["total"], 2)
        self.assertEqual(info["finished"], 1)
        self.assertTrue(info["has_note"])

        md = self.db.export_review_markdown(range_label="测试复盘", reflection_key=t1.created_date(), include_reflection=True)
        self.assertIn("设计 Apple 玻璃 UI", md)
        self.assertIn("今天专注度很高！", md)

    def test_settings_persistence(self) -> None:
        s = AppSettings(
            opacity=0.72,
            corner_radius=24,
            theme="dark",
            always_on_top=False,
            desktop_layer="below_icons",
            width=450,
            height=640,
            pos_x=120,
            pos_y=80,
        )
        self.db.save_settings(s)
        loaded = self.db.load_settings()
        self.assertEqual(loaded.opacity, 0.72)
        self.assertEqual(loaded.theme, "dark")
        self.assertFalse(loaded.always_on_top)
        self.assertEqual(loaded.desktop_layer, "below_icons")


class TestWin32LayerAndMirror(unittest.TestCase):
    def test_hotkey_parser(self) -> None:
        if not IS_WINDOWS:
            self.skipTest("Windows only")
        parsed = parse_hotkey_string("Ctrl+Alt+T")
        self.assertIsNotNone(parsed)
        mods, vk = parsed
        self.assertEqual(vk, ord("T"))
        self.assertTrue(mods & 0x0002)
        self.assertTrue(mods & 0x0001)

    @unittest.skipUnless(os.getenv('TODO_LIVE_DESKTOP') == '1' and os.getenv('QT_QPA_PLATFORM') == 'windows', '仅在获得当次许可后单独运行真实桌面测试')
    def test_shell_discovery(self) -> None:
        if not IS_WINDOWS:
            self.skipTest("Windows only")
        handles = discover_desktop_shell()
        self.assertNotEqual(handles.progman, 0)
        self.assertNotEqual(handles.defview, 0)

    @unittest.skipUnless(os.getenv('TODO_LIVE_DESKTOP') == '1' and os.getenv('QT_QPA_PLATFORM') == 'windows', '仅在获得当次许可后单独运行真实桌面测试')
    def test_live_below_icons_and_recovery_pixels(self) -> None:
        """Verify below_icons renders visibly inside Progman AND returning to above_icons/topmost stays 100% intact."""
        if not IS_WINDOWS:
            self.skipTest("Windows only")
        from PyQt6.QtWidgets import QApplication
        from src.main_window import FloatingTodoWindow

        app = QApplication.instance() or QApplication([])
        def pump(ms=220):
            end = time.time() + ms / 1000.0
            while time.time() < end:
                app.processEvents()
                time.sleep(0.015)
            app.processEvents()

        with tempfile.TemporaryDirectory() as td:
            db = TodoDatabase(Path(td) / "live.db")
            db.add_todo("验证桌面层级切换不消失", category="工作", priority=2)

            win = FloatingTodoWindow(db, ROOT)
            try:
                win.move(480, 160)
                win.show()
                pump(120)
                win._init_win32_hooks()
                pump(180)

                handles = discover_desktop_shell()
                GA_PARENT = 1
                GW_HWNDNEXT = 2
                GW_OWNER = 4
                desktop = int(user32.GetDesktopWindow() or 0)

                main_hwnd = int(win.winId())
                # 1. Initial topmost mode
                self.assertEqual(win._layer_ctrl.current_mode, "topmost")
                self.assertEqual(int(user32.GetAncestor(main_hwnd, GA_PARENT) or 0), desktop)
                self.assertTrue(win.isVisible())
                # 只给本测试的窗口发送热键消息，不向其他程序模拟按键。
                win._hide_to_tray()
                self.assertFalse(win.isVisible())
                self.assertTrue(user32.PostMessageW(ctypes.c_void_p(main_hwnd), 0x0312, 0x544F, 0))
                pump(230)
                self.assertTrue(win.isVisible())

                # 2. Switch to below_icons -> mirror MUST be embedded right behind SHELLDLL_DefView AND visible!
                win._set_layer_preset(False, "below_icons")
                pump(220)

                self.assertEqual(win._layer_ctrl.current_mode, "below_icons")
                mirror_hwnd = int(win._desktop_mirror.winId())
                self.assertTrue(win._desktop_mirror.isVisible())
                self.assertFalse(win.isVisible())

                expected_parent = handles.progman if handles.is_raised_desktop else handles.workerw
                self.assertEqual(int(user32.GetAncestor(mirror_hwnd, GA_PARENT) or 0), expected_parent)
                if handles.is_raised_desktop:
                    self.assertEqual(int(user32.GetWindow(handles.defview, GW_HWNDNEXT) or 0), mirror_hwnd)

                # Verify mirror's own PrintWindow is NOT blank black (0,0,0)
                own_px = _print_window_pixel(mirror_hwnd, 120, 120)
                self.assertIsNotNone(own_px)
                self.assertEqual(own_px[0], 1)
                self.assertNotEqual(own_px[1:], (0, 0, 0), "Mirror surface must not be blank!")

                # 主动隐藏不是镜像丢失。跨过两次原检查周期后仍应保持隐藏。
                win._hide_to_tray()
                pump(10200)
                self.assertFalse(win._desktop_mirror.isVisible())
                self.assertFalse(win.isVisible())
                self.assertFalse(win._watchdog_timer.isActive())
                win._toggle_show_hide()
                pump(260)
                self.assertTrue(win._desktop_mirror.isVisible())
                # 3. Switch back to above_icons -> main window returns intact & owned by desktop host
                win._set_layer_preset(False, "above_icons")
                pump(260)

                self.assertEqual(win._layer_ctrl.current_mode, "above_icons")
                self.assertFalse(win._desktop_mirror.isVisible())
                self.assertTrue(win.isVisible())
                self.assertEqual(int(user32.GetAncestor(main_hwnd, GA_PARENT) or 0), desktop)
                self.assertEqual(int(user32.GetWindow(main_hwnd, GW_OWNER) or 0), handles.defview_host)

                # 4. Switch back to topmost and verify live window pixel is painted Apple Blue (NOT blank frosted glass!)
                win._set_layer_preset(True, "above_icons")
                pump(240)
                self.assertEqual(win._layer_ctrl.current_mode, "topmost")
                # Sample solid blue interior corner of the '+' button (away from the white '+' center glyph)
                btn_pt = win.add_btn.mapToGlobal(win.add_btn.rect().topLeft())
                pm = app.primaryScreen().grabWindow(0, btn_pt.x() + 6, btn_pt.y() + 6, 1, 1)
                col = pm.toImage().pixelColor(0, 0)
                self.assertGreater(col.blue(), 180, f"Expected painted Apple Blue button, got RGB=({col.red()},{col.green()},{col.blue()})")
                self.assertLess(col.red(), 60, f"Expected painted Apple Blue button, got RGB=({col.red()},{col.green()},{col.blue()})")
            finally:
                win._quit_app()
                pump(50)


if __name__ == "__main__":
    unittest.main(verbosity=2)
