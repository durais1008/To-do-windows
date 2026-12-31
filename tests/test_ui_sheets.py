"""圆角弹层与按钮层级的回归测试。

锁定：
- 应用内不再调用 QMessageBox（原生直角窗口），统一走自绘圆角 GlassSheet；
- 菜单通过 glass_menu 变成透明底无边框，圆角才会真正裁切；
- 主窗口的强调色只留给最高频的「添加」动作。
"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QMenu

from src import theme
from src.ui import motion
from src.widgets import sheets
from src.widgets.glass_menu import glass_menu
from src.widgets.sheets import GlassSheet, MessageSheet


class SheetAppearance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_sheet_is_frameless_and_translucent(self):
        sheet = GlassSheet(None, theme.LIGHT_PALETTE, '标题')
        self.addCleanup(sheet.deleteLater)
        self.assertTrue(sheet.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertTrue(sheet.windowFlags() & Qt.WindowType.FramelessWindowHint)
        self.assertTrue(sheet.windowFlags() & Qt.WindowType.Dialog)
        self.assertTrue(sheet.isModal())

    def test_message_buttons_use_global_styles(self):
        sheet = MessageSheet(None, theme.DARK_PALETTE, '确认覆盖', '已有同名文件', ok='覆盖', cancel='取消', danger=True)
        self.addCleanup(sheet.deleteLater)
        self.assertEqual(sheet.ok_btn.objectName(), 'DangerBtn')

        plain = MessageSheet(None, theme.LIGHT_PALETTE, '提示', '内容')
        self.addCleanup(plain.deleteLater)
        self.assertEqual(plain.ok_btn.objectName(), 'PrimaryBtn')

    def test_danger_style_has_pressed_feedback(self):
        qss = theme.build_stylesheet(theme.LIGHT_PALETTE)
        self.assertIn('QPushButton#DangerBtn', qss)
        self.assertIn('QPushButton#DangerBtn:pressed', qss)

    def test_ask_and_alert_map_dialog_result(self):
        with patch.object(MessageSheet, 'exec', return_value=QDialog.DialogCode.Accepted):
            self.assertTrue(sheets.ask(None, 't', 'm'))
        with patch.object(MessageSheet, 'exec', return_value=QDialog.DialogCode.Rejected):
            self.assertFalse(sheets.ask(None, 't', 'm'))

    def test_glass_menu_is_translucent_rounded(self):
        menu = glass_menu(QMenu(), theme.LIGHT_PALETTE)
        self.addCleanup(menu.deleteLater)
        self.assertTrue(menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertTrue(menu.windowFlags() & Qt.WindowType.FramelessWindowHint)
        self.assertIn('border-radius', menu.styleSheet())

    def test_no_native_message_boxes_left_in_source(self):
        pattern = re.compile(r'QMessageBox\s*\.')
        offenders = []
        for path in (ROOT / 'src').rglob('*.py'):
            for line in path.read_text(encoding='utf-8').splitlines():
                if pattern.search(line):
                    offenders.append(f'{path.name}: {line.strip()}')
        self.assertEqual(offenders, [], f'请改用 sheets.ask / sheets.alert: {offenders}')


class ButtonHierarchy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_top_level_navigation_keeps_only_daily_views(self):
        from src.database import TodoDatabase
        from src.main_window import FloatingTodoWindow

        with tempfile.TemporaryDirectory() as tmp:
            db = TodoDatabase(Path(tmp) / 'nav.db')
            win = FloatingTodoWindow(db, Path(tmp))
            try:
                labels = list(win.tab_seg._labels)
                self.assertEqual(len(labels), 2)
                self.assertTrue(labels[0].startswith('待办'))
                self.assertTrue(labels[1].startswith('归档复盘'))
                # 低点击频率的「设置」不再占用一级分段，也不再有第三页。
                self.assertEqual(win.pages.count(), 2)
                self.assertFalse(any('设置' in label for label in labels))
                # 入口仍保留在「⋯」更多菜单与托盘菜单里。
                more = [a.text() for a in win._menu.actions()]
                self.assertIn('打开偏好设置…', more)
            finally:
                with patch('PyQt6.QtWidgets.QApplication.quit'):
                    win._closing = True
                    win._stop_background_timers()
                    win.hide()
                    db.close()
                win.deleteLater()

    def test_main_window_accent_reserved_for_add(self):
        from src.database import TodoDatabase
        from src.main_window import FloatingTodoWindow

        with tempfile.TemporaryDirectory() as tmp:
            db = TodoDatabase(Path(tmp) / 'ui.db')
            win = FloatingTodoWindow(db, Path(tmp))
            try:
                # 批量归档是低频动作，不再抢「＋」的强调色。
                self.assertEqual(win.archive_done_btn.objectName(), 'SoftBtn')
                self.assertEqual(win.add_btn.objectName(), 'ShellSend')
                # 底栏不再重复放透明度加减与复盘按钮（设置/分段里已有正式入口）。
                for removed in ('op_minus_btn', 'op_plus_btn', 'quick_review_btn'):
                    self.assertFalse(hasattr(win, removed))
            finally:
                with patch('PyQt6.QtWidgets.QApplication.quit'):
                    win._closing = True
                    for timer in (win._day_timer, win._save_timer, win._backup_timer,
                                  win._review_timer, win._screen_timer):
                        timer.stop()
                    win.hide()
                    db.close()
                win.deleteLater()


class FooterAndCollapse(unittest.TestCase):
    """主窗底栏不能被圆角/缩放提示裁切重叠；折叠动效不能空白闪一下。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        from src.database import TodoDatabase
        from src.main_window import FloatingTodoWindow

        self._tmp = tempfile.TemporaryDirectory()
        self.db = TodoDatabase(Path(self._tmp.name) / 'footer.db')
        self.win = FloatingTodoWindow(self.db, Path(self._tmp.name))
        self.win.show()
        self.win.resize(392, 600)
        for _ in range(4):
            QApplication.processEvents()

    def tearDown(self):
        with patch('PyQt6.QtWidgets.QApplication.quit'):
            self.win._closing = True
            self.win._stop_background_timers()
            self.win.hide()
            self.db.close()
        self.win.deleteLater()
        QApplication.processEvents()
        self._tmp.cleanup()

    def test_footer_labels_fit_inside_rounded_window(self):
        # 底栏现在只保留层级状态徽标；透明度百分比已收进设置。
        self.assertFalse(hasattr(self.win, 'op_label'))
        for label in (self.win.status_badge,):
            self.assertGreaterEqual(label.height(), 15, label.objectName())
            bottom = label.mapTo(self.win, QPoint(0, label.height())).y()
            self.assertLessEqual(bottom, self.win.height() - 9, label.objectName())
        right_edge = self.win.status_badge.mapTo(self.win, QPoint(self.win.status_badge.width(), 0)).x()
        self.assertLessEqual(right_edge, self.win.width() - 16)

    def test_collapse_keeps_content_during_animation(self):
        motion.motion_enabled(force=True)
        self.win._toggle_collapse(animate=True)
        self.assertTrue(self.win._collapsed)
        # 收起过程中内容还在，不用“先整块消失再缩壳”
        self.assertFalse(self.win.body_widget.isHidden())
        QTest.qWait(motion.MOVE + 80)
        self.assertTrue(self.win.body_widget.isHidden())
        self.assertEqual(self.win.height(), 46)
        # 展开一开始就露出内容，不用先长出一条空白壳
        self.win._toggle_collapse(animate=True)
        self.assertFalse(self.win.body_widget.isHidden())
        QTest.qWait(motion.MOVE + 80)
        self.assertFalse(self.win._collapsed)
        self.assertFalse(self.win.body_widget.isHidden())

    def test_collapse_without_animation_snaps(self):
        self.win._toggle_collapse(animate=False)
        self.assertTrue(self.win.body_widget.isHidden())
        self.win._toggle_collapse(animate=False)
        self.assertFalse(self.win.body_widget.isHidden())
        self.assertFalse(self.win._collapsed)


if __name__ == '__main__':
    unittest.main()
