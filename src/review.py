"""只读复盘查询。连接、锁、任务转换和心得读取均由宿主数据库提供。"""

from __future__ import annotations

import calendar
import sqlite3
from collections.abc import Iterator
from datetime import date, timedelta
from itertools import groupby
from typing import Any

from .models import PRIORITY_LABELS, format_duration, now_str


def period_bounds(
    index: int, selected_date: str, today: date | None = None
) -> tuple[str | None, str | None, str, str, str]:
    """返回含首尾日的范围、显示名和心得的类型/键。滚动七天以截止日为键。"""
    today = today or date.today()
    end = today.isoformat()
    if index == 0:
        return end, end, "今日", "day", end
    if index == 1:
        return (today - timedelta(days=6)).isoformat(), end, "近7天", "rolling7", end
    if index == 2:
        return today.replace(day=1).isoformat(), end, "本月", "month", end[:7]
    if index == 3:
        return None, None, "全部历史", "all", "全部"
    if index == 4:
        return selected_date, selected_date, selected_date, "day", selected_date
    raise ValueError(f"未知复盘区间：{index}")


# 完成事件描述历史，当前是否真正完成则看任务本身；单纯归档不算完成。
_IS_DONE = """t.status IN ('completed', 'archived')
              AND unixepoch(t.completed_at) >= unixepoch(t.created_at)"""


def _activity_sql(
    date_from: str | None, date_to: str | None, search: str, category: str | None,
    status_filter: str, *, daily: bool = False,
) -> tuple[str, dict[str, Any]]:
    """时间线按任务去重，日历按任务和日期去重，两者共用范围和筛选。"""
    params = {}
    if date_from:
        params["start"] = date_from
    if date_to:
        params["stop"] = (date.fromisoformat(date_to) + timedelta(days=1)).isoformat()

    # 时间戳按 ISO 顺序存放。直接比较列与半开区间边界，避免对索引列截取日期。
    def bounds(column: str) -> str:
        lower = f" AND {column} >= :start" if date_from else ""
        upper = f" AND {column} < :stop" if date_to else ""
        return lower + upper

    filters = ["t.deleted_at IS NULL"]
    if category and category not in ("全部", "全部分类"):
        filters.append("t.category = :category")
        params["category"] = category
    if search and search.strip():
        keyword = search.strip().replace("!", "!!").replace("%", "!%").replace("_", "!_")
        params["keyword"] = f"%{keyword}%"
        filters.append("(t.title LIKE :keyword ESCAPE '!' OR t.note LIKE :keyword ESCAPE '!' "
                       "OR t.category LIKE :keyword ESCAPE '!')")
    if status_filter == "done":
        filters.append(_IS_DONE)
    elif status_filter in ("active", "completed", "archived"):
        filters.append("t.status = :status")
        params["status"] = status_filter

    day = "substr(at, 1, 10)" if daily else "NULL"
    return f"""
        WITH activity AS (
            SELECT id AS todo_id, created_at AS at, 1 AS created
            FROM todos WHERE deleted_at IS NULL {bounds('created_at')}
            UNION ALL
            SELECT todo_id, at, 0 FROM task_events
            WHERE kind = 'completed' {bounds('at')}
        ), per_task AS (
            SELECT todo_id, {day} AS day, MAX(created) AS created,
                   MAX(CASE WHEN created = 0 THEN at END) AS done_at
            FROM activity GROUP BY todo_id, day
        ), matched AS (
            SELECT t.id, t.category, t.status, t.created_at, t.priority, p.day, p.created, p.done_at,
                   ({_IS_DONE}) AS finished,
                   unixepoch(p.done_at) - unixepoch(t.created_at) AS elapsed
            FROM per_task AS p JOIN todos AS t ON t.id = p.todo_id
            WHERE {' AND '.join(filters)}
        )
    """, params


