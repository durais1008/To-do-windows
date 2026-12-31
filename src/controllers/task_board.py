"""主列表的任务命令与状态查询。

视图负责"把哪一行画在哪"，这里负责"有哪些行、点了之后调哪个服务、
删除后还能不能撤销"。
"""
from __future__ import annotations


class TaskBoard:
    def __init__(self, db, service):
        self.db = db
        self.service = service
        self.undo_id: int | None = None
        self.search = ''
        self.category: str | None = None
        self.status: str | None = None

    def set_filters(self, *, search='', category=None, status=None):
        current = (self.search, self.category, self.status)
        new = (search.strip(), category, status)
        self.search, self.category, self.status = new
        return current != new

    @property
    def filtered(self):
        return bool(self.search or self.category or self.status)

    # ---- 读取 ------------------------------------------------------------
    def items(self, *, todo_id=None):
        return self.db.list_todos(statuses=[self.status] if self.status else ['active', 'completed'],
                                  search=self.search, category=self.category, todo_id=todo_id)

    def item(self, task_id):
        return self.db.get_todo(task_id)

    def matching_item(self, task_id):
        if not self.filtered:
            return self.item(task_id)
        return next(iter(self.items(todo_id=task_id)), None)

    def counts(self) -> dict:
        return self.db.get_counts()

    def completed_ids(self) -> set[int]:
        return {item.id for item in self.db.list_todos(statuses=['completed'])}

    def visible_on_main(self, item, show_completed: bool) -> bool:
        if item is None or item.is_archived:
            return False
        if item.is_completed and not show_completed and self.status != 'completed':
            return False
        return True

    # ---- 命令 ------------------------------------------------------------
    def toggle(self, task_id):
        return self.service.toggle(task_id)

    def archive(self, task_id):
        return self.service.archive(task_id)

    def restore(self, task_id):
        return self.service.restore(task_id)

    def delete(self, task_id):
        return self.service.delete(task_id)

    def update(self, task_id, **fields):
        return self.service.update(task_id, **fields)

    def archive_completed(self) -> int:
        return self.service.archive_completed() or 0

    def auto_archive(self, days: int):
        if days:
            return self.service.auto_archive(days)
        return 0

    def undo_delete(self) -> bool:
        if self.undo_id is None:
            return False
        return bool(self.service.undelete(self.undo_id))

    # ---- 状态跟踪 --------------------------------------------------------
    def note_change(self, action: str, key) -> None:
        """记录"最近一次删除"以便撤销；恢复同一项后收起撤销条。"""
        if action == 'delete':
            self.undo_id = key
        elif action == 'undelete' and self.undo_id == key:
            self.undo_id = None
