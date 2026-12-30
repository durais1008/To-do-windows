"""1.1.1 迁移、并发修改与失败后继续操作的端到端回归。"""
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import Qt, QCoreApplication, QEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox
from src import diagnostics
from src.database import EditConflict, TodoDatabase
from src.main_window import FloatingTodoWindow
from test_storage import LEGACY


V1 = LEGACY + '''
ALTER TABLE todos ADD COLUMN deleted_at TEXT;
CREATE TABLE task_events(id INTEGER PRIMARY KEY, todo_id INTEGER NOT NULL REFERENCES todos(id) ON DELETE CASCADE,
                         kind TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX idx_todos_deleted_at ON todos(deleted_at);
CREATE INDEX idx_task_events_todo_at ON task_events(todo_id, at);
CREATE INDEX idx_task_events_kind_at ON task_events(kind, at);
INSERT INTO task_events(todo_id,kind,at) VALUES (2,'completed','2025-01-02'),(9,'reopened','2025-01-05');
UPDATE todos SET deleted_at='2025-01-07' WHERE id=8;
PRAGMA user_version=1;
'''


class Versions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'test.db'
        with closing(sqlite3.connect(self.path)) as c:
            c.executescript(V1)

    def test_upgrade_v1_and_restore_v1(self):
        with closing(TodoDatabase(self.path)) as d:
            snap, = (self.path.parent / 'backups').glob('pre_upgrade-*')
            with closing(sqlite3.connect(snap)) as old:
                self.assertEqual(old.execute('PRAGMA user_version').fetchone()[0], 1)
            ids = [task.uid for task in d.list_todos()+d.trash()]
            self.assertEqual(len(set(ids)),4)
            self.assertTrue(all(UUID(x).version == 4 for x in ids))
            self.assertEqual(d.trash()[0].id,8)
            self.assertEqual(d._conn.execute('SELECT count(*) FROM task_events').fetchone()[0],2)
        with closing(TodoDatabase(self.path)) as d:
            self.assertEqual(ids,[task.uid for task in d.list_todos()+d.trash()])
            d.add_todo('新任务')
            prev=d.restore_backup(snap)
            self.assertEqual(len(d.list_todos()),3)
            d.restore_backup(prev)
            self.assertEqual(len(d.list_todos()),4)
            self.assertEqual(d.get_review_note('day','2025-01-01'),'旧复盘')

    def test_failed_v1_migration_does_not_modify_original(self):
        from src import storage_maintenance as storage
        with closing(sqlite3.connect(self.path)) as c:
            c.set_authorizer(lambda op, name, *_: sqlite3.SQLITE_DENY if op==sqlite3.SQLITE_CREATE_TABLE and name=='drafts' else sqlite3.SQLITE_OK)
            with self.assertRaises(sqlite3.DatabaseError):
                storage.initialize(c, self.path)
            self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],1)
            self.assertNotIn('uid',[r[1] for r in c.execute('PRAGMA table_info(todos)')])
            self.assertEqual(c.execute('SELECT count(*) FROM todos').fetchone()[0],4)

    def test_stale_edits_from_two_connections(self):
        with closing(TodoDatabase(self.path)) as a, closing(TodoDatabase(self.path)) as b:
            base = a.add_todo('A')
            b.update_todo(base.id, priority=2)
            after = a.update_todo(base.id, base=base, note='新备注',priority=0)
            self.assertEqual((after.priority,after.note,after.revision),(2,'新备注',3))
            with self.assertRaises(EditConflict):
                a.update_todo(base.id, base=base, note='冲突')
            b.delete_todo(base.id)
            with self.assertRaises(EditConflict):
                a.update_todo(base.id,base=base,title='不能强行写回')
            self.assertEqual(b.undelete(base.id).revision,5)
            b.toggle_complete(base.id)
            b.archive_all_completed()
            self.assertEqual(a.get_todo(base.id).revision,7)

    def test_submit_and_clear_draft_one_transaction(self):
        with closing(TodoDatabase(self.path)) as db:
            db.set_draft('new',{'title':'草稿'})
            with patch.object(db,'_clear_draft',side_effect=sqlite3.OperationalError()):
                with self.assertRaises(sqlite3.OperationalError):
                    db.add_todo('草稿', draft_key='new')
            self.assertEqual(db.list_todos(search='草稿'),[])
            self.assertEqual(db.get_draft('new')['title'],'草稿')
            db.add_todo('草稿',draft_key='new')
            self.assertIsNone(db.get_draft('new'))

    def test_settings_and_logs(self):
        with closing(TodoDatabase(self.path)) as db:
            db.save_settings_patch({'opacity':0.76})
            with self.assertRaises(ValueError):
                db.save_settings_patch({'opacity':0.56,'theme':'unknown'})
            self.assertEqual(db.load_settings().opacity,0.76)
            self.assertEqual(db._conn.execute("SELECT value FROM settings WHERE key='主题'").fetchone()[0],'浅色')
        folder=self.path.parent/'logs'
        diagnostics.setup(folder)
        try:
            diagnostics.report('task',sqlite3.OperationalError('PRIVATE-TITLE:C:/private/'))
        finally:
            diagnostics.stop()
        log=(folder/'diagnostics.log').read_text(encoding='utf-8')
        self.assertIn('stage=task',log)
        self.assertNotIn('PRIVATE',log)
        self.assertNotIn('private/',log)