# 全量统计和分类计数共用同一份匹配结果；即使匹配为空，仍返回一行零值统计。
_TOTALS_SQL = """
    , totals AS (
        SELECT COUNT(*) AS total,
               COUNT(*) FILTER (WHERE status = 'active') AS active,
               COUNT(*) FILTER (WHERE status = 'completed') AS completed,
               COUNT(*) FILTER (WHERE status = 'archived') AS archived,
               COUNT(*) FILTER (WHERE finished) AS finished_count,
               COUNT(*) FILTER (WHERE created) AS created_count,
               COUNT(done_at) AS done_count,
               COUNT(*) FILTER (WHERE created AND finished) AS created_finished,
               AVG(elapsed) FILTER (WHERE elapsed >= 0) AS avg_duration_sec
        FROM matched
    )
"""
_STATS_SQL = _TOTALS_SQL + """
    , categories AS (
        SELECT category, COUNT(*) AS quantity FROM matched GROUP BY category
    )
    SELECT totals.*, categories.* FROM totals LEFT JOIN categories ON 1
"""

# 排序方式：时间线（最近活动在前，默认）、优先级（紧急→重要→普通）、创建日期（最新在前）。
SORT_KEYS = ("timeline", "priority", "created")


def _page_sql(sort: str) -> str:
    """先分页再取任务正文；同一秒并用 id 保证翻页顺序稳定。"""
    if sort == "priority":
        page_order = "priority DESC, review_at DESC, id DESC"
        final_order = "p.priority DESC, p.review_at DESC, p.id DESC"
    elif sort == "created":
        page_order = "created_at DESC, id DESC"
        final_order = "p.created_at DESC, p.id DESC"
    else:
        page_order = "review_at DESC, id DESC"
        final_order = "p.review_at DESC, p.id DESC"
    return f"""
    , page AS (
        SELECT id, COALESCE(done_at, created_at) AS review_at, done_at, finished, elapsed,
               priority, created_at
        FROM matched ORDER BY {page_order} LIMIT :limit OFFSET :offset
    )
    SELECT t.*, p.review_at, p.done_at, p.finished, p.elapsed
    FROM page AS p JOIN todos AS t ON t.id = p.id
    ORDER BY {final_order}
"""


def _review_day(row: sqlite3.Row) -> str:
    return row["review_at"][:10] or "未知日期"


def _group_key(row: sqlite3.Row, sort: str) -> str:
    """时间线按复盘日分组，优先级按等级分组，创建日期按创建日分组。"""
    if sort == "priority":
        return PRIORITY_LABELS.get(row["priority"], "普通")
    if sort == "created":
        return (row["created_at"] or "")[:10] or "未知日期"
    return _review_day(row)


def _totals(row: sqlite3.Row) -> dict[str, Any]:
    stats = dict(row)
    created = stats["created_count"]
    finished = stats.pop("created_finished")
    stats["completion_rate"] = round(100 * finished / created, 1) if created else 0.0
    stats["avg_duration_text"] = format_duration(stats["avg_duration_sec"]) or "—"
    return stats


