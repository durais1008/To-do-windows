"""复盘页离屏测试：内存或临时数据库，拦截文件对话框。"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from threading import Event, get_ident
from time import monotonic
from unittest.mock import Mock, call, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QCoreApplication, QEvent, QPropertyAnimation, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QTextEdit, QWidget
from src.widgets.custom_controls import AppleDropdownButton

from src.database import TodoDatabase
from src.review import iter_review_markdown, period_bounds
from src.review_export import ReviewExport
from src.task_service import TaskService
from src.theme import get_palette
from src.controllers import ReviewController
from src.widgets.review_panel import NoteSession, ReviewContentWidget, ReviewWindow
from src.widgets.todo_row import TodoRowWidget


class TestReviewNotes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.db = TodoDatabase(":memory:")
        self.notes = NoteSession(self.db)
        self.service = TaskService(self.db)
        self.light = get_palette("light")
        self.today = date.today().isoformat()
        self.controller = ReviewController(self.db, self.service, self.notes)
        self.panel = ReviewContentWidget(self.controller, self.light)
        self.window = ReviewWindow(self.controller, self.light)
        self.other = self.window.content

    def tearDown(self):
        self.notes.flush()
        for obj in (self.panel, self.window, self.controller, self.notes, self.service):
            obj.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.db.close()

    def test_lazy_construction_theme_and_list_do_not_read_or_reset_note(self):
        db = Mock()
        notes = NoteSession(db)
        window = ReviewWindow(ReviewController(db, self.service, notes), self.light)
        window.apply_theme(get_palette("dark"))
        self.assertEqual(db.mock_calls, [])
        self.assertIsNone(window.content.apple_calendar)
        window.deleteLater()

        self.db.save_review_note("day", self.today, "旧版日记")
        self.db.add_todo("旧任务")
        p = self.panel
        with patch.object(self.db, "get_review_note", wraps=self.db.get_review_note) as read:
            p.refresh()
            self.assertEqual(p.reflection_edit.toPlainText(), "旧版日记")
            p.reflection_edit.insertPlainText("新增")
            cursor = p.reflection_edit.textCursor().position()
            p.refresh()
            p.status_drop.set_current_text("进行中", emit_signal=True)
            p.cat_drop.set_current_text("工作", emit_signal=True)
            with patch.object(self.db, "get_review_data") as query:
                p.apply_theme(get_palette("dark"))
                query.assert_not_called()
            read.assert_called_once_with("day", self.today)
            self.assertEqual(p.reflection_edit.toPlainText(), "新增旧版日记")
            self.assertEqual(p.reflection_edit.textCursor().position(), cursor)
            self.assertTrue(p.reflection_edit.document().isUndoAvailable())

    def test_shared_draft_debounces_and_stale_window_cannot_overwrite(self):
        p, q = self.panel, self.other
        p.refresh()
        with patch.object(self.db, "save_review_note", wraps=self.db.save_review_note) as save:
            p.reflection_edit.setPlainText("一")
            q.refresh()
            self.assertEqual(q.reflection_edit.toPlainText(), "一")
            q.reflection_edit.setPlainText("二")
            self.assertEqual(p.reflection_edit.toPlainText(), "二")
            p.reflection_edit.setPlainText(" 第三稿\n")
            QTest.qWait(80)
            save.assert_not_called()
            QTest.qWait(200)
            self.assertEqual(self.db.get_review_note("day", self.today), " 第三稿\n")
            q.save_ref_btn.click()
            self.window.close()
            self.assertTrue(self.notes.flush())
            save.assert_called_once_with("day", self.today, " 第三稿\n")
            self.assertEqual(len(self.notes.findChildren(QTimer)), 0)

    def test_empty_draft_clears_day_and_undo_does_not_cross_keys(self):
        p = self.panel
        self.db.save_review_note("day", self.today, "仅属于今天的内容")
        p.refresh()
        p.reflection_edit.selectAll()
        p.reflection_edit.insertPlainText("")
        self.assertTrue(p.reflection_edit.document().isUndoAvailable())
        p._on_range_changed(2)
        self.assertEqual(self.db.get_review_note("day", self.today), "")
        self.assertFalse(p.reflection_edit.document().isUndoAvailable())
        self.assertEqual(p.reflection_edit.toPlainText(), "")

    def test_original_keys_across_ranges_midnight_and_close(self):
        p, q = self.panel, self.other
        now = date(2026, 12, 31)
        with patch("src.widgets.review_panel.period_bounds", side_effect=lambda i, d: period_bounds(i, d, now)):
            p.refresh()
            q.refresh()
            p.reflection_edit.setPlainText("昨天")
            p._on_range_changed(1)
            self.assertEqual(self.db.get_review_note("day", "2026-12-31"), "昨天")
            p.reflection_edit.setPlainText("截至昨天的七天")
            q.reflection_edit.setPlainText("昨天补充")
            now += timedelta(days=1)
            q.refresh()
            p.refresh()
            self.assertEqual(self.db.get_review_note("rolling7", "2026-12-31"), "截至昨天的七天")
            self.assertEqual(self.db.get_review_note("day", "2026-12-31"), "昨天补充")
            self.assertEqual(p.reflection_edit.toPlainText(), "")
            self.assertEqual(q.reflection_edit.toPlainText(), "")
            p._on_range_changed(2)
            p.reflection_edit.setPlainText("新年一月")
            p._on_range_changed(3)
            self.assertEqual(self.db.get_review_note("month", "2027-01"), "新年一月")
            p.reflection_edit.setPlainText("全部心得")
            q.reflection_edit.setPlainText("新年当天")
            self.window.close_btn.click()
            self.assertEqual(self.db.get_review_note("day", "2027-01-01"), "新年当天")
            p.close()
            self.assertEqual(self.db.get_review_note("all", "全部"), "全部心得")

    def test_failure_keeps_original_draft_and_flush_attempts_every_key(self):
        p, q = self.panel, self.other
        p.refresh()
        q.refresh()
        original_save = self.db.save_review_note

        def fail_day(kind, key, text):
            if kind == "day":
                raise sqlite3.OperationalError("磁盘已满")
            return original_save(kind, key, text)

        with patch.object(self.db, "save_review_note", side_effect=fail_day):
            q.reflection_edit.setPlainText("仍可恢复")
            QTest.qWait(260)
            self.assertFalse(q.retry_btn.isHidden())
            self.assertIn("磁盘已满", q.retry_btn.toolTip())
            self.assertFalse(self.window.close())
            with patch.object(QFileDialog, "getSaveFileName") as choose:
                q._export_markdown(include_reflection=True)
                choose.assert_not_called()
            p._on_range_changed(3)
            p.reflection_edit.setPlainText("独立草稿")
            self.assertFalse(self.notes.flush())
            self.assertEqual(self.db.get_review_note("all", "全部"), "独立草稿")
            self.assertEqual(self.db.get_review_note("day", self.today), "")
            p._on_range_changed(0)
            self.assertEqual(p.reflection_edit.toPlainText(), "仍可恢复")
        p.retry_btn.click()
        self.assertTrue(q.retry_btn.isHidden())
        self.assertEqual(self.db.get_review_note("day", self.today), "仍可恢复")
        self.assertTrue(self.notes.flush())

    def test_search_debounce_calendar_and_export_use_same_filters(self):
        p = self.other
        matching = self.db.add_todo("关键事项", category="工作")
        self.db.toggle_complete(matching.id)
        self.db.archive_todo(self.db.add_todo("关键未完成", category="工作").id)
        p.refresh()
        p.cat_drop.set_current_text("工作", emit_signal=True)
        p.status_drop.set_current_index(p.status_drop.find_data("done"), emit_signal=True)
        with patch.object(self.db, "get_review_data", wraps=self.db.get_review_data) as data, \
                patch.object(self.db, "get_month_day_summary", wraps=self.db.get_month_day_summary) as calendar:
            p.search_input.setText("关")
            p.search_input.setText("关键")
            QTest.qWait(80)
            data.assert_not_called()
            QTest.qWait(200)
            self.assertEqual(data.call_count, 1)
            calendar.assert_not_called()
            p._on_range_changed(4)
            filters = dict(search="关键", category="工作", status_filter="done")
            calendar.assert_called_once_with(*p.apple_calendar.current_year_month(), **filters)
            self.assertEqual(p.stat_total[1].text(), "1")
            self.assertEqual(p.stat_done[1].text(), "1")
            self.assertEqual(p.stat_rate[1].text(), "100%")
            self.assertEqual(p.findChild(TodoRowWidget).item.id, matching.id)
            p._on_calendar_date_selected(self.today)
            p.reflection_edit.setPlainText("导出前自动保存")
            with tempfile.TemporaryDirectory() as tmp, \
                    patch.object(QFileDialog, "getSaveFileName", return_value=(str(Path(tmp) / "report"), "")), \
                    patch.object(self.db, "export_review_markdown", wraps=self.db.export_review_markdown) as export:
                p.export_btn.click()
                check = p.export_checks["include_reflection"]
                self.assertIn("整个周期", check.text())
                check.click()
                p.export_confirm_btn.click()
                text = (Path(tmp) / "report.md").read_text(encoding="utf-8")
                self.assertIn("导出前自动保存", text)
                self.assertIn("关键事项", text)
                self.assertNotIn("关键未完成", text)
                self.assertNotIn("关键词 关键", text)
                self.assertFalse(any(box.isChecked() for box in p.export_checks.values()))
                export.assert_called_once_with(date_from=self.today, date_to=self.today, range_label=self.today,
                                               reflection_key=self.today, reflection_type="day", **filters,
                                               include_reflection=True, include_times=False, include_notes=False,
                                               include_search=False)
            self.assertTrue(p._month_summary[self.today]["has_note"])
            self.assertEqual(calendar.call_count, 1)
            p._on_calendar_date_selected((date.today() - timedelta(days=1)).isoformat())
            self.assertEqual(p.reflection_edit.toPlainText(), "")

    def test_export_rejects_database_or_backup_filename(self):
        p = self.panel
        p.refresh()
        with patch.object(QFileDialog, "getSaveFileName", return_value=("backups/test.sqlite3", "")), \
                patch('src.widgets.sheets.alert') as warning, patch.object(ReviewExport, "stage") as output:
            p._export_markdown()
            warning.assert_called_once()
            output.assert_not_called()
            self.assertFalse(p.export_in_progress())

    def test_menu_does_not_reuse_sensitive_options_after_cancel_or_success(self):
        p = self.panel
        self.db.add_todo("标题公开", note="备注隐私needle")
        self.db.save_review_note("day", self.today, "个人复盘隐私")
        p.search_input.setText("NEEDLE")
        p.refresh()
        with tempfile.TemporaryDirectory() as tmp, patch.object(QFileDialog, "getSaveFileName") as choose:
            target = Path(tmp) / "report.md"
            choose.return_value = (str(target), "")
            p.export_btn.click()
            for box in p.export_checks.values():
                self.assertFalse(box.isChecked())
                box.click()
            p.export_menu.close()
            choose.assert_not_called()
            for opts in ((), ("include_notes", "include_search"), ("include_times",), ("include_reflection",), ()):
                p.export_btn.click()
                self.assertFalse(any(box.isChecked() for box in p.export_checks.values()))
                for name in opts:
                    p.export_checks[name].click()
                p.export_confirm_btn.click()
                report = target.read_text(encoding="utf-8")
                self.assertIn("标题公开", report)
                for name, text in (("include_notes", "备注隐私"), ("include_search", "NEEDLE"),
                                   ("include_reflection", "个人复盘隐私"), ("include_times", "导出时间")):
                    self.assertEqual(text in report, name in opts)

    def test_cancel_and_reentrancy_during_file_picker_are_safe(self):
        p, q = self.panel, self.other
        p.refresh()
        q.refresh()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "report.md"

            def choose(*args):
                p._export_markdown()
                q._export_markdown()
                p.cancel_export()
                return str(target), ""

            with patch.object(QFileDialog, "getSaveFileName", side_effect=choose) as dialog:
                p._export_markdown()
                dialog.assert_called_once()
            self.assertFalse(p.export_in_progress())
            self.assertFalse(target.exists())

    def test_read_only_legacy_browser_does_not_touch_current_note(self):
        p = self.panel
        self.db.save_review_note("day", "week-2025-W23", "旧周")
        self.db.save_review_note("day", "2025-06", "旧月")
        p.refresh()
        p.reflection_edit.setPlainText("本日草稿")
        viewed = {}

        def inspect(dialog):
            selector, viewer = dialog.findChild(AppleDropdownButton), dialog.findChild(QTextEdit)
            self.assertTrue(viewer.isReadOnly())
            for i in range(selector.count()):
                selector.set_current_index(i, emit_signal=True)
                viewed[selector.current_text()] = viewer.toPlainText()

        with patch.object(QDialog, "exec", inspect):
            p._show_legacy_notes()
        self.assertEqual(viewed, {"周复盘 · week-2025-W23": "旧周", "月复盘 · 2025-06": "旧月"})
        self.assertEqual(p.reflection_edit.toPlainText(), "本日草稿")
        self.assertEqual(self.db.get_review_note("month", "2025-06"), "")

    def test_fifty_at_a_time_filters_reset_and_service_owns_commands(self):
        p = self.panel
        for i in range(103):
            self.db.add_todo(f"分页{i}")
        with patch.object(self.db, "get_review_data", wraps=self.db.get_review_data) as query:
            p.refresh()
            first = p.findChild(TodoRowWidget)
            self.assertEqual(len(p.findChildren(TodoRowWidget)), 50)
            p.more_btn.click()
            self.assertIs(p.findChild(TodoRowWidget), first)
            p.more_btn.click()
            rows = p.findChildren(TodoRowWidget)
            self.assertEqual(len({row.item.id for row in rows}), 103)
            self.assertTrue(p.more_btn.isHidden())
            self.assertIn("(103)", p.list_layout.itemAt(0).widget().text())
            self.assertEqual([(c.kwargs["limit"], c.kwargs["offset"]) for c in query.call_args_list],
                             [(50, 0), (50, 50), (50, 100)])
            key = first.item.id
            edited = Mock()
            p.edit_todo_requested.connect(edited)
            with patch.object(self.service, "update") as update:
                first.inline_renamed.emit(key, "新标题")
                first.category_changed.emit(key, "工作")
                first.priority_changed.emit(key, 2)
                self.assertEqual(update.call_args_list, [call(key, title="新标题"), call(key, category="工作"),
                                                         call(key, priority=2)])
            first.edit_requested.emit(key)
            edited.assert_called_once_with(key)
            first.toggle_requested.emit(key)
            self.assertTrue(self.db.get_todo(key).is_completed)
            first.archive_requested.emit(key)
            self.assertTrue(self.db.get_todo(key).is_archived)
            first.restore_requested.emit(key)
            self.assertFalse(self.db.get_todo(key).is_archived)
            first.delete_requested.emit(key)
            self.assertIsNone(self.db.get_todo(key))
            self.assertEqual(query.call_count, 3)
            p.status_drop.set_current_text("进行中", emit_signal=True)
            self.assertEqual(query.call_args.kwargs["offset"], 0)
            self.assertEqual(len(p.findChildren(TodoRowWidget)), 50)

    def test_more_is_bounded_and_hidden_pages_release_rows_without_losing_drafts(self):
        p = self.other
        for i in range(321):
            self.db.add_todo(f"分页{i}", note="大段说明" * 100)
        p.refresh()
        self.window.show()
        seen = set()
        for _ in range(7):
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            rows = p.findChildren(TodoRowWidget)
            self.assertLessEqual(len(rows), p.PAGE_SIZE * p.MAX_PAGES)
            self.assertEqual(len(rows), sum(len(items) for _, items in p._groups))
            seen.update(row.item.id for row in rows)
            if not p.more_btn.isHidden():
                p.more_btn.click()
        self.assertEqual(len(seen), 321)
        self.assertTrue(p.more_btn.isHidden())
        self.assertFalse(p.previous_btn.isHidden())
        p.previous_btn.click()
        self.assertEqual(p._offset, 300)
        with patch.object(self.db, "save_review_note", side_effect=sqlite3.OperationalError("磁盘已满")):
            p.reflection_edit.setPlainText("保留草稿")
            self.window.hide()
            self.assertFalse(p._groups)
            self.assertEqual(p._offset, 0)
            self.assertFalse(p.findChildren(TodoRowWidget))
            self.assertTrue(self.notes.pending(p._note_key))
            with patch.object(self.db, "get_review_data") as query:
                p.apply_theme(get_palette("dark"))
                p.search_input.setText("分页")
                p._filters_changed()
                query.assert_not_called()
            self.window.show()
            self.assertEqual(len(p.findChildren(TodoRowWidget)), p.PAGE_SIZE)
            self.assertEqual(p.reflection_edit.toPlainText(), "保留草稿")
        self.window.close()
        self.assertFalse(p.findChildren(TodoRowWidget))
        self.assertEqual(self.db.get_review_note("day", self.today), "保留草稿")
        self.window.show()
        self.assertEqual(len(p.findChildren(TodoRowWidget)), p.PAGE_SIZE)

    def test_wallpaper_hide_keeps_bounded_renderable_page_until_tray_hide(self):
        owner = QWidget()
        owner._want_mirror = lambda: True
        panel = self.panel
        panel.setParent(owner)
        for i in range(105):
            self.db.add_todo(f"当前行{i}")
        panel.refresh()
        owner.show()
        panel.more_btn.click()
        owner.hide()
        self.assertEqual(len(panel.findChildren(TodoRowWidget)), panel.PAGE_SIZE)
        panel.release_rows()
        self.assertFalse(panel.findChildren(TodoRowWidget))
        panel.ensure_rows()
        self.assertEqual(len(panel.findChildren(TodoRowWidget)), panel.PAGE_SIZE)
        self.assertFalse(owner.isVisible())
        owner.show()
        owner._want_mirror = lambda: False
        owner.hide()
        self.assertFalse(panel.findChildren(TodoRowWidget))
        panel.setParent(None)
        owner.deleteLater()

    def test_calendar_repeated_switch_releases_animation(self):
        self.window.show()
        p = self.other
        p.refresh()
        for _ in range(6):
            p._on_range_changed(4)
            p._on_range_changed(0)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        animations = [a for a in p.findChildren(QPropertyAnimation) if a.targetObject() is p.calendar_holder]
        self.assertLessEqual(len(animations), 1)
        QTest.qWait(420)
        self.assertTrue(p.calendar_holder.isHidden())


if __name__ == "__main__":
    unittest.main()
