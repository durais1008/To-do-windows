"""控制器层离屏测试：任务板、复盘查询/导出会话、回收站分页。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtWidgets import QApplication

from src.controllers import (
    ExportSession, NoteSession, ReviewController, TaskBoard, TrashBrowser,
)
from src.database import TodoDatabase
from src.task_service import TaskService


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.db = TodoDatabase(':memory:')
        self.service = TaskService(self.db)

    def tearDown(self):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.db.close()


class TestTaskBoard(_Base):
    def setUp(self):
        super().setUp()
        self.board = TaskBoard(self.db, self.service)

    def test_items_counts_and_visibility(self):
        a = self.service.add('A', priority=2)
        b = self.service.add('B')
        self.service.toggle(b.id)
        self.assertEqual({i.id for i in self.board.items()}, {a.id, b.id})
        counts = self.board.counts()
        self.assertEqual((counts['active'], counts['completed']), (1, 1))
        self.assertEqual(self.board.completed_ids(), {b.id})
        self.assertTrue(self.board.visible_on_main(a, show_completed=False))
        self.assertFalse(self.board.visible_on_main(self.board.item(b.id), show_completed=False))
        self.assertTrue(self.board.visible_on_main(self.board.item(b.id), show_completed=True))
        self.assertFalse(self.board.visible_on_main(None, show_completed=True))
        self.service.archive(a.id)
        self.assertFalse(self.board.visible_on_main(self.board.item(a.id), show_completed=True))

    def test_undo_tracks_last_delete_only(self):
        a = self.service.add('A')
        b = self.service.add('B')
        self.assertFalse(self.board.undo_delete())
        self.service.delete(a.id)
        self.board.note_change('delete', a.id)
        self.assertEqual(self.board.undo_id, a.id)
        self.service.delete(b.id)
        self.board.note_change('delete', b.id)
        self.assertTrue(self.board.undo_delete())
        self.assertIsNotNone(self.db.get_todo(b.id))
        self.assertIsNotNone(self.board.undo_id)  # 撤销命令本身不改跟踪状态
        self.assertIsNone(self.db.get_todo(a.id))

    def test_undelete_of_tracked_item_clears_undo(self):
        a = self.service.add('A')
        self.service.delete(a.id)
        self.board.note_change('delete', a.id)
        self.service.undelete(a.id)
        self.board.note_change('undelete', a.id)
        self.assertIsNone(self.board.undo_id)
        self.assertFalse(self.board.undo_delete())

    def test_commands_delegate_to_service(self):
        a = self.service.add('原始')
        self.assertIsNotNone(self.board.update(a.id, title='改名'))
        self.assertEqual(self.board.item(a.id).title, '改名')
        self.board.toggle(a.id)
        self.assertTrue(self.board.item(a.id).is_completed)
        self.assertEqual(self.board.archive_completed(), 1)
        self.assertEqual(self.board.auto_archive(0), 0)
        self.board.restore(a.id)
        self.assertFalse(self.board.item(a.id).is_archived)


class TestReviewController(_Base):
    def setUp(self):
        super().setUp()
        self.notes = NoteSession(self.db)
        self.controller = ReviewController(self.db, self.service, self.notes)

    def tearDown(self):
        self.notes.flush()
        super().tearDown()

    def test_query_page_and_month_use_database(self):
        today = date.today().isoformat()
        self.service.add('今天的事')
        page = self.controller.query_page((today, today), {}, 50, 0)
        self.assertEqual([i.title for i in page['items']], ['今天的事'])
        month = self.controller.query_month(int(today[:4]), int(today[5:7]), {})
        self.assertEqual(month[today]['total'], 1)
        self.assertEqual(self.controller.db_path(), self.db.db_path)

    def test_note_signals_are_forwarded_and_saved(self):
        seen = []
        self.controller.note_edited.connect(lambda k, t: seen.append(('edit', k, t)))
        self.controller.note_saved.connect(lambda k, t: seen.append(('saved', k)))
        self.controller.note_failed.connect(lambda k, t: seen.append(('failed', k)))
        key = ('day', date.today().isoformat())
        self.controller.edit_note(key, '心得')
        self.assertTrue(self.controller.pending_note(key))
        self.assertEqual(self.controller.read_note(key), '心得')
        self.assertTrue(self.controller.flush_notes())
        self.assertEqual(self.controller.note_errors(), {})
        self.assertEqual(self.db.get_review_note(*key), '心得')
        self.assertEqual(seen[0], ('edit', key, '心得'))
        self.assertIn(('saved', key), seen)

    def test_save_note_without_key_is_noop(self):
        self.assertTrue(self.controller.save_note(None))

    def test_legacy_notes_reads_table(self):
        self.db.save_review_note('day', '2024-05', '旧版')
        self.assertIn(('2024-05', '旧版'), self.controller.legacy_notes())


class TestExportSession(_Base):
    def test_sync_export_publishes_and_signals(self):
        self.service.add('导出条目')
        session = ExportSession(self.db)
        events = []
        session.started.connect(lambda: events.append('started'))
        session.succeeded.connect(lambda: events.append('succeeded'))
        session.finished.connect(lambda: events.append('finished'))
        self.assertTrue(session.reserve())
        token = session.token()
        self.assertTrue(session.in_progress)
        self.assertTrue(session.is_current(token))
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'report.md'
            options = dict(date_from=None, date_to=None, range_label='全部记录')
            self.assertEqual(session.launch(token, options, target), 'sync')
            self.assertFalse(target.exists())  # 未 finish 前不发布
            session.finish()
            self.assertTrue(target.exists())
            self.assertIn('导出条目', target.read_text(encoding='utf-8'))
        self.assertFalse(session.in_progress)
        self.assertFalse(session.has_job)
        self.assertEqual(events, ['finished', 'succeeded'])

    def test_reserve_is_exclusive_per_database(self):
        first, second = ExportSession(self.db), ExportSession(self.db)
        self.assertTrue(first.reserve())
        self.assertFalse(first.reserve())
        self.assertFalse(second.reserve())
        self.assertTrue(second.busy_elsewhere())
        first.reset()
        self.assertTrue(second.reserve())
        second.reset()
        self.assertFalse(second.busy_elsewhere())

    def test_stale_token_does_not_launch(self):
        session = ExportSession(self.db)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'x.md'
            self.assertEqual(session.launch(object(), {}, target), 'stale')
            self.assertFalse(session.has_job)
            self.assertTrue(session.reserve())
            # reset 之后旧令牌作废
            old = session.token()
            session.reset()
            self.assertEqual(session.launch(old, {}, target), 'stale')

    def test_cancel_before_publish_drops_result(self):
        session = ExportSession(self.db)
        events = []
        session.succeeded.connect(lambda: events.append('succeeded'))
        session.finished.connect(lambda: events.append('finished'))
        self.assertTrue(session.reserve())
        token = session.token()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'cancel.md'
            self.assertEqual(session.launch(token, {}, target), 'sync')
            self.assertEqual(session.cancel(), 'idle')
            self.assertFalse(target.exists())
        self.assertFalse(session.in_progress)
        self.assertNotIn('succeeded', events)
        self.assertIn('finished', events)

    def test_discard_cleans_without_signals(self):
        session = ExportSession(self.db)
        events = []
        session.finished.connect(lambda: events.append('finished'))
        self.assertTrue(session.reserve())
        with tempfile.TemporaryDirectory() as tmp:
            session.launch(session.token(), {}, Path(tmp) / 'gone.md')
        session.discard()
        self.assertFalse(session.in_progress)
        self.assertEqual(events, [])


class _SmallTrash(TrashBrowser):
    PAGE_SIZE = 2


class TestTrashBrowser(_Base):
    def test_paging_and_rewind(self):
        ids = [self.service.add(f'T{i}').id for i in range(5)]
        for task_id in ids:
            self.service.delete(task_id)
        browser = _SmallTrash(self.service)
        items, more, offset = browser.load(0)
        self.assertEqual((len(items), more, offset), (2, True, 0))
        items, more, offset = browser.load(2)
        self.assertEqual((len(items), more, offset), (2, True, 2))
        items, more, offset = browser.load(2)
        self.assertEqual((len(items), more, offset), (1, False, 4))
        self.assertTrue(browser.restore(items[0].id))
        self.assertIsNone(browser.service.db.get_todo(items[0].id).deleted_at)


if __name__ == '__main__':
    unittest.main()
