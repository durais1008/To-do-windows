"""几何回归：模拟显示器和 GetWindowRect，不显示窗口，不调用桌面层。"""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PyQt6.QtCore import QMargins, QPoint, QRect, QSize, Qt
from PyQt6.QtGui import QGuiApplication, QScreen
from PyQt6.QtWidgets import QApplication, QWidget

from src import window_geometry as geometry


def _screen(bounds, work, scale):
    screen = Mock(spec=QScreen)
    screen.geometry.return_value = bounds
    screen.availableGeometry.return_value = work
    screen.devicePixelRatio.return_value = scale
    return screen


class GeometryMath(unittest.TestCase):
    def test_only_local_offsets_and_sizes_scale(self):
        cases = [
            (QPoint(-2560, -600), QRect(-2480, -480, 321, 203), 1.5, (-2440, -420, 482, 305)),
            (QPoint(1920, 400), QRect(2000, 420, 200, 160), 1.25, (2020, 425, 250, 200)),
            (QPoint(600, -2160), QRect(590, -2200, 160, 80), 2.0, (580, -2240, 320, 160)),
        ]
        for origin, rect, scale, expected in cases:
            with self.subTest(origin=origin):
                self.assertEqual(geometry._screen_pixels(rect, origin, scale), expected)

    def test_fit_is_idempotent_including_exact_edges_and_collapsed_height(self):
        work = QRect(-1280, -740, 1240, 720)
        for x in (-4000, -1280, -340, 0):
            for y in (-1000, -740, -66, 100):
                desired = QRect(x, y, 300, 46)
                limits = work, QSize(300, 46), QSize(1600, 1000)
                fitted = geometry._fit_rect(desired, *limits)
                self.assertTrue(work.contains(fitted))
                self.assertEqual(fitted.size(), desired.size())
                self.assertEqual(geometry._fit_rect(fitted, *limits), fitted)
        self.assertEqual(fitted.bottomRight(), work.bottomRight())


class WindowGeometry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QWidget(None, Qt.WindowType.FramelessWindowHint)
        self.primary = _screen(QRect(0, 0, 1920, 1080), QRect(0, 32, 1920, 1048), 1.0)
        # 2560 像素宽的左屏缩放后仅占 1707 个逻辑单位，和主屏之间有空隙。
        self.left = _screen(QRect(-2560, -300, 1707, 960), QRect(-2520, -300, 1667, 920), 1.5)
        self.screens = [self.primary, self.left]
        screens = patch.object(QGuiApplication, 'screens', return_value=self.screens)
        screens.start()
        self.addCleanup(screens.stop)

    def test_restore_prefers_saved_monitor_not_default_and_does_not_mutate(self):
        desired = QRect(-2560, 400, 480, 360)
        self.assertEqual(geometry.fit_window(self.window, desired), QRect(-2520, 260, 480, 360))
        self.assertEqual(desired, QRect(-2560, 400, 480, 360))
        self.assertIsNone(self.window.windowHandle())

    def test_center_in_gap_but_partial_overlap_retains_monitor(self):
        desired = QRect(-920, -350, 400, 600)
        self.assertEqual(geometry.fit_window(self.window, desired), QRect(-1253, -300, 400, 600))

    def test_current_screen_in_gap_then_disconnection(self):
        desired = QRect(-750, -600, 300, 460)
        with patch.object(self.window, 'screen', return_value=self.left):
            fitted = geometry.fit_window(self.window, desired, anchor=None)
            self.assertEqual(fitted, QRect(-1153, -300, 300, 460))
            self.screens.remove(self.left)
            self.assertEqual(geometry.fit_window(self.window, fitted), QRect(0, 32, 300, 460))
            self.screens.clear()
            self.assertEqual(geometry.fit_window(self.window, fitted), fitted)

    def test_child_anchor_keeps_popup_on_owners_monitor(self):
        owner = QWidget(None, Qt.WindowType.FramelessWindowHint)
        owner.setGeometry(-1400, 200, 480, 380)
        anchor = QWidget(owner)
        anchor.setGeometry(380, 300, 80, 28)
        self.window.setFixedSize(376, 346)
        fitted = geometry.fit_window(self.window, QRect(50, 500, 300, 250), anchor=anchor)
        self.assertEqual(fitted, QRect(-1229, 274, 376, 346))

    def test_resizable_window_with_frame_and_size_limits(self):
        self.window.setMinimumSize(300, 380)
        self.window.setMaximumWidth(700)
        handle = Mock()
        handle.frameMargins.return_value = QMargins(8, 32, 8, 8)
        with patch.object(self.window, 'windowHandle', return_value=handle):
            fitted = geometry.fit_window(self.window, QRect(1600, -80, 900, 1400))
            self.assertEqual(fitted, QRect(1212, 64, 700, 1008))
            self.assertTrue(self.primary.availableGeometry().contains(fitted.marginsAdded(handle.frameMargins())))

    def test_oversize_fixed_title_and_left_edge_remain_reachable(self):
        self.window.setFixedSize(376, 346)
        self.primary.availableGeometry.return_value = QRect(40, 32, 300, 240)
        fitted = geometry.fit_window(self.window, QRect(-20, 900, 376, 346))
        self.assertEqual(fitted, QRect(40, 32, 376, 346))

    def test_mirror_uses_native_rect_without_recomputing_sizes(self):
        exact = (-2351, -211, 479, 601)
        # 模拟已经布局完成并隐藏的主窗，不触发实际的 show()。
        with (patch.object(QGuiApplication, 'platformName', return_value='windows'),
              patch.object(self.window, 'testAttribute', return_value=False),
              patch.object(self.window, 'effectiveWinId', return_value=123),
              patch.object(geometry, 'get_window_screen_rect', return_value=exact) as read_rect):
            self.assertEqual(geometry.mirror_rect(self.window), exact)
            read_rect.assert_called_once_with(123)

    def test_pending_hidden_window_does_not_use_stale_hwnd_or_work_area_origin(self):
        self.window.setGeometry(-2400, -200, 480, 400)
        with (patch.object(QGuiApplication, 'platformName', return_value='windows'),
              patch.object(self.window, 'effectiveWinId', return_value=123),
              patch.object(geometry, 'get_window_screen_rect') as read_rect):
            self.assertEqual(geometry.mirror_rect(self.window), (-2320, -150, 720, 600))
            read_rect.assert_not_called()

    def test_failed_native_read_uses_target_screen_not_widget_scale(self):
        self.window.setGeometry(-2400, -200, 480, 400)
        with (patch.object(QGuiApplication, 'platformName', return_value='windows'),
              patch.object(self.window, 'isVisible', return_value=True),
              patch.object(self.window, 'effectiveWinId', return_value=123),
              patch.object(geometry, 'get_window_screen_rect', side_effect=[None, (5, 10, 0, 0)])):
            for _ in range(2):
                self.assertEqual(geometry.mirror_rect(self.window), (-2320, -150, 720, 600))

    def test_offscreen_mirror_does_not_create_a_handle_or_read_win32(self):
        self.window.setGeometry(20, 80, 450, 520)
        with patch.object(geometry, 'get_window_screen_rect') as read_rect:
            self.assertEqual(geometry.mirror_rect(self.window), (20, 80, 450, 520))
            read_rect.assert_not_called()
        self.assertIsNone(self.window.windowHandle())


if __name__ == '__main__':
    unittest.main()
