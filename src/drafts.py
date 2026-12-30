"""任务草稿的生命周期：输入只排队，落库合并，提交成功才撤销对应草稿。"""
from __future__ import annotations

from dataclasses import asdict
import sqlite3
from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from .diagnostics import report
from .models import TodoItem


class DraftBook(QObject):
    failed = pyqtSignal(str)
    changed = pyqtSignal()

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.pending = {}
        self.keys = set(db.draft_keys())
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.flush)
        self._warned = False

    def read(self, key):
        if key in self.pending:
            return self.pending[key]
        return self.db.get_draft(key) if key in self.keys else None

    def stage(self, key, payload):
        if payload is None and key not in self.keys:
            self.pending.pop(key, None)
            return
        self.pending[key] = payload
        self.timer.start(350)

    def committed(self, key):
        # 对应记录已在任务写入的同一事务中清除，避免旧定时器把草稿写回来。
        self.pending.pop(key, None)
        self.keys.discard(key)
        if not self.pending:
            self.timer.stop()
        self.changed.emit()

    def clear(self, key):
        self.stage(key, None)
        return self.flush()

    def flush(self):
        self.timer.stop()
        for key, payload in tuple(self.pending.items()):
            try:
                self.db.set_draft(key, payload)
            except (sqlite3.Error, OSError, ValueError) as exc:
                report('draft', exc)
                if not self._warned:
                    self._warned = True
                    self.failed.emit('草稿暂未写入磁盘，内容仍保留。请检查磁盘后再试。')
                return False
            if payload is None:
                self.keys.discard(key)
            else:
                self.keys.add(key)
            self.pending.pop(key, None)
            self.changed.emit()
        self._warned = False
        return True

    def save_fields(self, kind: str, base: TodoItem, values: dict):
        changes = {k: v for k, v in values.items() if v != getattr(base, k)}
        self.stage(f'{kind}:{base.uid}', {'base': asdict(base), 'changes': changes} if changes else None)

    def restore_fields(self, kind, item):
        payload = self.read(f'{kind}:{item.uid}')
        if not payload:
            return item, {}
        try:
            base = TodoItem(**payload['base'])
            changes = payload['changes']
            if base.uid != item.uid or base.id != item.id or not isinstance(changes, dict):
                raise ValueError
            for field, value in changes.items():
                if field not in ('title', 'category', 'priority', 'note') or type(value) is not type(getattr(item, field)):
                    raise ValueError
            return base, changes
        except (KeyError, TypeError, ValueError):
            report('draft')
            self.failed.emit('草稿格式不匹配，未自动填入。请先备份数据。')
            return item, {}
