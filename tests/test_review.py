"""仅用内存 SQLite 验证复盘，不初始化应用、Qt 或真实数据库。"""

from __future__ import annotations

import sqlite3
import sys
import unittest
from datetime import date
from pathlib import Path
from threading import RLock
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.review import ReviewMixin, iter_review_markdown, period_bounds


class MemoryReview(ReviewMixin):
    def __init__(self):
        self._lock = RLock()
        self._conn = sqlite3.connect(":memory:")
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript("""
            CREATE TABLE todos (
                id INTEGER PRIMARY KEY, title TEXT, category TEXT, note TEXT,
                priority INTEGER DEFAULT 0, status TEXT, created_at TEXT,
                completed_at TEXT, archived_at TEXT, deleted_at TEXT
            );
            CREATE TABLE task_events (
                id INTEGER PRIMARY KEY, todo_id INTEGER NOT NULL, kind TEXT NOT NULL, at TEXT NOT NULL
            );
            CREATE TABLE review_notes (period_type TEXT, period_key TEXT, reflection TEXT);
        """)
        self.converted = []

    def _row_to_todo(self, row):
        self.converted.append(row["id"])
        return SimpleNamespace(id=row["id"], title=row["title"], completed_at=row["completed_at"])

    def get_review_note(self, period_type, period_key):
        row = self._conn.execute(
            "SELECT reflection FROM review_notes WHERE period_type = ? AND period_key = ?",
            (period_type, period_key),
        ).fetchone()
        return row["reflection"] if row else ""

    def add(self, title, created, *, category="工作", note="", status="active", completed=None,
            archived=None, deleted=None, history=(), priority=0):
        cur = self._conn.execute("""
            INSERT INTO todos (title, created_at, category, note, status, completed_at, archived_at,
                               deleted_at, priority)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (title, created, category, note, status, completed, archived, deleted, priority))
        # history 是重开前的事件；当前完成的任务也有对应事件（含迁移记录）。
        events = [*history, completed] if completed else history
        self._conn.executemany(
            "INSERT INTO task_events (todo_id, kind, at) VALUES (?, 'completed', ?)",
            [(cur.lastrowid, at) for at in events],
        )
        return cur.lastrowid


class TestReview(unittest.TestCase):
    def setUp(self):
        self.db = MemoryReview()
        self.addCleanup(self.db._conn.close)

    def test_period_bounds_and_note_keys(self):
        today = date(2026, 1, 3)
        selected = "2024-02-29"
        end = today.isoformat()
        expected = [
            (end, end, "今日", "day", end),
            ("2025-12-28", end, "近7天", "rolling7", end),
            ("2026-01-01", end, "本月", "month", "2026-01"),
            (None, None, "全部历史", "all", "全部"),
            (selected, selected, selected, "day", selected),
        ]
        for index, bounds in enumerate(expected):
            with self.subTest(index=index):
                self.assertEqual(period_bounds(index, selected, today), bounds)
        self.assertEqual(period_bounds(3, selected, date(2027, 4, 1)), expected[3])

    def test_union_and_rate_differ_from_current_status_and_event_count(self):
        self.db.add("曾完成又重开", "2026-01-31 22:00:00",
                    history=("2026-02-01 01:00:00", "2026-02-02 02:00:00"))
        self.db.add("完成后归档", "2026-02-01 07:00:00", status="archived",
                    completed="2026-02-01 08:00:00", archived="2026-02-01 09:00:00")
        self.db.add("直接归档", "2026-02-01 08:00:00", status="archived", category="学习")
        self.db.add("期后完成", "2026-02-01 09:00:00", status="completed",
                    completed="2026-02-03 00:00:00")
        self.db.add("期外任务", "2026-01-31 23:59:59")
        result = self.db.get_review_data(date_from="2026-02-01", date_to="2026-02-02")
        stats = result["stats"]
        self.assertEqual((stats["total"], stats["created_count"], stats["done_count"]), (4, 3, 2))
        self.assertEqual((stats["active"], stats["completed"], stats["archived"]), (1, 1, 2))
        self.assertEqual(stats["finished_count"], 2)
        self.assertEqual(stats["completion_rate"], 66.7)
        self.assertEqual(stats["by_category"], {"工作": 3, "学习": 1})
        self.assertEqual(stats["avg_duration_sec"], (28 + 1) * 3600 / 2)
        self.assertEqual(stats["avg_duration_text"], "14小时30分")
        self.assertEqual([(d, len(items)) for d, items in result["by_day"]],
                         [("2026-02-02", 1), ("2026-02-01", 3)])
        self.assertEqual(result["items"][0].title, "曾完成又重开")
        self.assertIsNone(result["items"][0].completed_at)

    def test_only_events_in_range_and_last_event_wins(self):
        self.db.add("跨月", "2024-01-31 23:59:59", status="completed",
                    history=("2024-02-01 00:00:00", "2024-02-29 23:59:59", "2024-02-29 09:05:00"),
                    completed="2024-03-01 00:00:00")
        self.db._conn.execute("INSERT INTO task_events VALUES (5, 1, 'reopened', '2024-02-03 00:00:00')")
        data = self.db.get_review_data(date_from="2024-02-01", date_to="2024-02-29")
        self.assertEqual(data["by_day"][0][0], "2024-02-29")
        stats = data["stats"]
        self.assertEqual((stats["created_count"], stats["done_count"], stats["total"]), (0, 1, 1))
        self.assertEqual(stats["completion_rate"], 0.0)
        self.assertEqual(stats["avg_duration_sec"], 29 * 86400)
        self.assertEqual(self.db.get_review_data(date_to="2024-01-31")["stats"]["done_count"], 0)
        self.assertEqual(self.db.get_review_data(date_from="2024-03-02")["items"], [])
        self.assertEqual(self.db.get_dates_with_activity(2024, 2), {"2024-02-01", "2024-02-29"})

    def test_created_and_completed_on_different_days_then_reopened(self):
        created = "2026-05-01 22:30:00"
        completed = "2026-05-02 08:00:00"
        self.db.add("跨日后重开", created, history=(completed,))
        data = self.db.get_review_data()
        self.assertEqual(data["by_day"], [("2026-05-02", data["items"])])
        self.assertEqual(data["stats"]["total"], 1)
        self.assertEqual(data["stats"]["done_count"], 1)
        self.assertEqual(data["stats"]["completion_rate"], 0.0)
        self.assertEqual(self.db.get_month_day_summary(2026, 5), {
            "2026-05-01": {"total": 1, "finished": 0, "has_note": False},
            "2026-05-02": {"total": 1, "finished": 1, "has_note": False},
        })
        report = self.db.export_review_markdown(status_filter="active", include_times=True)
        self.assertIn("[ ] **跨日后重开**", report)
        self.assertIn(created, report)
        self.assertIn(completed, report)

    def test_daily_union_notes_and_reopened_events(self):
        self.db.add("反复完成", "2026-01-01 00:00:00", history=(
            "2026-01-01 01:00:00", "2026-01-01 02:00:00", "2026-01-02 03:00:00"))
        self.db.add("未完成归档", "2026-01-01 01:00:00", status="archived")
        self.db._conn.executemany("INSERT INTO review_notes VALUES (?, ?, ?)", [
            ("day", "2026-01-01", "当天"), ("day", "2026-01-03", "仅心得"),
            ("day", "2026-01-04", " \t\n"), ("day", "2026-02-01", "下个月"),
            ("rolling7", "2026-01-02", "不是日心得"),
        ])
        self.assertEqual(self.db.get_month_day_summary(2026, 1), {
            "2026-01-01": {"total": 2, "finished": 1, "has_note": True},
            "2026-01-02": {"total": 1, "finished": 1, "has_note": False},
            "2026-01-03": {"total": 0, "finished": 0, "has_note": True},
        })
        only_notes = self.db.get_month_day_summary(2026, 1, status_filter="done")
        self.assertEqual(set(only_notes), {"2026-01-01", "2026-01-03"})
        self.assertTrue(all(info["total"] == 0 for info in only_notes.values()))

    def test_filters_and_export_match_calendar(self):
        created = "2025-12-31 22:00:00"
        done = "2026-01-01 01:00:00"
        self.db.add("目标", created, note="复核\nSQL", status="archived", completed=done,
                    archived="2026-01-02 10:00:00")
        self.db.add("SQL 分类错误", created, category="生活", status="completed", completed=done)
        self.db.add("SQL 仅归档", done, status="archived")
        self.db.add("SQL 仍进行中", done, history=(done,))
        self.db.add("关键词不符", done, status="completed", completed=done)
        self.db.add("SQL 在区间外", created, status="completed", completed=created)
        self.db._conn.executemany("INSERT INTO review_notes VALUES (?, ?, ?)", [
            ("day", "2026-01-01", "每日心得"), ("rolling7", "2026-01-01", "七日心得"),
        ])
        filters = dict(search=" sql ", category="工作", status_filter="done")
        summary = self.db.get_month_day_summary(2026, 1, **filters)
        self.assertEqual(summary["2026-01-01"], {"total": 1, "finished": 1, "has_note": True})
        query = dict(date_from="2026-01-01", date_to="2026-01-01", **filters)
        self.assertEqual([t.title for t in self.db.get_review_data(**query)["items"]], ["目标"])
        report = self.db.export_review_markdown(**query, reflection_key="2026-01-01",
                                                reflection_type="rolling7", range_label="测试复盘",
                                                include_reflection=True, include_times=True)
        for text in ("测试复盘", "七日心得", "目标", created, done, "2026-01-02 10:00:00",
                     "期内创建", "期内完成", "完成率", "平均完成耗时", "[x]"):
            self.assertIn(text, report)
        for text in ("每日心得", "分类错误", "仅归档", "仍进行中", "关键词不符", "在区间外"):
            self.assertNotIn(text, report)
        default = self.db.export_review_markdown(reflection_key="2026-01-01", include_reflection=True)
        self.assertIn("每日心得", default)
        self.assertIn("[ ] **SQL 仅归档**", default)
        self.assertIn("[ ] **SQL 仍进行中**", default)

    def test_export_is_private_with_and_without_filters_and_flags_are_independent(self):
        key = "2026-03-04"
        self.db.add("公开标题", key + " 01:12:34", note="仅备注可见\nneedle", status="archived",
                    completed=key + " 09:08:07", archived=key + " 17:03:02")
        self.db.add("旁项", key + " 20:00:00", category="生活")
        self.db._conn.execute("INSERT INTO review_notes VALUES ('day', ?, '仅心得可见')", (key,))
        filtered = dict(search="  NEEDLE  ", category="工作", status_filter="done")
        for filters in ({}, filtered):
            with self.subTest(filters=filters):
                calls = []
                self.db._conn.set_trace_callback(calls.append)
                report = self.db.export_review_markdown(reflection_key=key, **filters)
                self.assertEqual(report, "".join(iter_review_markdown(self.db._conn, reflection_key=key, **filters)))
                self.db._conn.set_trace_callback(None)
                self.assertFalse(any("review_notes" in sql for sql in calls))
                self.assertIn("公开标题", report)
                self.assertIn("### " + key, report)
                self.assertEqual("旁项" in report, not filters)
                for hidden in ("仅备注可见", "needle", "NEEDLE", "仅心得可见", "复盘心得", "导出时间", "耗时"):
                    self.assertNotIn(hidden, report)
                self.assertNotRegex(report, r"\d\d:\d\d")

        for mask in range(16):
            with self.subTest(mask=mask):
                options = dict(include_reflection=bool(mask & 1), include_notes=bool(mask & 2),
                               include_times=bool(mask & 4), include_search=bool(mask & 8))
                report = self.db.export_review_markdown(reflection_key=key, **filtered, **options)
                self.assertEqual("仅心得可见" in report, options["include_reflection"])
                self.assertEqual("整个周期" in report, options["include_reflection"])
                self.assertEqual("  > 仅备注可见\n  > needle" in report, options["include_notes"])
                self.assertEqual("关键词 NEEDLE" in report, options["include_search"])
                for stamp in ("01:12:34", "09:08:07", "17:03:02", "导出时间", "耗时"):
                    self.assertEqual(stamp in report, options["include_times"])
                self.assertNotIn("旁项", report)
        self.assertNotIn("仅心得可见", self.db.export_review_markdown(reflection_key=key, include_reflection="False"))

    def test_streaming_export_has_no_full_page_fetch_and_handles_no_matches(self):
        for i in range(350):
            self.db.add(str(i), "2026-01-01 01:02:03", note="正文" * 100)
        calls = []
        self.db._conn.set_trace_callback(calls.append)
        chunks = iter_review_markdown(self.db._conn)
        self.assertIn("待办复盘报告", next(chunks))
        self.assertEqual(len(calls), 1)  # 首块可在时间线打开前消费
        timeline = [chunk for chunk in chunks if chunk.startswith("- [ ]")]
        self.assertEqual(len(timeline), 350)
        self.assertIn("**349**", timeline[0])
        self.assertIn("**0**", timeline[-1])
        self.assertNotIn("t.note", calls[-1])
        self.assertEqual(self.db.converted, [])
        empty = self.db.export_review_markdown(search="无命中隐私词", reflection_key="2026-01-01")
        self.assertIn("暂无记录", empty)
        self.assertNotIn("无命中隐私词", empty)

    def test_trash_never_leaks_and_empty_stats(self):
        self.db.add("回收站", "2026-02-01 09:00:00", status="completed",
                    completed="2026-02-02 10:00:00", deleted="2026-02-03 12:00:00")
        data = self.db.get_review_data()
        self.assertEqual(data["items"], [])
        self.assertEqual(data["by_day"], [])
        for key in ("total", "active", "completed", "archived", "finished_count", "created_count",
                    "done_count", "completion_rate"):
            self.assertEqual(data["stats"][key], 0)
        self.assertEqual(data["stats"]["by_category"], {})
        self.assertEqual(data["stats"]["avg_duration_text"], "—")
        self.assertIsNone(data["stats"]["avg_duration_sec"])
        self.assertEqual(self.db.get_dates_with_activity(2026, 2), set())
        self.assertNotIn("**回收站**", self.db.export_review_markdown())

    def test_pagination_happens_in_sql_and_does_not_change_stats(self):
        for i in range(12):
            self.db.add(str(i), "2026-12-31 23:59:59", category="生活" if i < 6 else "工作")
        calls = []
        self.db._conn.set_trace_callback(calls.append)
        page = self.db.get_review_data(limit=3, offset=4)
        self.assertTrue(any("LIMIT 3 OFFSET 4" in sql.upper() for sql in calls))
        self.assertEqual(self.db.converted, [8, 7, 6])
        self.assertEqual(page["by_day"], [("2026-12-31", page["items"])])
        self.assertEqual(page["stats"]["by_category"], {"生活": 6, "工作": 6})
        self.assertEqual(page["stats"]["total"], 12)
        for args in ({"limit": 0}, {"limit": 2, "offset": 12}, {"offset": 10}, {}):
            data = self.db.get_review_data(**args)
            self.assertEqual(data["stats"], page["stats"])
            self.assertEqual(len(data["items"]), min(args.get("limit", 12), 12 - args.get("offset", 0)))
        self.assertEqual(self.db.export_review_markdown().count("- [ ]"), 12)

    def test_skip_invalid_duration_but_include_zero(self):
        start = "2026-03-03 13:00:00"
        for end in ("无效", "2026-03-03 12:59:59", start, "2026-03-03 13:01:00"):
            self.db.add(end, start, status="completed", completed=end)
        self.assertEqual(self.db.get_review_data()["stats"]["avg_duration_sec"], 30)

    def test_sort_changes_grouping_but_not_stats_or_default(self):
        self.db.add("普通早", "2026-02-01 08:00:00")
        self.db.add("紧急晚", "2026-02-01 10:00:00", priority=2)
        self.db.add("重要中", "2026-02-02 09:00:00", priority=1)

        def titles(data):
            return [(key, [item.title for item in items]) for key, items in data["by_day"]]

        timeline = self.db.get_review_data(sort="timeline")
        self.assertEqual(titles(timeline), [("2026-02-02", ["重要中"]),
                                            ("2026-02-01", ["紧急晚", "普通早"])])
        by_priority = self.db.get_review_data(sort="priority")
        self.assertEqual(titles(by_priority), [("紧急", ["紧急晚"]), ("重要", ["重要中"]),
                                               ("普通", ["普通早"])])
        by_created = self.db.get_review_data(sort="created")
        self.assertEqual(titles(by_created), [("2026-02-02", ["重要中"]),
                                              ("2026-02-01", ["紧急晚", "普通早"])])
        for data in (by_priority, by_created):
            self.assertEqual(data["stats"], timeline["stats"])
        # 优先级排序按页切分时分组键仍然稳定。
        page = self.db.get_review_data(sort="priority", limit=1, offset=1)
        self.assertEqual(titles(page), [("重要", ["重要中"])])
        # 未知排序值回退到默认时间线。
        self.assertEqual(self.db.get_review_data(sort="bogus")["by_day"], timeline["by_day"])

    def test_literal_search_category_and_status(self):
        self.db.add("50%_!", "2026-01-01 00:00:00", status="archived")
        self.db.add("5000!", "2026-01-01 00:00:00", category="个人")
        self.assertEqual(self.db.get_review_data(search="%_!")["stats"]["total"], 1)
        self.assertEqual(self.db.get_review_data(search="个人", category="全部分类",
                                                status_filter="active")["stats"]["total"], 1)
        self.assertEqual(self.db.get_review_data(status_filter="archived")["stats"]["total"], 1)
        self.assertEqual(self.db.get_review_data(status_filter="done")["stats"]["total"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
