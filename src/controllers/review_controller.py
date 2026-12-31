"""复盘页的数据与笔记控制器。

视图只拿结果画界面；筛选条件、分页区间、备注读取都通过这里。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

from PyQt6.QtCore import QObject, pyqtSignal

from .export_session import ExportSession
from .note_session import NoteKey, NoteSession

if TYPE_CHECKING:
    from ..database import TodoDatabase
    from ..task_service import TaskService


@dataclass(frozen=True)
class ReviewContext:
    """可在内嵌和独立复盘间传递；不包含草稿、翻页或导出选择。"""

    range_index: int = 0
    selected_date: str = ""
    search: str = ""
    category: str | None = None
    status_filter: str = "all"
    sort: str = "timeline"


class ReviewController(QObject):
    note_edited = pyqtSignal(object, str)
    note_saved = pyqtSignal(object, str)
    note_failed = pyqtSignal(object, str)

    def __init__(self, db: "TodoDatabase", service: "TaskService", notes: NoteSession):
        super().__init__()
        self._db = db
        self._service = service
        self._notes = notes
        self._notes.edited.connect(self.note_edited)
        self._notes.saved.connect(self.note_saved)
        self._notes.failed.connect(self.note_failed)

    # ---- 查询 ------------------------------------------------------------
    def query_page(self, period, filters: dict, limit: int, offset: int) -> dict:
        d_from, d_to = period[0], period[1]
        return self._db.get_review_data(date_from=d_from, date_to=d_to,
                                        limit=limit, offset=offset, **filters)

    def query_month(self, year: int, month: int, filters: dict) -> dict:
        return self._db.get_month_day_summary(year, month, **filters)

    def legacy_notes(self):
        return self._db.legacy_notes()

    def db_path(self):
        return self._db.db_path

    # ---- 行绑定 ----------------------------------------------------------
    def attach_row(self, row) -> None:
        """把一行待办的操作接到 TaskService 上（视图不直接调用业务层）。"""
        if hasattr(self._service, 'bind_row'):
            self._service.bind_row(row)
        row.toggle_requested.connect(self._service.toggle)
        row.inline_renamed.connect(lambda key, text: self._service.update(key, title=text))
        row.archive_requested.connect(self._service.archive)
        row.restore_requested.connect(self._service.restore)
        row.delete_requested.connect(self._service.delete)
        row.priority_changed.connect(lambda key, value: self._service.update(key, priority=value))
        row.category_changed.connect(lambda key, value: self._service.update(key, category=value))

    # ---- 周期心得 --------------------------------------------------------
    def read_note(self, key: NoteKey) -> str:
        return self._notes.read(key)

    def edit_note(self, key: NoteKey, text: str) -> None:
        self._notes.edit(key, text)

    def save_note(self, key: Optional[NoteKey]) -> bool:
        return key is None or self._notes.save(key)

    def pending_note(self, key: NoteKey) -> bool:
        return self._notes.pending(key)

    def note_errors(self) -> dict:
        return self._notes.errors()

    def flush_notes(self) -> bool:
        return self._notes.flush()

    # ---- 导出 ------------------------------------------------------------
    def export_session(self, parent: QObject) -> ExportSession:
        return ExportSession(self._db, parent)
