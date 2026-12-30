"""存储层独立测试：只操作每个用例自己的临时库和内存库。"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

# 允许用隔离解释器直接执行本文件，不加载应用入口和业务仓库。
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
try:
    import storage_maintenance as storage
finally:
    sys.path.pop(0)


# 独立保留原版的结构和数据，不依赖待测模块的建表常量。
LEGACY = """
CREATE TABLE IF NOT EXISTS todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '默认',
    priority INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    archived_at TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_todos_status ON todos(status);
CREATE INDEX IF NOT EXISTS idx_todos_created_at ON todos(created_at);
CREATE INDEX IF NOT EXISTS idx_todos_archived_at ON todos(archived_at);
CREATE TABLE IF NOT EXISTS review_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    period_type TEXT NOT NULL,
    period_key TEXT NOT NULL,
    reflection TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    UNIQUE(period_type, period_key)
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO todos (id, title, status, created_at, updated_at, completed_at) VALUES
    (2, '已完成', 'completed', '2025-01-01', '2025-01-02', '2025-01-02'),
    (7, '完成后归档', 'archived', '2025-01-01', '2025-01-04', '2025-01-03'),
    (8, '直接归档', 'archived', '2025-01-01', '2025-01-05', NULL),
    (9, '进行中', 'active', '2025-01-01', '2025-01-01', NULL);
INSERT INTO review_notes(period_type,period_key,reflection,updated_at)
    VALUES ('day','2025-01-01','旧复盘','2025-01-02');