class Editing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        assert cls.app.platformName()=='offscreen'

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'isolated.db'
        warnings=patch.object(QMessageBox,'warning',return_value=QMessageBox.StandardButton.Ok)
        self.warning=warnings.start()
        self.addCleanup(warnings.stop)
        self.start()

    def start(self):
        self.db=TodoDatabase(self.path)
        self.w=FloatingTodoWindow(self.db,self.path.parent)
        self.w.show()
        self.app.processEvents()

    def stop(self):
        with patch.object(QApplication,'quit'):
            self.w._quit_app()
        self.assertTrue(self.w._closing)
        for obj in (self.w._menu,self.w._edit_dialog,self.w.review_win,self.w.settings_win,self.w):
            if obj:
                obj.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)

    def tearDown(self):
        self.stop()
        self.tmp.cleanup()

    def test_two_editors_retain_changes(self):
        a=self.w.service.add('A');b=self.w.service.add('B')
        self.w._open_edit_dialog(a.id)
        self.w._edit_dialog.note_edit.setPlainText('未提交')
        self.w._open_edit_dialog(b.id)
        self.assertEqual(self.w._edit_dialog.title_input.text(),'B')
        self.w._open_edit_dialog(a.id)
        editor=self.w._edit_dialog
        self.assertEqual(editor.note_edit.toPlainText(),'未提交')
        self.w.service.update(a.id,priority=2)
        editor._on_save()
        self.assertEqual(self.db.get_todo(a.id).priority,2)
        self.assertEqual(self.db.get_todo(a.id).note,'未提交')
        self.assertFalse(self.db.draft_keys())

    def test_conflict_keeps_typed_value(self):
        a=self.w.service.add('A')
        self.w._open_edit_dialog(a.id)
        editor=self.w._edit_dialog
        editor.title_input.setText('本地标题')
        self.w.service.update(a.id,title='外部标题')
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No):
            editor._on_save()
        self.assertTrue(editor.isVisible())
        self.assertEqual(self.db.get_todo(a.id).title,'外部标题')
        self.assertEqual(editor.title_input.text(),'本地标题')
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            editor._on_save()
        editor._on_save()
        self.assertEqual(self.db.get_todo(a.id).title,'本地标题')

    def test_toggle_rename_and_retry(self):
        item=self.w.service.add('原始')
        row=self.w._rows[item.id]
        with patch.object(self.db,'toggle_complete',side_effect=sqlite3.OperationalError()):
            row.check_btn.click()
            self.assertFalse(row.check_btn._checked)
            self.assertFalse(self.db.get_todo(item.id).is_completed)
        row._start_inline_edit()
        row.inline_edit.setText('修改中')
        with patch.object(self.db,'update_todo',side_effect=sqlite3.OperationalError()):
            row._commit_inline_edit()
            self.assertFalse(row.inline_edit.isHidden())
            self.assertEqual(row.inline_edit.text(),'修改中')
        row._commit_inline_edit()
        self.assertEqual(self.db.get_todo(item.id).title,'修改中')
        self.assertFalse(self.db.draft_keys())

    def test_quit_reopen_and_cancel(self):
        item=self.w.service.add('原始')
        self.w.todo_input.setText('尚未回车')
        self.w._open_edit_dialog(item.id)
        self.w._edit_dialog.note_edit.setPlainText('保留草稿')
        self.stop();self.start()
        self.assertEqual(self.w.todo_input.text(),'尚未回车')
        self.w._open_edit_dialog(item.id)
        self.assertEqual(self.w._edit_dialog.note_edit.toPlainText(),'保留草稿')
        self.assertEqual(self.db.get_todo(item.id).note,'')
        self.w._edit_dialog._discard()
        self.w.add_btn.click()
        self.assertFalse(self.db.draft_keys())

    def test_inline_escape_and_resume(self):
        item=self.w.service.add('正式标题')
        row=self.w._rows[item.id]
        row._start_inline_edit()
        row.inline_edit.setText('临时标题')
        self.assertTrue(self.w.editing.flush())
        QTest.keyClick(row.inline_edit,Qt.Key.Key_Escape)
        self.assertEqual(self.db.get_todo(item.id).title,'正式标题')
        self.assertFalse(self.db.draft_keys())

    def test_failed_settings_and_shutdown(self):
        self.w._on_tab_changed(2)
        self.w.inline_settings.opacity_slider.setValue(68)
        with patch.object(self.db,'save_settings_patch',side_effect=sqlite3.OperationalError('PRIVATE')):
            self.assertFalse(self.w._flush_settings())
        self.assertEqual(self.w.op_label.text(),'88%')
        self.assertEqual(self.w.inline_settings.opacity_slider.value(),88)
        self.w.todo_input.setText('草稿')
        with patch.object(self.db,'set_draft',side_effect=sqlite3.OperationalError()),patch.object(QApplication,'quit') as quit_app:
            self.w._quit_app()
            self.assertFalse(quit_app.called)
            self.assertFalse(self.w._closing)
        self.assertEqual(self.w.todo_input.text(),'草稿')


if __name__ == '__main__':
    unittest.main()