class ReviewMixin:
    """供 TodoDatabase 继承，不创建连接，不修改数据或提交宿主事务。"""

    def _review_rows(
        self, date_from: str | None, date_to: str | None, search: str,
        category: str | None, status_filter: str, limit: int | None = None, offset: int = 0,
        sort: str = "timeline",
    ) -> tuple[dict[str, Any], list[sqlite3.Row]]:
        sort = sort if sort in SORT_KEYS else "timeline"
        sql, params = _activity_sql(date_from, date_to, search, category, status_filter)
        with self._lock:
            counts = self._conn.execute(sql + _STATS_SQL, params).fetchall()
            params["limit"] = -1 if limit is None else max(0, limit)
            params["offset"] = max(0, offset)
            rows = self._conn.execute(sql + _page_sql(sort), params).fetchall()

        stats = _totals(counts[0])
        del stats["category"], stats["quantity"]
        stats["by_category"] = {r["category"]: r["quantity"] for r in counts if r["quantity"]}
        return stats, rows

    def get_review_data(
        self, *, date_from: str | None = None, date_to: str | None = None,
        search: str = "", status_filter: str = "all", category: str | None = None,
        limit: int | None = None, offset: int = 0, sort: str = "timeline",
    ) -> dict[str, Any]:
        """统计覆盖全部匹配任务；items 和 by_day 只包含所请求的这一页。

        by_day 的分组键随 sort 变化：timeline/created 是日期，priority 是优先级名称。
        """
        sort = sort if sort in SORT_KEYS else "timeline"
        stats, rows = self._review_rows(
            date_from, date_to, search, category, status_filter, limit, offset, sort
        )
        by_day = [(key, [self._row_to_todo(row) for row in group])
                  for key, group in groupby(rows, lambda row: _group_key(row, sort))]
        items = [item for _, day_items in by_day for item in day_items]
        return {"items": items, "by_day": by_day, "stats": stats}

    def get_dates_with_activity(self, year: int, month: int) -> set[str]:
        return set(self.get_month_day_summary(year, month))

    def get_month_day_summary(
        self, year: int, month: int, *, search: str = "", category: str | None = None,
        status_filter: str = "all",
    ) -> dict[str, dict[str, Any]]:
        """每天的任务并集、当天实际完成数和日心得标记；心得不受任务筛选影响。"""
        start = date(year, month, 1).isoformat()
        end = date(year, month, calendar.monthrange(year, month)[1]).isoformat()
        sql, params = _activity_sql(start, end, search, category, status_filter, daily=True)
        with self._lock:
            rows = self._conn.execute(sql + """
                SELECT day, COUNT(*) AS total, COUNT(done_at) AS finished
                FROM matched GROUP BY day
            """, params)
            summary = {
                r["day"]: {"total": r["total"], "finished": r["finished"], "has_note": False}
                for r in rows
            }
            notes = self._conn.execute("""
                SELECT period_key FROM review_notes
                WHERE period_type = 'day' AND period_key >= :start AND period_key < :stop
                  AND trim(reflection, char(9, 10, 13, 32)) != ''
            """, params)
            for note in notes:
                info = summary.setdefault(note["period_key"], {"total": 0, "finished": 0})
                info["has_note"] = True
        return summary

    def export_review_markdown(
        self, *, date_from: str | None = None, date_to: str | None = None,
        range_label: str = "全部记录", reflection_key: str | None = None,
        search: str = "", category: str | None = None, status_filter: str = "all",
        reflection_type: str = "day", include_reflection: bool = False,
        include_notes: bool = False, include_times: bool = False, include_search: bool = False,
    ) -> str:
        """小规模调用的字符串接口；指定周期键或筛选条件并不表示授权导出敏感字段。"""
        with self._lock:
            return "".join(iter_review_markdown(
                self._conn, date_from=date_from, date_to=date_to, range_label=range_label,
                reflection_key=reflection_key, reflection_type=reflection_type, search=search,
                category=category, status_filter=status_filter, include_reflection=include_reflection,
                include_notes=include_notes, include_times=include_times, include_search=include_search,
            ))


