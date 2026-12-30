"""SQLite persistence layer for todos, archiving, retrospective reviews, and settings.

Architecture inspired by local-first desktop todo widgets such as
alanfloyd-dev/desktop-todo-widget (strict separation between UI and SQLite).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .models import (
    TIME_FMT,
    AppSettings,
    PRIORITY_LABELS,
    ReviewNote,
    TodoItem,
    format_duration,
    now_str,
)


class TodoDatabase:
    """Thread-safe SQLite repository with WAL journaling."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.executescript(
                """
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

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _row_to_todo(row: sqlite3.Row) -> TodoItem:
        return TodoItem(
            id=row["id"],
            title=row["title"],
            note=row["note"],
            category=row["category"],
            priority=row["priority"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
            archived_at=row["archived_at"],
            sort_order=row["sort_order"],
        )

    # ------------------------------------------------------------------
    # CRUD & Lifecycle Operations
    # ------------------------------------------------------------------
    def add_todo(
        self,
        title: str,
        note: str = "",
        category: str = "默认",
        priority: int = 0,
    ) -> TodoItem:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("待办内容不能为空")
        ts = now_str()
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO todos (title, note, category, priority, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'active', ?, ?)
                """,
                (clean_title, note.strip(), category or "默认", int(priority), ts, ts),
            )
            todo_id = cur.lastrowid
            row = self._conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
            return self._row_to_todo(row)

    def get_todo(self, todo_id: int) -> Optional[TodoItem]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
            return self._row_to_todo(row) if row else None

    def update_todo(
        self,
        todo_id: int,
        *,
        title: Optional[str] = None,
        note: Optional[str] = None,
        category: Optional[str] = None,
        priority: Optional[int] = None,
    ) -> Optional[TodoItem]:
        existing = self.get_todo(todo_id)
        if not existing:
            return None
        new_title = existing.title if title is None else title.strip()
        if not new_title:
            return existing
        new_note = existing.note if note is None else note.strip()
        new_category = existing.category if category is None else (category or "默认")
        new_priority = existing.priority if priority is None else int(priority)
        ts = now_str()
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE todos
                SET title = ?, note = ?, category = ?, priority = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_title, new_note, new_category, new_priority, ts, todo_id),
            )
            row = self._conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
            return self._row_to_todo(row)

    def toggle_complete(self, todo_id: int) -> Optional[TodoItem]:
        existing = self.get_todo(todo_id)
        if not existing:
            return None
        ts = now_str()
        if existing.status == "active":
            new_status = "completed"
            completed_at = ts
        else:
            new_status = "active"
            completed_at = None
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE todos
                SET status = ?, completed_at = ?, archived_at = NULL, updated_at = ?
                WHERE id = ?
                """,
                (new_status, completed_at, ts, todo_id),
            )
            row = self._conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
            return self._row_to_todo(row)

    def archive_todo(self, todo_id: int, mark_completed_if_active: bool = False) -> Optional[TodoItem]:
        existing = self.get_todo(todo_id)
        if not existing:
            return None
        ts = now_str()
        completed_at = existing.completed_at
        if mark_completed_if_active and not completed_at:
            completed_at = ts
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE todos
                SET status = 'archived', completed_at = ?, archived_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (completed_at, ts, ts, todo_id),
            )
            row = self._conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
            return self._row_to_todo(row)

    def archive_all_completed(self) -> int:
        ts = now_str()
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE todos
                SET status = 'archived', archived_at = ?, updated_at = ?
                WHERE status = 'completed'
                """,
                (ts, ts),
            )
            return cur.rowcount

    def run_auto_archive(self, days: int) -> int:
        """Archive completed tasks whose completion time is older than `days` calendar days."""
        if days <= 0:
            return 0
        cutoff_date = (datetime.now() - timedelta(days=days - 1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        cutoff_str = cutoff_date.strftime(TIME_FMT)
        ts = now_str()
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE todos
                SET status = 'archived', archived_at = ?, updated_at = ?
                WHERE status = 'completed'
                  AND COALESCE(completed_at, updated_at) < ?
                """,
                (ts, ts, cutoff_str),
            )
            return cur.rowcount

    def restore_todo(self, todo_id: int, to_status: str = "active") -> Optional[TodoItem]:
        existing = self.get_todo(todo_id)
        if not existing:
            return None
        ts = now_str()
        if to_status == "completed":
            completed_at = existing.completed_at or ts
        else:
            to_status = "active"
            completed_at = None
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE todos
                SET status = ?, completed_at = ?, archived_at = NULL, updated_at = ?
                WHERE id = ?
                """,
                (to_status, completed_at, ts, todo_id),
            )
            row = self._conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
            return self._row_to_todo(row)

    def delete_todo(self, todo_id: int) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Queries & Retrospective (复盘) Analytics
    # ------------------------------------------------------------------
    def list_todos(
        self,
        *,
        statuses: Optional[List[str]] = None,
        category: Optional[str] = None,
        search: str = "",
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> List[TodoItem]:
        clauses: List[str] = []
        params: List[Any] = []

        if statuses:
            placeholders = ",".join("?" for _ in statuses)
            clauses.append(f"status IN ({placeholders})")
            params.extend(statuses)

        if category and category not in ("全部", "全部分类"):
            clauses.append("category = ?")
            params.append(category)

        if search and search.strip():
            kw = f"%{search.strip()}%"
            clauses.append("(title LIKE ? OR note LIKE ? OR category LIKE ?)")
            params.extend([kw, kw, kw])

        if date_from:
            clauses.append("substr(created_at, 1, 10) >= ?")
            params.append(date_from)

        if date_to:
            clauses.append("substr(created_at, 1, 10) <= ?")
            params.append(date_to)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT * FROM todos
            {where_sql}
            ORDER BY
                CASE status WHEN 'active' THEN 0 WHEN 'completed' THEN 1 ELSE 2 END ASC,
                priority DESC,
                created_at DESC,
                id DESC
        """
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_todo(r) for r in rows]

    def get_counts(self) -> Dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM todos GROUP BY status"
            ).fetchall()
            counts = {"active": 0, "completed": 0, "archived": 0}
            for row in rows:
                counts[row["status"]] = row["cnt"]
            counts["total"] = sum(counts.values())
            return counts

    def get_review_data(
        self,
        *,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        search: str = "",
        status_filter: str = "all",
        category: Optional[str] = None,
    ) -> Dict[str, Any]:
        statuses: Optional[List[str]] = None
        if status_filter == "archived":
            statuses = ["archived"]
        elif status_filter == "done":
            statuses = ["completed", "archived"]
        elif status_filter == "active":
            statuses = ["active"]

        items = self.list_todos(
            statuses=statuses,
            category=category,
            search=search,
            date_from=date_from,
            date_to=date_to,
        )

        total = len(items)
        active = sum(1 for i in items if i.status == "active")
        completed = sum(1 for i in items if i.status == "completed")
        archived = sum(1 for i in items if i.status == "archived")
        done_count = sum(1 for i in items if i.status in ("completed", "archived") and (i.completed_at or i.status == "completed"))
        # Treat archived items as completed in completion rate if they were completed or archived
        finished_count = completed + archived
        completion_rate = round((finished_count / total) * 100, 1) if total > 0 else 0.0

        durations = [d for i in items if (d := i.duration_seconds()) is not None]
        avg_duration_sec = (sum(durations) / len(durations)) if durations else None

        by_day: Dict[str, List[TodoItem]] = defaultdict(list)
        by_category: Dict[str, int] = defaultdict(int)
        for item in items:
            by_day[item.created_date() or "未知日期"].append(item)
            by_category[item.category] += 1

        sorted_days = sorted(by_day.keys(), reverse=True)

        return {
            "items": items,
            "by_day": [(d, by_day[d]) for d in sorted_days],
            "stats": {
                "total": total,
                "active": active,
                "completed": completed,
                "archived": archived,
                "done_count": done_count,
                "finished_count": finished_count,
                "completion_rate": completion_rate,
                "avg_duration_sec": avg_duration_sec,
                "avg_duration_text": format_duration(avg_duration_sec) if avg_duration_sec is not None else "—",
                "by_category": dict(by_category),
            },
        }

    def get_dates_with_activity(self, year: int, month: int) -> Set[str]:
        return set(self.get_month_day_summary(year, month).keys())

    def get_month_day_summary(self, year: int, month: int) -> Dict[str, Dict[str, Any]]:
        """Return per-day activity summary for the Apple Calendar indicator dots & tooltips."""
        prefix = f"{year:04d}-{month:02d}-%"
        summary: Dict[str, Dict[str, Any]] = {}
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT
                    substr(created_at, 1, 10) AS d,
                    COUNT(*) AS total,
                    SUM(CASE WHEN status IN ('completed', 'archived') THEN 1 ELSE 0 END) AS finished
                FROM todos
                WHERE created_at LIKE ?
                GROUP BY d
                """,
                (prefix,),
            ).fetchall()
            for r in rows:
                if r["d"]:
                    summary[r["d"]] = {
                        "total": int(r["total"]),
                        "finished": int(r["finished"] or 0),
                        "has_note": False,
                    }

            note_rows = self._conn.execute(
                """
                SELECT period_key FROM review_notes
                WHERE period_type = 'day' AND period_key LIKE ? AND trim(reflection) != ''
                """,
                (prefix,),
            ).fetchall()
            for nr in note_rows:
                d = nr["period_key"]
                if d in summary:
                    summary[d]["has_note"] = True
                else:
                    summary[d] = {"total": 0, "finished": 0, "has_note": True}
        return summary

    # ------------------------------------------------------------------
    # Review Reflection Notes
    # ------------------------------------------------------------------
    def get_review_note(self, period_type: str, period_key: str) -> str:
        with self._lock:
            row = self._conn.execute(
                "SELECT reflection FROM review_notes WHERE period_type = ? AND period_key = ?",
                (period_type, period_key),
            ).fetchone()
            return row["reflection"] if row else ""

    def save_review_note(self, period_type: str, period_key: str, reflection: str) -> ReviewNote:
        ts = now_str()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO review_notes (period_type, period_key, reflection, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(period_type, period_key)
                DO UPDATE SET reflection = excluded.reflection, updated_at = excluded.updated_at
                """,
                (period_type, period_key, reflection.strip(), ts),
            )
            row = self._conn.execute(
                "SELECT * FROM review_notes WHERE period_type = ? AND period_key = ?",
                (period_type, period_key),
            ).fetchone()
            return ReviewNote(
                id=row["id"],
                period_type=row["period_type"],
                period_key=row["period_key"],
                reflection=row["reflection"],
                updated_at=row["updated_at"],
            )

    def export_review_markdown(
        self,
        *,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        range_label: str = "全部记录",
        reflection_key: Optional[str] = None,
    ) -> str:
        data = self.get_review_data(date_from=date_from, date_to=date_to)
        stats = data["stats"]
        lines = [
            f"# 待办复盘报告 · {range_label}",
            "",
            f"- **导出时间**: {now_str()}",
            f"- **统计区间**: {date_from or '起始'} ~ {date_to or '至今'}",
            f"- **总计事项**: {stats['total']} 项（进行中 {stats['active']} · 已完成 {stats['completed']} · 已归档 {stats['archived']}）",
            f"- **完成/归档率**: {stats['completion_rate']}%",
            f"- **平均完成耗时**: {stats['avg_duration_text']}",
            "",
        ]

        if reflection_key:
            reflection = self.get_review_note("day", reflection_key)
            if reflection:
                lines.extend(["## 复盘心得", "", reflection, ""])

        lines.append("## 事项时间线")
        lines.append("")
        if not data["by_day"]:
            lines.append("_该时间段内暂无记录。_")
        else:
            for day, day_items in data["by_day"]:
                lines.append(f"### {day}")
                for item in day_items:
                    mark = "x" if item.status in ("completed", "archived") else " "
                    status_tag = {
                        "active": "进行中",
                        "completed": "已完成",
                        "archived": "已归档",
                    }.get(item.status, item.status)
                    prio = f"[{PRIORITY_LABELS.get(item.priority, '普通')}]" if item.priority > 0 else ""
                    meta = [f"创建 {item.created_at[11:16]}"]
                    if item.completed_at:
                        meta.append(f"完成 {item.completed_at[11:16]}")
                    if item.archived_at:
                        meta.append(f"归档 {item.archived_at[11:16]}")
                    dur = item.duration_text()
                    if dur:
                        meta.append(f"耗时 {dur}")
                    lines.append(
                        f"- [{mark}] {prio} **{item.title}** `#{item.category}` `{status_tag}` — {' · '.join(meta)}"
                    )
                    if item.note:
                        lines.append(f"  > {item.note}")
                lines.append("")
        return "\n".join(lines).strip() + "\n"

    # ------------------------------------------------------------------
    # Settings Persistence
    # ------------------------------------------------------------------
    def load_settings(self) -> AppSettings:
        defaults = asdict(AppSettings())
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM settings").fetchall()
            for row in rows:
                key = row["key"]
                if key in defaults:
                    try:
                        defaults[key] = json.loads(row["value"])
                    except json.JSONDecodeError:
                        pass
        return AppSettings(**defaults)

    def save_settings(self, settings: AppSettings) -> None:
        payload = asdict(settings)
        with self._lock, self._conn:
            for key, val in payload.items():
                self._conn.execute(
                    """
                    INSERT INTO settings (key, value) VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (key, json.dumps(val, ensure_ascii=False)),
                )
