"""界面和服务联测，使用临时目录，不写系统设置。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timedelta

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import QCoreApplication, QEvent, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from src.database import TodoDatabase
from src.main_window import FloatingTodoWindow
from src.widgets.todo_row import TodoRowWidget


class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = TodoDatabase(self.root / 'data' / 'test.db')
        self.w = FloatingTodoWindow(self.db, self.root)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        with patch.object(QApplication, 'quit'):
            self.w._quit_app()
        for obj in (self.w.review_win, self.w.settings_win, self.w._desktop_mirror, self.w._menu, self.w):
            if obj:
                obj.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.temp.cleanup()

    def test_single_update_and_recycle(self):
        w = self.w
        self.assertIsNone(w.inline_review)
        self.assertIsNone(w.review_win)
        # 设置不再是主窗一级页签，只通过「⋯」菜单/托盘打开独立窗口。
        self.assertFalse(hasattr(w, 'inline_settings'))
        self.assertIsNone(w.settings_win)
        self.assertFalse(w._watchdog_timer.isActive())
        w.todo_input.setText('先做这个')
        w.add_btn.click()
        other = w._rows[1]
        task = w.service.add('再做这个', priority=2)
        w._on_inline_rename(task.id, '改名')
        self.assertIs(w._rows[1], other)
        self.assertEqual(w.todo_list_layout.itemAt(0).widget().item.id, task.id)
        w._rows[task.id].check_btn.click()
        self.assertTrue(w._rows[task.id].item.is_completed)
        w.service.archive_completed()
        w.service.delete(task.id)
        self.assertEqual(self.db.get_review_data()['stats']['total'], 1)
        self.assertEqual(self.db.trash()[0].id, task.id)
        w.undo_btn.click()
        self.assertTrue(self.db.get_todo(task.id).is_archived)
        self.assertTrue(self.db.get_todo(task.id).is_completed)
        self.assertFalse(self.db.trash())
        self.assertIs(w._rows[1], other)

    def test_actions_fit_default_size(self):
        w = self.w
        item = w.service.add('工作任务及相关说明' * 3, category='工作', priority=2)
        w.service.toggle(item.id)
        QTest.qWait(100)
        row = w._rows[item.id]
        viewport = w.todo_scroll.viewport()
        right = row.del_btn.mapTo(viewport, row.del_btn.rect().topRight()).x()
        self.assertLess(right, viewport.width())
        self.assertGreater(row.title_label.width(), 80)

    def test_real_ui_export_edit_and_undo(self):
        w = self.w
        task = w.service.add('编辑前', category='工作')
        w._open_edit_dialog(task.id)
        dlg = w._edit_dialog
        dlg.title_input.setText('编辑后')
        dlg.note_edit.setPlainText('明天核对')
        dlg._on_save()
        self.assertFalse(dlg.isVisible())
        self.assertEqual(self.db.get_todo(task.id).note, '明天核对')
        w.service.archive(task.id)
        w.service.add('私人事项', category='生活')
        w.open_review_window()
        panel = w.review_win.content
        panel.cat_drop.set_current_text('工作', emit_signal=True)
        panel.reflection_edit.setPlainText('验证复盘')
        target = self.root / '工作报告.md'
        with patch('src.widgets.review_panel.QFileDialog.getSaveFileName', return_value=(str(target), '')):
            panel._export_markdown(include_reflection=True)
        for _ in range(300):
            if not panel.export_in_progress():
                break
            QTest.qWait(10)
        self.assertFalse(panel.export_in_progress())
        text = target.read_text(encoding='utf-8')
        self.assertIn('编辑后', text)
        self.assertIn('验证复盘', text)
        self.assertIn('- [ ]', text)
        self.assertNotIn('私人事项', text)
        self.assertEqual(self.db.get_review_data()['stats']['completion_rate'], 0)

    def test_restore_and_next_start(self):
        w = self.w
        item = w.service.add('第一次')
        w.service.toggle(item.id)
        snapshot = self.db.backup()
        w.service.update(item.id, title='第二次')
        before = self.db.restore_backup(snapshot)
        self.assertEqual(self.db.get_todo(item.id).title, '第一次')
        self.assertTrue(before.is_file())
        self.db.restore_backup(before)
        self.assertEqual(self.db.get_todo(item.id).title, '第二次')
        again = TodoDatabase(self.db.db_path)
        try:
            self.assertEqual(again.get_todo(item.id).title,'第二次')
            self.assertEqual(again.get_review_data()['stats']['done_count'],1)
        finally:
            again.close()

    def test_rollover_and_history(self):
        w = self.w
        w.settings.auto_archive_days = 1
        day = datetime.now().date() - timedelta(days=1)
        with patch('src.database.now_str', return_value=f'{day} 01:00:00'):
            x = w.service.add('昨天做完')
            w.service.toggle(x.id)
            y = w.service.add('今天做完')
        w._today = day
        w._check_date()
        self.assertNotIn(x.id, w._rows)
        w.service.toggle(y.id)
        w.service.toggle(y.id)
        today = datetime.now().date().isoformat()
        data = self.db.get_review_data(date_from=today, date_to=today)
        self.assertEqual(data['stats']['created_count'],0)
        self.assertEqual(data['stats']['done_count'],1)
        self.assertIn('今天做完',self.db.export_review_markdown(date_from=today))
        self.assertTrue(w._day_timer.isActive())

    def test_lifecycle_and_page_limit(self):
        w = self.w
        for i in range(63):
            self.db.add_todo(f'item {i}')
        w._on_tab_changed(1)
        QTest.qWait(280)
        panel = w.inline_review
        self.assertLessEqual(len(panel.findChildren(TodoRowWidget)),50)
        w._on_tab_changed(0)
        QTest.qWait(260)
        # 切页结束后不能残留过渡层：既不留下离屏快照，也不挂着 opacity effect。
        self.assertIsNone(w.pages._fade_page)
        self.assertIsNone(w.pages._fade_anim)
        for i in range(w.pages.count()):
            self.assertIsNone(w.pages.widget(i).graphicsEffect())
        w.open_settings_window()
        w.open_review_window()
        pair = (w.settings_win,w.review_win)
        w.settings_win.content.opacity_slider.setValue(65)
        self.assertEqual(w.settings.opacity,0.65)
        self.assertEqual(w.settings_win.content.opacity_slider.value(),65)
        QTest.qWait(340)
        self.assertEqual(self.db.load_settings().opacity,0.65)
        n = len(w.findChildren(QTimer))
        for _ in range(20):
            w.settings_win.hide()
            w.review_win.hide()
            w.open_settings_window()
            w.open_review_window()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertEqual((w.settings_win,w.review_win),pair)
        self.assertEqual(len(w.findChildren(QTimer)),n)
        self.assertLessEqual(len(w.review_win.content.findChildren(TodoRowWidget)),50)

    def test_settings_error_and_mirror_hidden(self):
        w = self.w
        w.open_settings_window()
        with patch('src.main_window.set_launch_at_startup', return_value=False), patch.object(w,'_show_error') as error:
            w.settings_win.content._on_startup_toggled(True)
            self.assertTrue(error.called)
            self.assertFalse(w.settings.launch_at_startup)
        w.settings.always_on_top = False
        w.settings.desktop_layer = 'below_icons'
        w._watchdog_timer.start(5000)
        w._queue_mirror()
        w._hide_to_tray()
        self.assertFalse(w._mirror_timer.isActive())
        self.assertFalse(w._watchdog_timer.isActive())
        with patch.object(w,'_sync_desktop_mirror') as sync:
            w._on_periodic_check()
            w._update_mirror()
            sync.assert_not_called()
        self.assertFalse(w.isVisible())


if __name__ == '__main__':
    unittest.main()
