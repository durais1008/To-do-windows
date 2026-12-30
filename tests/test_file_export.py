"""真正的文件库、后台写出、取消和原文件保护，测试仅触及临时目录。"""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.database import TodoDatabase
from src.review_export import ReviewExport


class FileExportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / 'todo.db'
        self.out = self.folder / 'report.md'
        self.db = TodoDatabase(self.path)
        self.addCleanup(self.db.close)
        self.out.write_text('原件',encoding='utf-8')
        self.db.add_todo('第一项',note='私人备注',category='工作')
        self.db.save_review_note('day','2026-01-01','不能外发')
        self.db.add_todo('私人事项',category='生活')

    def worker(self):
        job = ReviewExport(self.path,self.out)
        self.addCleanup(job.discard)
        job.start(dict(category='工作', reflection_key='2026-01-01'))
        return job

    def finish(self, job):
        job._thread.join(timeout=10)
        self.assertFalse(job.running())

    def test_large_file_output_matches_scope(self):
        with self.db._conn:
            self.db._conn.executemany('''INSERT INTO todos(uid,title,category,created_at,updated_at)
                VALUES(?,?,'工作','2026-01-01','2026-01-01')''',
                [(f'{i:032x}', f'row-{i:05d}') for i in range(5000)])
        job=self.worker();self.finish(job)
        self.assertTrue(job.publish())
        text=self.out.read_text(encoding='utf-8')
        self.assertEqual(text.count('- [ ]'),5001)
        self.assertIn('row-04999',text)
        self.assertIn('row-00000',text)
        for marker in ('私人事项','私人备注','不能外发'):
            self.assertNotIn(marker,text)

    def test_cancel_and_retry(self):
        ready=threading.Event();resume=threading.Event()
        def slow(*args, **kwargs):
            yield '临时数据'
            ready.set();resume.wait(3)
            yield '不应落盘'
        with patch('src.review_export.iter_review_markdown',side_effect=slow):
            job=self.worker()
            self.assertTrue(ready.wait(3))
            job.cancel();resume.set();self.finish(job)
            self.assertFalse(job.publish());job.discard()
        self.assertFalse(list(self.folder.glob('.review-*.tmp')))
        self.assertEqual(self.out.read_text(encoding='utf-8'),'原件')
        job=self.worker();self.finish(job);self.assertTrue(job.publish())
        self.assertIn('第一项',self.out.read_text(encoding='utf-8'))

    def test_failure_after_staging_and_external_change(self):
        job=self.worker();self.finish(job)
        with patch('src.review_export.os.replace',side_effect=PermissionError('模拟占用')):
            with self.assertRaises(PermissionError):
                job.publish()
        job.discard()
        self.assertEqual(self.out.read_text(encoding='utf-8'),'原件')
        job=self.worker();self.finish(job)
        self.out.write_text('外部改动',encoding='utf-8')
        with self.assertRaises(OSError):
            job.publish()
        job.discard()
        self.assertEqual(self.out.read_text(encoding='utf-8'),'外部改动')
        self.assertFalse(list(self.folder.glob('.review-*.tmp')))
