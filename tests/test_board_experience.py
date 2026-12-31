"""待办主清单的高频体验回归；仅离屏 Qt 和临时库。"""
import os
from unittest.mock import patch
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from test_integration import Integration


class TestBoardExperience(unittest.TestCase):
    setUpClass = classmethod(Integration.setUpClass.__func__)
    setUp = Integration.setUp
    tearDown = Integration.tearDown

    def test_literal_search_filters_and_clear(self):
        w = self.w
        work = w.service.add('完成 50% 配置', note='核对分支_', category='工作')
        personal = w.service.add('记账 50 元', category='生活')
        w._show_board_filters()
        w.board_filter.search.setText('%')
        w.board_filter.apply()
        self.assertEqual(set(w._rows), {work.id})
        self.assertEqual(w.board_filter.result.text(), '1 项')
        w.board_filter.search.setText('_')
        w.board_filter.apply()
        self.assertEqual(set(w._rows), {work.id})
        w.board_filter.category.set_current_text('生活', emit_signal=True)
        self.assertFalse(w._rows)
        self.assertIn('没有匹配', w.empty_label.text())
        w.board_filter.close_filters()
        self.assertFalse(w.board.filtered)
        self.assertEqual(set(w._rows), {work.id, personal.id})

    def test_add_outside_filter_then_clear_without_losing_input(self):
        w = self.w
        w._show_board_filters()
        w.board_filter.category.set_current_text('工作', emit_signal=True)
        task = w.service.add('新任务', category='生活')
        self.assertNotIn(task.id, w._rows)
        self.assertIn('不符合当前筛选', w.board_feedback.text())
        w.todo_input.setText('保留这条草稿')
        w.board_feedback_btn.click()
        self.assertIn(task.id, w._rows)
        self.assertEqual(w.todo_input.text(), '保留这条草稿')

    def test_filtered_archive_requires_explicit_all_scope(self):
        w = self.w
        work = w.service.add('工作一', category='工作')
        personal = w.service.add('生活一', category='生活')
        w.service.toggle(work.id)
        w.service.toggle(personal.id)
        w._show_board_filters()
        w.board_filter.category.set_current_text('工作', emit_signal=True)
        self.assertEqual(set(w._rows), {work.id})
        self.assertIn('全部', w.archive_done_btn.text())
        with patch('src.main_window.sheets.ask', return_value=False) as confirm:
            w._archive_all_completed()
        self.assertIn('当前筛选未显示', confirm.call_args.args[2])
        self.assertFalse(self.db.get_todo(work.id).is_archived)
        with patch('src.main_window.sheets.ask', return_value=True):
            w._archive_all_completed()
        self.assertTrue(self.db.get_todo(work.id).is_archived)
        self.assertTrue(self.db.get_todo(personal.id).is_archived)
        w.board_feedback_btn.click()
        context = w.inline_review.capture_context()
        self.assertEqual(w.pages.currentIndex(), 1)
        self.assertEqual((context.range_index, context.status_filter), (3, 'archived'))

    def test_size_draft_survives_other_settings_and_saves_effective_size(self):
        w = self.w
        w.open_settings_window()
        settings = w.settings_win.content
        settings.width_spin.setValue(720)
        settings.height_spin.setValue(810)
        settings._on_theme_changed(1)
        self.assertEqual((settings.width_spin.value(), settings.height_spin.value()), (720, 810))
        self.assertIn('尚未应用', settings.size_hint.text())
        settings._on_apply_size()
        self.assertNotIn('尚未应用', settings.size_hint.text())
        self.assertEqual((w.settings.width, w.settings.height), (w.width(), w.height()))
        self.assertTrue(w._flush_settings())
        saved = self.db.load_settings()
        self.assertEqual((saved.width, saved.height), (w.width(), w.height()))

    def test_current_data_location_and_open_failure(self):
        w = self.w
        self.assertIn('核对数据目录', w.empty_label.text())
        w.open_settings_window()
        settings = w.settings_win.content
        self.assertIn(str(self.db.db_path), settings.data_path_label.text())
        with patch('src.main_window.os.startfile', side_effect=OSError()), patch.object(w, '_show_error') as error:
            settings._open_data_dir()
        error.assert_called_once()
        self.assertIn('无法打开当前数据目录', error.call_args.args[0])


# 避免 unittest discover 重复运行导入的集成用例。
del Integration
