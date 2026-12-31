"""待办与设置的 SQLite 存储。所有状态写入与对应事件在同一事务提交。"""
from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

from . import storage_maintenance as storage
from .models import AppSettings, TodoItem, ReviewNote, now_str, TIME_FMT
from .review import ReviewMixin


from uuid import uuid4


class EditConflict(ValueError):
    """当前任务与编辑前的快照存在不能自动合并的差异。"""


class TodoDatabase(ReviewMixin):
    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        try:
            storage.initialize(self._conn, self.db_path)
        except Exception:
            self._conn.close()
            raise
        self._snapshot_changes = self._conn.total_changes

    def close(self):
        with self._lock:
            self._conn.close()

    def backup(self) -> Path:
        with self._lock:
            return storage.backup(self._conn, self.db_path)

    def auto_backup(self):
        with self._lock:
            if self.db_path == Path(':memory:') or self._snapshot_changes == self._conn.total_changes:
                return None
            result = storage.auto_backup(self._conn, self.db_path)
            if result:
                self._snapshot_changes = self._conn.total_changes
            return result

    def restore_backup(self, source: Path) -> Path:
        with self._lock:
            path = storage.restore(self._conn, self.db_path, source)
            self._snapshot_changes = self._conn.total_changes
            return path

    @staticmethod
    def _row_to_todo(row: sqlite3.Row) -> TodoItem:
        return TodoItem(**{key: row[key] for key in TodoItem.__dataclass_fields__})

    def get_todo(self, todo_id: int) -> TodoItem | None:
        with self._lock:
            row = self._conn.execute('SELECT * FROM todos WHERE id=? AND deleted_at IS NULL', (todo_id,)).fetchone()
            return self._row_to_todo(row) if row else None

    @property
    def has_unbacked_changes(self):
        return self.db_path.name != ':memory:' and self._snapshot_changes != self._conn.total_changes

    def draft_keys(self):
        with self._lock:
            return [row[0] for row in self._conn.execute('SELECT key FROM drafts')]

    def get_draft(self, key):
        with self._lock:
            row = self._conn.execute('SELECT payload FROM drafts WHERE key=?', (key,)).fetchone()
            if not row:
                return None
            try:
                payload = json.loads(row[0])
            except (TypeError, ValueError):
                return None
            return payload if isinstance(payload, dict) else None

    def set_draft(self, key, payload):
        with self._lock, self._conn:
            if payload is None:
                self._clear_draft(key)
            else:
                self._conn.execute('''INSERT INTO drafts(key,payload) VALUES(?,?)
                    ON CONFLICT(key) DO UPDATE SET payload=excluded.payload''',
                    (key, json.dumps(payload, ensure_ascii=False)))

    def _clear_draft(self, key):
        if key:
            self._conn.execute('DELETE FROM drafts WHERE key=?', (key,))

    def add_todo(self, title: str, note: str = '', category: str = '默认', priority: int = 0, *, draft_key=None) -> TodoItem:
        if not title.strip():
            raise ValueError('待办内容不能为空')
        ts = now_str()
        with self._lock, self._conn:
            cur = self._conn.execute('''INSERT INTO todos(uid,title,note,category,priority,status,created_at,updated_at)
                VALUES(?,?,?,?,?,'active',?,?)''', (uuid4().hex, title.strip(), note.strip(), category or '默认', int(priority), ts, ts))
            self._clear_draft(draft_key)
            return self.get_todo(cur.lastrowid)

    def update_todo(self, todo_id: int, *, title=None, note=None, category=None, priority=None, base=None, draft_key=None):
        # 在写事务内读取当前值，只将修改过的字段与原始快照比较。不同字段可以安全合并。
        with self._lock, self._conn:
            self._conn.execute('BEGIN IMMEDIATE')
            item = self.get_todo(todo_id)
            if base is not None and (not item or base.uid != item.uid or base.id != item.id):
                raise EditConflict('任务已删除或已更换')
            if not item:
                return None
            requested = dict(title=title, note=note, category=category, priority=priority)
            updates = {}
            for name, val in requested.items():
                if val is None or (base is not None and val == getattr(base, name)):
                    continue
                if name == 'title':
                    val = val.strip()
                    if not val:
                        raise ValueError('标题不能为空')
                elif name == 'category':
                    val = val or '默认'
                elif name == 'priority' and val not in (0, 1, 2):
                    raise ValueError('优先级无效')
                current = getattr(item, name)
                if current == val:
                    continue
                if base is not None and current != getattr(base, name):
                    raise EditConflict('同一字段已经改变')
                updates[name] = val
            if updates:
                assignments = ', '.join(f'{k}=?' for k in updates)
                changed = self._conn.execute(f'''UPDATE todos SET {assignments},updated_at=?,revision=revision+1
                      WHERE id=? AND uid=? AND revision=? AND deleted_at IS NULL''',
                      (*updates.values(), now_str(), todo_id, item.uid, item.revision)).rowcount
                if not changed:
                    raise EditConflict('任务发生变化')
            self._clear_draft(draft_key)
            return self.get_todo(todo_id)

    def _state(self, item, status, completed, archived, ts):
        # 兼容旧库三态。是否已完成看 completed_at，不从 archived 推断。
        self._conn.execute('''UPDATE todos SET revision=revision+1, status=?,completed_at=?,archived_at=?,updated_at=?
            WHERE id=? AND deleted_at IS NULL''', (status, completed, archived, ts, item.id))
        if bool(completed) != bool(item.completed_at):
            self._conn.execute('INSERT INTO task_events(todo_id,kind,at) VALUES(?,?,?)',
                               (item.id, 'completed' if completed else 'reopened', ts))
        return self.get_todo(item.id)

    def toggle_complete(self, todo_id: int):
        with self._lock, self._conn:
            item = self.get_todo(todo_id)
            if not item:
                return None
            ts = now_str()
            if item.status == 'active':
                return self._state(item, 'completed', ts, None, ts)
            return self._state(item, 'active', None, None, ts)

    def archive_todo(self, todo_id: int, mark_completed_if_active=False):
        with self._lock, self._conn:
            item = self.get_todo(todo_id)
            if not item or item.status == 'archived':
                return item
            ts = now_str()
            completed = item.completed_at or (ts if mark_completed_if_active else None)
            return self._state(item, 'archived', completed, ts, ts)

    def restore_todo(self, todo_id: int, to_status='active'):
        with self._lock, self._conn:
            item = self.get_todo(todo_id)
            if not item:
                return None
            ts = now_str()
            if to_status == 'completed':
                return self._state(item, 'completed', item.completed_at or ts, None, ts)
            return self._state(item, 'active', None, None, ts)

    def _archive_completed(self, cutoff=None):
        ts = now_str()
        sql = "UPDATE todos SET revision=revision+1, status='archived', archived_at=?, updated_at=? WHERE status='completed' AND deleted_at IS NULL"
        params = [ts, ts]
        if cutoff:
            sql += ' AND COALESCE(completed_at,updated_at) < ?'
            params.append(cutoff)
        with self._lock, self._conn:
            return self._conn.execute(sql, params).rowcount

    def archive_all_completed(self):
        return self._archive_completed()

    def run_auto_archive(self, days: int):
        if days <= 0:
            return 0
        cutoff = (datetime.now() - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0)
        return self._archive_completed(cutoff.strftime(TIME_FMT))

    def delete_todo(self, todo_id: int) -> bool:
        with self._lock, self._conn:
            return bool(self._conn.execute('UPDATE todos SET revision=revision+1,deleted_at=? WHERE id=? AND deleted_at IS NULL',
                                           (now_str(), todo_id)).rowcount)

    def undelete(self, todo_id: int):
        with self._lock, self._conn:
            changed = self._conn.execute('UPDATE todos SET revision=revision+1,deleted_at=NULL WHERE id=? AND deleted_at IS NOT NULL',
                                         (todo_id,)).rowcount
            return self.get_todo(todo_id) if changed else None

    def trash(self, limit=100, offset=0):
        with self._lock:
            return [self._row_to_todo(r) for r in self._conn.execute(
                'SELECT * FROM todos WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC,id DESC LIMIT ? OFFSET ?',
                (limit, offset))]

    def list_todos(self, *, statuses=None, category=None, search='', date_from=None, date_to=None, todo_id=None):
        clauses, params = ['deleted_at IS NULL'], []
        if todo_id is not None:
            clauses.append('id=?')
            params.append(todo_id)
        if statuses:
            clauses.append('status IN (' + ','.join('?' for _ in statuses) + ')')
            params.extend(statuses)
        if category and category not in ('全部', '全部分类'):
            clauses.append('category=?')
            params.append(category)
        if search.strip():
            keyword = search.strip().replace('!', '!!').replace('%', '!%').replace('_', '!_')
            clauses.append("(title LIKE ? ESCAPE '!' OR note LIKE ? ESCAPE '!' OR category LIKE ? ESCAPE '!')")
            params.extend([f'%{keyword}%'] * 3)
        if date_from:
            clauses.append('created_at>=?')
            params.append(date_from)
        if date_to:
            clauses.append("created_at < date(?, '+1 day')")
            params.append(date_to)
        sql = 'SELECT * FROM todos WHERE ' + ' AND '.join(clauses) + ''' ORDER BY
            CASE status WHEN 'active' THEN 0 WHEN 'completed' THEN 1 ELSE 2 END, priority DESC, created_at DESC,id DESC'''
        with self._lock:
            return [self._row_to_todo(row) for row in self._conn.execute(sql, params)]

    def get_counts(self):
        with self._lock:
            counts = dict(active=0, completed=0, archived=0)
            counts.update(self._conn.execute('SELECT status,COUNT(*) FROM todos WHERE deleted_at IS NULL GROUP BY status'))
            counts['total'] = sum(counts.values())
            return counts

    def get_review_note(self, period_type: str, period_key: str) -> str:
        with self._lock:
            row = self._conn.execute('SELECT reflection FROM review_notes WHERE period_type=? AND period_key=?',
                                     (period_type, period_key)).fetchone()
            return row[0] if row else ''

    def legacy_notes(self):
        with self._lock:
            return [tuple(r) for r in self._conn.execute('''SELECT period_key,reflection FROM review_notes
                WHERE period_type='day' AND (period_key LIKE 'week-%' OR period_key LIKE '____-__')
                ORDER BY updated_at DESC''')]

    def save_review_note(self, period_type: str, period_key: str, reflection: str) -> ReviewNote:
        with self._lock, self._conn:
            self._conn.execute('''INSERT INTO review_notes(period_type,period_key,reflection,updated_at)
                VALUES(?,?,?,?) ON CONFLICT(period_type,period_key) DO UPDATE SET
                reflection=excluded.reflection, updated_at=excluded.updated_at''',
                (period_type, period_key, reflection, now_str()))
            row = self._conn.execute('SELECT id,period_type,period_key,reflection,updated_at FROM review_notes WHERE period_type=? AND period_key=?',
                                     (period_type, period_key)).fetchone()
            return ReviewNote(*row)

    def load_settings(self) -> AppSettings:
        values = asdict(AppSettings())
        with self._lock:
            for key, raw in self._conn.execute('SELECT key,value FROM settings'):
                if key not in values:
                    continue
                try:
                    value = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                default = values[key]
                if default is None:
                    if value is None or type(value) is int and abs(value) < 100000:
                        values[key] = value
                elif type(value) is type(default) or (type(default) is float and type(value) is int):
                    values[key] = value
        s = AppSettings(**values)
        s.opacity = max(0.25, min(1., s.opacity))
        s.width = max(300, min(10000, s.width))
        s.height = max(380, min(10000, s.height))
        s.corner_radius = max(8, min(32, s.corner_radius))
        if s.auto_archive_days not in (0, 1, 3, 7):
            s.auto_archive_days = 0
        return s

    def save_settings(self, settings: AppSettings):
        self.save_settings_patch(asdict(settings))

    def save_settings_patch(self, changes):
        defaults = vars(AppSettings())
        ranges = {'width': (300,10000), 'height': (380,10000), 'opacity': (0.25,1.), 'corner_radius': (8,32)}
        enums = {'theme': ('light','dark'), 'desktop_layer': ('above_icons','below_icons'),
                 'auto_archive_days': (0,1,3,7)}
        for key, value in changes.items():
            if key not in defaults:
                raise ValueError('未知设置')
            if key in ('pos_x','pos_y'):
                if not (value is None or type(value) is int and abs(value) < 100000):
                    raise ValueError('位置无效')
            elif type(defaults[key]) is not type(value) and not (key == 'opacity' and type(value) is int):
                raise ValueError('设置类型不匹配')
            if key in ranges and not ranges[key][0] <= value <= ranges[key][1]:
                raise ValueError('设置超出范围')
            if key in enums and value not in enums[key]:
                raise ValueError('设置值无效')
        with self._lock, self._conn:
            self._conn.executemany('''INSERT INTO settings(key,value) VALUES(?,?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value WHERE settings.value<>excluded.value''',
                [(k, json.dumps(v, ensure_ascii=False)) for k, v in changes.items()])