INSERT INTO settings VALUES ('主题', '浅色');
"""


def scalar(conn, sql):
    return conn.execute(sql).fetchone()[0]


def rows(conn, sql):
    return [tuple(row) for row in conn.execute(sql)]


class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "待办.db"
        self.backups = self.root / "backups"
        self.db = self.connect(self.path)

    def connect(self, path):
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        self.addCleanup(conn.close)
        return conn

    def init(self):
        storage.initialize(self.db, self.path)

    def put(self, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('主题', ?)", (value,))

    def assert_live(self, value):
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute("SELECT value FROM settings WHERE key='主题'").fetchone()["value"], value)
        self.assertEqual(scalar(self.db, "PRAGMA journal_mode"), "wal")
        self.assertEqual(scalar(self.db, "PRAGMA foreign_keys"), 1)
        self.put("仍可写入")
        self.assertEqual(scalar(self.db, "SELECT value FROM settings WHERE key='主题'"), "仍可写入")

    def assert_standalone(self, path, version):
        self.assertEqual(path.parent, self.backups)
        self.assertTrue(path.is_file())
        for suffix in ("-wal", "-shm", "-journal"):
            self.assertFalse(Path(str(path) + suffix).exists())
        with closing(sqlite3.connect(path)) as snap:
            self.assertEqual(scalar(snap, "PRAGMA journal_mode"), "delete")
            self.assertEqual(scalar(snap, "PRAGMA integrity_check"), "ok")
            self.assertEqual(scalar(snap, "PRAGMA user_version"), version)

    def test_empty_file_and_memory(self):
        for db, path, mode in ((self.db, self.path, "wal"),
                               (self.connect(":memory:"), Path(":memory:"), "memory")):
            with self.subTest(mode=mode):
                storage.initialize(db, path)
                storage.initialize(db, path)
                self.assertEqual(scalar(db, "PRAGMA journal_mode"), mode)
                self.assertEqual(scalar(db, "PRAGMA foreign_keys"), 1)
                self.assertEqual(scalar(db, "PRAGMA user_version"), 2)
                self.assertEqual(rows(db, "SELECT name FROM sqlite_schema WHERE type='table' "
                                          "AND name NOT LIKE 'sqlite_%' ORDER BY name"),
                                 [("drafts",), ("review_notes",), ("settings",), ("task_events",), ("todos",)])
                with db:
                    db.execute("INSERT INTO todos(uid,title,created_at,updated_at) VALUES (lower(hex(randomblob(16))),'新任务','a','a')")
                    db.execute("INSERT INTO task_events(todo_id,kind,at) VALUES (1,'completed','b')")
                    db.execute("INSERT INTO task_events(todo_id,kind,at) VALUES (1,'completed','b')")
                    with self.assertRaises(sqlite3.IntegrityError):
                        db.execute("INSERT INTO task_events(todo_id,kind,at) VALUES (2,'completed','b')")
                self.assertEqual(rows(db, "SELECT status,note,category,priority,sort_order,deleted_at FROM todos"),
                                 [("active", "", "默认", 0, 0, None)])
                self.assertEqual(scalar(db, "SELECT count(*) FROM pragma_index_list('task_events')"), 2)
                with db:
                    db.execute("DELETE FROM todos")
                self.assertEqual(scalar(db, "SELECT count(*) FROM task_events"), 0)
        self.assertIsNone(storage.auto_backup(db, path))
        with self.assertRaises(ValueError):
            storage.backup(db, path)
        self.assertFalse(self.backups.exists())

    def test_current_startup_checks_only_schema_and_version(self):
        self.init()
        statements = []
        self.db.set_trace_callback(statements.append)
        try:
            self.init()
        finally:
            self.db.set_trace_callback(None)
        sql = "\n".join(statements).lower()
        self.assertIn("sqlite_schema", sql)
        self.assertNotIn("integrity_check", sql)
        self.assertNotIn("foreign_key_check", sql)
        self.assertNotIn("from main.todos", sql)
        self.db.execute("DROP INDEX idx_task_events_kind_at")
        with self.assertRaises(ValueError):
            self.init()
        self.assertFalse(self.backups.exists())

    def test_legacy_snapshot_and_backfill_only_once(self):
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(LEGACY)
        self.init()
        self.init()
        snapshot, = self.backups.iterdir()
        self.assertTrue(snapshot.name.startswith("pre_upgrade-"))
        self.assert_standalone(snapshot, 0)
        with closing(sqlite3.connect(snapshot)) as old:
            self.assertEqual(scalar(old, "SELECT count(*) FROM todos"), 4)
            self.assertNotIn("deleted_at", [r[1] for r in old.execute("PRAGMA table_info(todos)")])
            self.assertIsNone(old.execute("SELECT name FROM sqlite_schema WHERE name='task_events'").fetchone())
        self.assertEqual(rows(self.db, "SELECT todo_id,kind,at FROM task_events ORDER BY todo_id"),
                         [(2, "completed", "2025-01-02"), (7, "completed", "2025-01-03")])
        self.assertEqual(scalar(self.db, "SELECT reflection FROM review_notes"), "旧复盘")
        self.assertEqual(scalar(self.db, "SELECT value FROM settings"), "浅色")
        with self.db:
            self.db.execute("DELETE FROM task_events WHERE todo_id=2")
            self.db.execute("UPDATE todos SET deleted_at='今天' WHERE id=7")
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.execute("INSERT INTO review_notes(period_type,period_key,updated_at) "
                                "VALUES ('day','2025-01-01','今天')")
        self.init()
        self.assertEqual(scalar(self.db, "SELECT count(*) FROM task_events"), 1)
        self.assertEqual(rows(self.db, "SELECT status,deleted_at FROM todos WHERE id=7"), [("archived", "今天")])

    def test_legacy_memory_no_files(self):
        db = self.connect(":memory:")
        db.executescript(LEGACY)
        storage.initialize(db, Path(":memory:"))
        self.assertEqual(scalar(db, "SELECT count(*) FROM task_events"), 2)
        self.assertFalse(self.backups.exists())

    def test_unknown_structure_or_version_untouched(self):
        for script in ("CREATE TABLE other(x)", "PRAGMA user_version=42", LEGACY + "PRAGMA user_version=1",
                       LEGACY + "ALTER TABLE todos ADD COLUMN extra TEXT",
                       LEGACY.replace(",\n    UNIQUE(period_type, period_key)", ""),
                       LEGACY + "CREATE TRIGGER unexpected AFTER DELETE ON todos BEGIN DELETE FROM settings; END;",
                       LEGACY + "PRAGMA application_id=4"):
            with self.subTest(case=script[-55:]), tempfile.TemporaryDirectory(dir=self.root) as folder:
                path = Path(folder) / "unknown.db"
                with closing(sqlite3.connect(path)) as db:
                    db.row_factory = sqlite3.Row
                    db.executescript(script)
                    before = path.read_bytes()
                    with self.assertRaises(ValueError):
                        storage.initialize(db, path)
                    self.assertFalse(db.in_transaction)
                    self.assertEqual(before, path.read_bytes())
                    self.assertFalse((path.parent / "backups").exists())

    def test_invalid_snapshot_aborts_before_upgrade(self):
        self.db.executescript(LEGACY + "UPDATE todos SET status='deleted' WHERE id=2")
        with self.assertRaises(ValueError):
            self.init()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(scalar(self.db, "PRAGMA user_version"), 0)
        self.assertEqual(scalar(self.db, "SELECT count(*) FROM pragma_table_info('todos')"), 11)
        self.assertFalse(list(self.backups.glob("*")))

    def test_upgrade_ddl_failure_rolls_back_all_changes(self):
        self.db.executescript(LEGACY)

        def deny_index(action, name, *_):
            if action == sqlite3.SQLITE_CREATE_INDEX and name == "idx_todos_deleted_at":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.db.set_authorizer(deny_index)
        with self.assertRaises(sqlite3.DatabaseError):
            self.init()
        self.db.set_authorizer(None)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(scalar(self.db, "PRAGMA user_version"), 0)
        self.assertEqual(scalar(self.db, "SELECT count(*) FROM pragma_table_info('todos')"), 11)
        self.assertEqual(scalar(self.db, "SELECT count(*) FROM sqlite_schema WHERE name='task_events'"), 0)
        snapshot, = self.backups.iterdir()
        self.assert_standalone(snapshot, 0)
        self.init()
        self.assertEqual(scalar(self.db, "SELECT count(*) FROM task_events"), 2)

    def test_online_backup_and_restore_current_with_live_wal(self):
        self.init()
        self.db.execute("PRAGMA wal_autocheckpoint=0")
        self.put("之前")
        with self.db:
            self.db.execute("INSERT INTO todos(uid,title,created_at,updated_at,deleted_at) VALUES (lower(hex(randomblob(16))),'任务','a','a','b')")
            self.db.execute("INSERT INTO task_events(todo_id,kind,at) VALUES (1,'completed','a')")
        source = storage.backup(self.db, self.path)
        self.assert_standalone(source, 2)
        self.put("当前")
        with self.db:
            self.db.execute("DELETE FROM todos")
        previous = storage.restore(self.db, self.path, source)
        self.assertNotEqual(previous, source)
        self.assert_standalone(previous, 2)
        with closing(sqlite3.connect(previous)) as db:
            self.assertEqual(scalar(db, "SELECT value FROM settings"), "当前")
            self.assertEqual(scalar(db, "SELECT count(*) FROM task_events"), 0)
        with closing(sqlite3.connect(self.path)) as fresh:
            self.assertEqual(scalar(fresh, "SELECT value FROM settings"), "之前")
            self.assertEqual(scalar(fresh, "SELECT deleted_at FROM todos"), "b")
            self.assertEqual(scalar(fresh, "SELECT count(*) FROM task_events"), 1)
        self.assert_live("之前")

    def test_restore_legacy_with_live_wal_and_different_page_size(self):
        self.init()
        self.put("当前")
        source = self.root / "旧库 #1 %.db"
        old = self.connect(source)
        old.execute("PRAGMA page_size=8192")
        old.execute("PRAGMA journal_mode=WAL")
        old.executescript(LEGACY)
        with old:
            old.execute("UPDATE settings SET value='旧库未检查点的内容'")
        previous = storage.restore(self.db, self.path, source)
        self.assert_standalone(previous, 2)
        self.assertEqual(scalar(old, "PRAGMA user_version"), 0)
        self.assertEqual(scalar(old, "SELECT count(*) FROM pragma_table_info('todos')"), 11)
        self.assertEqual(scalar(self.db, "SELECT count(*) FROM task_events"), 2)
        self.assert_live("旧库未检查点的内容")

    def test_invalid_restore_sources_do_not_replace_live_database(self):
        self.init()
        self.put("保留")
        bad = self.root / "损坏.db"
        bad.write_bytes(b"not a sqlite database" * 64)
        empty = self.root / "empty.db"
        empty.touch()
        future = self.root / "future.db"
        self.connect(future).executescript(LEGACY + "PRAGMA user_version=55")
        missing = self.root / "missing.db"
        wrong = self.root / "wrong.db"
        self.connect(wrong).executescript(LEGACY + "DROP TABLE settings")
        orphan = self.root / "orphan.db"
        other = self.connect(orphan)
        storage.initialize(other, orphan)
        other.executescript("PRAGMA foreign_keys=OFF; INSERT INTO task_events VALUES (1,888,'completed','a');")
        for source in (bad, empty, future, missing, self.path, wrong, orphan):
            with self.subTest(source=source), self.assertRaises((ValueError, sqlite3.DatabaseError, OSError)):
                storage.restore(self.db, self.path, source)
            self.assertEqual(scalar(self.db, "SELECT value FROM settings"), "保留")
        self.assertFalse(missing.exists())
        self.assertFalse(self.backups.exists())
        self.assert_live("保留")

    def test_failed_destination_write_preserves_connection(self):
        self.init()
        self.put("源库")
        source = storage.backup(self.db, self.path)
        self.put("当前")
        # 未耗尽的查询游标阻止 SQLite 以此连接为目标启动写事务。
        with closing(self.db.execute("SELECT name FROM sqlite_schema")) as cursor:
            cursor.fetchone()
            with self.assertRaises(sqlite3.OperationalError):
                storage.restore(self.db, self.path, source)
        self.assert_live("当前")

    def test_failed_post_restore_check_reverts_in_place(self):
        self.init()
        self.put("源库")
        source = storage.backup(self.db, self.path)
        self.put("当前")
        seen = []

        def fail_check(conn):
            seen.append(scalar(conn, "SELECT value FROM settings"))
            raise sqlite3.OperationalError("模拟提交后复核失败")

        with patch.object(storage, "_check_restored", side_effect=fail_check):
            with self.assertRaisesRegex(sqlite3.OperationalError, "复核失败"):
                storage.restore(self.db, self.path, source)
        self.assertEqual(seen, ["源库"])
        self.assert_live("当前")

    def test_active_transaction_is_not_committed_or_discarded(self):
        self.init()
        self.db.execute("INSERT INTO settings VALUES ('主题','未提交')")
        for method, args in ((storage.initialize, ()), (storage.backup, ()),
                             (storage.auto_backup, ()), (storage.restore, (self.path,))):
            with self.subTest(method=method.__name__), self.assertRaises(sqlite3.ProgrammingError):
                method(self.db, self.path, *args)
            self.assertTrue(self.db.in_transaction)
        self.db.rollback()
        self.assertEqual(scalar(self.db, "SELECT count(*) FROM settings"), 0)
        self.assertFalse(self.backups.exists())

    def test_daily_retention_is_scoped_to_database_and_kind(self):
        self.db.executescript(LEGACY)
        self.init()
        upgrade, = self.backups.iterdir()
        manual = storage.backup(self.db, self.path)
        before_restore = storage.restore(self.db, self.path, manual)
        other_path = self.root / "另一份.db"
        other = self.connect(other_path)
        storage.initialize(other, other_path)
        days = []
        with patch.object(storage, "datetime") as clock:
            start = datetime(2025, 12, 26, 0, 1)
            clock.now.return_value = start
            other_backup = storage.auto_backup(other, other_path)
            for i in range(10):
                clock.now.return_value = start + timedelta(days=i)
                self.put(str(i))
                days.append(storage.auto_backup(self.db, self.path))
                clock.now.return_value += timedelta(hours=23, minutes=58)
                self.put("同日后续变更")
                self.assertIsNone(storage.auto_backup(self.db, self.path))
        self.assertEqual(set(self.backups.iterdir()), {upgrade, manual, before_restore, other_backup, *days[-7:]})
        with closing(sqlite3.connect(days[-1])) as last:
            self.assertEqual(scalar(last, "SELECT value FROM settings"), "9")


if __name__ == "__main__":
    unittest.main()