def iter_review_markdown(
    conn: sqlite3.Connection, *, date_from: str | None = None, date_to: str | None = None,
    range_label: str = "全部记录", reflection_key: str | None = None, reflection_type: str = "day",
    search: str = "", category: str | None = None, status_filter: str = "all",
    include_reflection: bool = False, include_notes: bool = False, include_times: bool = False,
    include_search: bool = False,
) -> Iterator[str]:
    """由调用方持有连接与读事务；按行输出，不创建 TodoItem 或汇集全部正文。"""
    sql, params = _activity_sql(date_from, date_to, search, category, status_filter)
    totals = conn.execute(sql + _TOTALS_SQL + " SELECT * FROM totals", params).fetchone()
    stats = _totals(totals)
    statuses = {"active": "进行中", "completed": "已完成", "archived": "已归档",
                "done": "当前已完成（含完成后归档）"}
    keyword = "不限"
    if search and search.strip():
        keyword = search.strip() if include_search is True else "已筛选（隐藏）"
    yield f"# 待办复盘报告 · {range_label}\n\n"
    if include_times is True:
        yield f"- **导出时间**: {now_str()}\n"
    yield f"- **统计区间**: {date_from or '起始'} ~ {date_to or '至今'}\n"
    yield (f"- **筛选**: 关键词 {keyword} · 分类 {category or '全部'} · "
           f"状态 {statuses.get(status_filter, '全部')}\n")
    yield f"- **总计事项**: {stats['total']} 项（期内创建或完成，按任务去重，不含回收站）\n"
    yield f"- **当前状态**: 进行中 {stats['active']} · 已完成 {stats['completed']} · 已归档 {stats['archived']}\n"
    yield f"- **期内创建**: {stats['created_count']} 项\n"
    yield f"- **期内完成**: {stats['done_count']} 项（按任务去重，含已重开）\n"
    yield f"- **完成率**: {stats['completion_rate']}%（期内新建中当前真正完成的比例，未完成就归档不计为完成）\n"
    if include_times is True:
        yield f"- **平均完成耗时**: {stats['avg_duration_text']}（从创建到期内最后一次完成，排除无效或负耗时）\n"
    if include_reflection is True and reflection_key:
        note = conn.execute(
            "SELECT reflection FROM review_notes WHERE period_type=? AND period_key=?",
            (reflection_type, reflection_key),
        ).fetchone()
        if note and note[0]:
            yield f"\n## 复盘心得（整个周期，不受事项筛选限制）\n\n{note[0]}\n"
    yield "\n## 事项时间线\n"
    if not stats["total"]:
        yield "\n_该时间段内暂无记录。_\n"
        return

    # 搜索仍然匹配备注，但仅在明确勾选时才读取正文；不要把 SELECT * 用于分享。
    fields = ["t.title", "t.priority", "m.category", "m.status", "m.finished",
              "substr(COALESCE(m.done_at, m.created_at), 1, 10) AS review_at"]
    if include_notes is True:
        fields.append("t.note")
    if include_times is True:
        fields.extend(("m.created_at", "m.done_at", "m.elapsed", "t.completed_at", "t.archived_at"))
    rows = conn.execute(sql + f"""
        SELECT {', '.join(fields)} FROM matched AS m JOIN todos AS t ON t.id = m.id
        ORDER BY COALESCE(m.done_at, m.created_at) DESC, m.id DESC
    """, params)
    for day, group in groupby(rows, _review_day):
        yield f"\n### {day}\n"
        for row in group:
            mark = "x" if row["finished"] else " "
            status = statuses.get(row["status"], row["status"])
            priority = row["priority"]
            tag = f"[{PRIORITY_LABELS.get(priority, '普通')}] " if priority else ""
            line = f"- [{mark}] {tag}**{row['title']}** `#{row['category']}` `{status}`"
            if include_times is True:
                meta = [f"创建 {row['created_at']}"]
                if row["done_at"]:
                    meta.append(f"期内最后完成 {row['done_at']}")
                    duration = format_duration(row["elapsed"])
                    if duration:
                        meta.append(f"耗时 {duration}")
                if row["finished"] and row["completed_at"] != row["done_at"]:
                    meta.append(f"当前完成 {row['completed_at']}")
                if row["archived_at"]:
                    meta.append(f"归档 {row['archived_at']}")
                line += f" — {' · '.join(meta)}"
            yield line + "\n"
            if include_notes is True and row["note"]:
                for text in row["note"].splitlines():
                    yield f"  > {text}\n"
