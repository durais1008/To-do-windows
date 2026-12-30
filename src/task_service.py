"""主列表与复盘页共用的任务命令。只有提交成功后才通知界面。"""
from __future__ import annotations

import sqlite3
from PyQt6.QtCore import QObject, pyqtSignal
from .diagnostics import report
from .drafts import DraftBook
from .database import EditConflict


class TaskService(QObject):
    changed = pyqtSignal(str, int)
    failed = pyqtSignal(str)

    def __init__(self, db):
        super().__init__()
        self.db = db
        self.drafts = DraftBook(db, self)
        self.conflict = False

    def bind_row(self, row):
        row.bind_service(self)

    def _write(self, action, command, *args, **kw):
        self.conflict = False
        try:
            result = command(*args, **kw)
        except EditConflict as exc:
            report('conflict', exc)
            self.conflict = True
            self.failed.emit('此任务已被修改或移入回收站，未覆盖最新内容。请核对后再保存，草稿已保留。')
            return None
        except (sqlite3.Error, ValueError, OSError) as exc:
            report('task', exc)
            self.failed.emit('操作未保存。请检查磁盘、目录权限或数据库占用情况后重试。')
            return None
        if result:
            if kw.get('draft_key'):
                self.drafts.committed(kw['draft_key'])
            task_id = args[0] if action == 'delete' else getattr(result, 'id', 0)
            self.changed.emit(action, task_id)
        elif result is None and action in ('edit','toggle','archive','restore'):
            self.failed.emit('事项不在当前清单中，请先检查回收站。')
        return result

    def add(self, title, **kw):
        return self._write('add', self.db.add_todo, title, **kw)

    def update(self, task_id, **kw):
        return self._write('edit', self.db.update_todo, task_id, **kw)

    def toggle(self, task_id):
        return self._write('toggle', self.db.toggle_complete, task_id)

    def archive(self, task_id):
        return self._write('archive', self.db.archive_todo, task_id)

    def restore(self, task_id):
        return self._write('restore', self.db.restore_todo, task_id, 'active')

    def delete(self, task_id):
        return self._write('delete', self.db.delete_todo, task_id)

    def undelete(self, task_id):
        return self._write('undelete', self.db.undelete, task_id)

    def archive_completed(self):
        return self._write('bulk', self.db.archive_all_completed)

    def auto_archive(self, days):
        if days:
            return self._write('bulk', self.db.run_auto_archive, days)
        return 0
