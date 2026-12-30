"""离屏验证按需备份；只创建临时 SQLite 库，不加载主窗或系统集成。"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from time import monotonic
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PyQt6.QtCore import QCoreApplication, QEvent, QObject, QThread, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from src import storage_maintenance as storage
from src.backup_jobs import BackupJobs


class BackupJobsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "模拟 待办#100%.db"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        storage.initialize(self.db, self.path)
        with self.db:
            self.db.execute("INSERT INTO settings VALUES ('模拟', '已提交')")

        self.owner = QObject()
        self.jobs = BackupJobs(self.path, self.owner)
        self.addCleanup(self.jobs.finish)
        self.results = []
        self.failures = []
        self.notifications = []
        # 直接连接，避免测试端的排队连接掩盖错误的信号发出线程。
        self.jobs.finished.connect(self.on_finished, Qt.ConnectionType.DirectConnection)
        self.jobs.failed.connect(self.on_failed, Qt.ConnectionType.DirectConnection)

    def on_finished(self, kind, result):
        self.notifications.append((threading.get_ident(), self.jobs.busy()))
        self.results.append((kind, result))

    def on_failed(self, kind, reason):
        self.notifications.append((threading.get_ident(), self.jobs.busy()))
        self.failures.append((kind, reason))

    def wait_for_result(self):
        deadline = monotonic() + 5
        while self.jobs.busy() and monotonic() < deadline:
            QTest.qWait(5)
        self.assertFalse(self.jobs.busy())
        self.assertEqual(self.notifications, [(threading.get_ident(), False)])
        self.notifications.clear()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertFalse(self.jobs.findChildren(QThread))

    def assert_snapshot(self, path):
        self.assertIsInstance(path, Path)
        self.assertTrue(path.is_file())
        with closing(sqlite3.connect(path)) as snapshot:
            self.assertEqual(snapshot.execute("SELECT value FROM settings").fetchall(), [("已提交",)])
            self.assertEqual(snapshot.execute("PRAGMA integrity_check").fetchone(), ("ok",))

    def test_manual_read_only_worker_does_not_block_writer_or_accept_another_job(self):
        entered, release = threading.Event(), threading.Event()
        worker_ids, write_errors = [], []
        backup = storage.backup

        def paused_backup(source, path):
            worker_ids.append(threading.get_ident())
            try:
                source.execute("DELETE FROM settings WHERE 0")
            except sqlite3.OperationalError as exc:
                write_errors.append(exc.sqlite_errorcode)
            finally:
                # Python 的 sqlite3 在只读写入失败前也会隐式 BEGIN。
                source.rollback()
            entered.set()
            if not release.wait(5):
                raise TimeoutError
            return backup(source, path)

        self.assertFalse(self.jobs.busy())
        self.assertFalse(self.jobs.findChildren(QThread))
        with patch.object(storage, "backup", paused_backup):
            self.assertTrue(self.jobs.start("manual"))
            try:
                self.assertTrue(entered.wait(5))
                self.assertNotEqual(worker_ids, [threading.get_ident()])
                self.assertEqual(write_errors, [sqlite3.SQLITE_READONLY])
                self.assertTrue(self.jobs.busy())
                self.assertFalse(self.jobs.start("auto"))
                self.assertFalse(self.jobs.start("manual"))
                self.db.execute("UPDATE settings SET value='未提交'")
            finally:
                release.set()
            self.wait_for_result()
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(self.failures, [])
        (kind, path), = self.results
        self.assertEqual(kind, "manual")
        self.assert_snapshot(path)

    def test_auto_returns_path_then_none_on_same_day(self):
        with patch.object(storage, "datetime") as clock:
            clock.now.return_value = datetime(2026, 5, 6)
            for _ in range(2):
                self.assertTrue(self.jobs.start("auto"))
                self.wait_for_result()
        target = self.path.parent / "backups" / f"auto-2026-05-06-{self.path.name}"
        self.assertEqual(self.results, [("auto", target), ("auto", None)])
        self.assertEqual(self.failures, [])
        self.assert_snapshot(target)

    def test_errors_are_sanitized_and_allow_retry(self):
        private = f"{self.path} 模拟隐私内容"
        for error in (OSError, sqlite3.DatabaseError, ValueError, RuntimeError):
            with self.subTest(error=error), patch.object(storage, "auto_backup", side_effect=error(private)):
                self.assertTrue(self.jobs.start("auto"))
                self.wait_for_result()
                kind, reason = self.failures.pop()
                self.assertEqual(kind, "auto")
                self.assertTrue(reason)
                for token in (self.path.name, self.path.parent.name, "模拟隐私内容"):
                    self.assertNotIn(token, reason)
        self.assertEqual(self.results, [])
        self.assertTrue(self.jobs.start("manual"))
        self.wait_for_result()
        self.assert_snapshot(self.results[0][1])

    def test_missing_source_is_not_created(self):
        self.db.close()
        self.path.unlink()
        self.assertTrue(self.jobs.start("manual"))
        self.wait_for_result()
        self.assertFalse(self.path.exists())
        self.assertEqual(self.results, [])
        self.assertEqual(self.failures[0][0], "manual")
        self.assertNotIn(self.path.name, self.failures[0][1])

    def test_memory_and_unknown_kind_never_start(self):
        memory = BackupJobs(Path(":memory:"), self.owner)
        with patch.object(storage, "_open_source") as opened:
            self.assertFalse(memory.start("manual"))
            self.assertFalse(memory.start("auto"))
            self.assertFalse(self.jobs.start("pre_restore"))
            memory.finish()
            self.assertFalse(self.owner.findChildren(QThread))
            opened.assert_not_called()
        self.assertFalse(self.jobs.busy())
        self.assertFalse(self.notifications)

    def test_finish_waits_for_snapshot_without_event_loop_and_silences_result(self):
        self.assertTrue(self.jobs.start("manual"))
        self.jobs.finish()
        self.jobs.finish()
        self.assertFalse(self.jobs.busy())
        self.assertFalse(self.jobs.start("auto"))
        path, = (self.path.parent / "backups").glob("manual-*")
        self.assert_snapshot(path)
        self.app.processEvents()
        self.assertFalse(self.notifications)

    def test_owner_destruction_also_drains_worker_before_deleting_children(self):
        self.assertTrue(self.jobs.start("auto"))
        self.owner.deleteLater()
        QCoreApplication.sendPostedEvents(self.owner, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        path, = (self.path.parent / "backups").glob("auto-*")
        self.assert_snapshot(path)
        self.assertFalse(self.notifications)

    def test_finish_discards_failure_already_queued_to_main_thread(self):
        with patch.object(storage, "auto_backup", side_effect=RuntimeError):
            self.assertTrue(self.jobs.start("auto"))
            self.assertTrue(self.jobs.findChild(QThread).wait(5000))
        self.assertTrue(self.jobs.busy())
        self.assertFalse(self.jobs.start("manual"))
        self.jobs.finish()
        self.app.processEvents()
        self.assertFalse(self.jobs.busy())
        self.assertFalse(self.notifications)


if __name__ == "__main__":
    unittest.main()
