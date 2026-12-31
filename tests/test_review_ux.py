"""Offscreen regressions for review navigation and trash recovery feedback."""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('TODO_LIVE_DESKTOP', '0')
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QPushButton

from src.controllers.maintenance import TrashBrowser
from src.controllers.note_session import NoteSession
from src.controllers.review_controller import ReviewContext, ReviewController
from src.database import TodoDatabase
from src.task_service import TaskService
from src.theme import get_palette
from src.widgets.review_panel import ReviewContentWidget, ReviewWindow
from src.widgets.todo_row import TodoRowWidget
from src.widgets.trash_sheet import TrashSheet


class TestReviewUX(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.db = TodoDatabase(':memory:')
        self.service = TaskService(self.db)
        self.notes = NoteSession(self.db)
        self.controller = ReviewController(self.db, self.service, self.notes)
        self.palette = get_palette('light')
        self.panel = ReviewContentWidget(self.controller, self.palette)
        self.addCleanup(self.db.close)
        self.addCleanup(self._dispose, self.panel, self.controller, self.notes, self.service)

    @staticmethod
    def _dispose(*widgets):
        for widget in widgets:
            widget.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def assert_row_ids(self, panel, expected):
        self.assertEqual({row.item.id for row in panel.findChildren(TodoRowWidget)}, set(expected))

    def _click_empty_action(self, title):
        next(btn for btn in self.panel.list_container.findChildren(QPushButton) if btn.text() == title).click()

    def test_archive_entry_is_atomic_and_clears_narrowing_filters(self):
        p = self.panel
        active = self.service.add('今天')
        archive = self.service.add('历史', category='生活')
        self.service.archive(archive.id)
        p.refresh()
        p.apply_context(ReviewContext(range_index=4, selected_date='2020-08-10',
                                      search='限定', category='工作', status_filter='active', sort='priority'))
        p.search_input.setText('还没结束防抖')
        with patch.object(self.db, 'get_review_data', wraps=self.db.get_review_data) as query:
            p.open_archived()
            query.assert_called_once_with(date_from=None, date_to=None, limit=p.PAGE_SIZE, offset=0,
                                          search='', category=None, status_filter='archived', sort='priority')
            self.assertFalse(p._search_timer.isActive())
        self.assertEqual(p.capture_context(), ReviewContext(3, '2020-08-10', '', None, 'archived', 'priority'))
        self.assert_row_ids(p, [archive.id])
        self.assertIsNotNone(self.db.get_todo(active.id))
        self.assertTrue(p.calendar_toggle.isHidden())

    def test_context_transfer_captures_pending_search_without_transferring_export_or_notes(self):
        p = self.panel
        selected = '2020-07-18'
        p.apply_context(ReviewContext(4, selected, '', '工作', 'done', 'priority'))
        p.refresh()
        self.db.save_review_note('day', date.today().isoformat(), '不是选中日的草稿')
        p.search_input.setText('  防抖中的词  ')
        p.export_checks['include_notes'].setChecked(True)
        win = ReviewWindow(self.controller, self.palette)
        self.addCleanup(self._dispose, win)
        q = win.content
        with patch.object(self.db, 'get_review_data', wraps=self.db.get_review_data) as query, \
                patch.object(self.db, 'get_month_day_summary', wraps=self.db.get_month_day_summary) as month:
            q.apply_context(p.capture_context())
            query.assert_not_called()
            month.assert_not_called()
            self.assertIsNone(q.apple_calendar)
            win.show()
            query.assert_called_once_with(date_from=selected, date_to=selected, limit=q.PAGE_SIZE, offset=0,
                                          search='防抖中的词', category='工作', status_filter='done', sort='priority')
            month.assert_called_once_with(2020, 7, search='防抖中的词', category='工作', status_filter='done')
        self.assertEqual(q.capture_context(), p.capture_context())
        self.assertEqual(q.apple_calendar.current_year_month(), (2020, 7))
        self.assertEqual(q._note_key, ('day', selected))
        self.assertEqual(q.reflection_edit.toPlainText(), '')
        self.assertFalse(any(cb.isChecked() for cb in q.export_checks.values()))

    def test_compact_calendar_collapse_keeps_date_and_note_export(self):
        p = self.panel
        p.resize(340, 420)
        p.show()
        p._on_range_changed(4)
        chosen = date.today() - timedelta(days=40)
        p.apple_calendar._on_grid_clicked(chosen)
        self.assertTrue(p.reflection_card.isHidden())
        selected = chosen.isoformat()
        self.assertIn(selected, p.calendar_toggle.text())
        with patch.object(self.db, 'get_month_day_summary', wraps=self.db.get_month_day_summary) as month:
            p.calendar_toggle.click()
            if p._cal_anim:
                p._cal_anim.setCurrentTime(p._cal_anim.duration())
            self.assertTrue(p.calendar_holder.isHidden())
            self.assertFalse(p.reflection_card.isHidden())
            self.assertEqual(p.capture_context().range_index, 4)
            self.assertEqual(p._note_key, ('day', selected))
            self.assertIn('展开日历', p.calendar_toggle.text())
            p.refresh()
            month.assert_not_called()
            p.reflection_edit.setPlainText('只属于选中日')
            with tempfile.TemporaryDirectory() as tmp:
                output = Path(tmp) / 'report.md'
                with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(output), '')):
                    p._export_markdown(include_reflection=True)
                report = output.read_text(encoding='utf-8')
                self.assertIn(f'{selected} ~ {selected}', report)
                self.assertIn('只属于选中日', report)
            self.assertEqual(p.ref_saved_lbl.text(), '已保存')
            self.assertIn('已导出', p.export_status_lbl.text())
            p.calendar_toggle.click()
            month.assert_called_once()
        self.assertTrue(p._month_summary[selected]['has_note'])
        self.assertEqual(p._note_key, ('day', selected))

    def test_empty_actions_clear_filters_or_expand_date_range(self):
        p = self.panel
        old = self.service.add('历史记录')
        with self.db._conn:
            self.db._conn.execute('UPDATE todos SET created_at=? WHERE id=?', ('2020-08-10 12:00:00', old.id))
        p.refresh()
        p.apply_context(ReviewContext(search='不匹配', status_filter='archived', category='工作', sort='created'))
        self.assert_row_ids(p, [])
        self._click_empty_action('清除筛选')
        context = p.capture_context()
        self.assertEqual((context.range_index, context.search, context.category, context.status_filter, context.sort),
                         (0, '', None, 'all', 'created'))
        self.assert_row_ids(p, [])
        self._click_empty_action('查看全部')
        self.assertEqual(p.capture_context().range_index, 3)
        self.assert_row_ids(p, [old.id])

    def test_current_completed_differs_from_period_completions_and_archived_status(self):
        p = self.panel
        reopened, done_archive, incomplete_archive = [self.service.add(title) for title in ('重开', '完成后归档', '未完成归档')]
        self.service.toggle(reopened.id)
        self.service.toggle(reopened.id)
        self.service.toggle(done_archive.id)
        self.service.archive(done_archive.id)
        self.service.archive(incomplete_archive.id)
        p.refresh()
        self.assertEqual(p.stat_done[1].text(), '2')
        p.status_drop.set_current_index(p.status_drop.find_data('done'), emit_signal=True)
        self.assertEqual(p.status_drop.current_text(), '当前已完成')
        self.assert_row_ids(p, [done_archive.id])
        p.open_archived()
        self.assert_row_ids(p, [done_archive.id, incomplete_archive.id])

    def test_same_query_refresh_keeps_bounded_page_and_scroll_then_hide_releases(self):
        p = self.panel
        p.PAGE_SIZE = 12
        p.MAX_PAGES = 2
        for i in range(31):
            self.service.add(f'事项 {i}')
        p.resize(360, 420)
        p.show()
        p.more_btn.click()
        QTest.qWait(10)
        scroll = p.scroll.verticalScrollBar()
        scroll.setValue(300)
        self.assertEqual(scroll.value(), 300)
        p.refresh()
        self.assertEqual((p._window_start, p._offset, scroll.value()), (0, 24, 300))
        p.more_btn.click()
        self.assertEqual((p._window_start, p._offset), (24, 31))
        p.refresh()
        self.assertEqual((p._window_start, p._offset), (24, 31))
        for item in self.db.list_todos()[12:]:
            self.service.delete(item.id)
        p.refresh()
        self.assertEqual((p._window_start, p._offset), (0, 12))
        p.hide()
        self.assert_row_ids(p, [])
        self.assertEqual(p._offset, 0)

    def test_trash_destinations_stale_and_retryable_failures(self):
        active, done, archived = [self.service.add(title) for title in ('待办', '已完成', '已归档')]
        self.service.toggle(done.id)
        self.service.archive(archived.id)
        for item in (active, done, archived):
            self.service.delete(item.id)
        sheet = TrashSheet(TrashBrowser(self.service), palette=self.palette)
        self.addCleanup(self._dispose, sheet)
        for index, (item, target) in enumerate(((archived, '归档复盘'), (done, '受显示设置影响'), (active, '进行中'))):
            row = sheet.rows.item(index)
            self.assertEqual(row.data(Qt.ItemDataRole.UserRole), item.id)
            self.assertIn(target, row.text())
        self.service.undelete(archived.id)
        sheet.recover()
        self.assertIn('已不在回收站', sheet.feedback.text())
        self.assertEqual(self.db.get_todo(archived.id).status, 'archived')
        self.assertEqual(sheet.rows.count(), 2)
        with patch.object(self.db, 'undelete', side_effect=sqlite3.OperationalError('private path')), \
                patch('src.task_service.report'):
            sheet.recover()
            self.assertIn('未能恢复', sheet.feedback.text())
            self.assertNotIn('private path', sheet.feedback.text())
            self.assertEqual(sheet.rows.currentItem().data(Qt.ItemDataRole.UserRole), done.id)
        sheet.recover()
        self.assertIn('已恢复到：待办清单', sheet.feedback.text())
        self.assertEqual(self.db.get_todo(done.id).status, 'completed')
        with patch.object(self.db, 'trash', side_effect=sqlite3.OperationalError('disk busy')), \
                patch('src.widgets.trash_sheet.report'):
            sheet.load()
            self.assertIn('加载失败', sheet.feedback.text())
            self.assertFalse(sheet.reload_btn.isHidden())
            self.assertEqual(sheet.rows.count(), 1)
        sheet.reload_btn.click()
        self.assertTrue(sheet.reload_btn.isHidden())
        sheet.recover()
        self.assertEqual(self.db.get_todo(active.id).status, 'active')
        self.assertFalse(sheet.restore_btn.isEnabled())


if __name__ == '__main__':
    unittest.main()
