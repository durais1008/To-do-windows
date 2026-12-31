"""本地数据维护流程：回收站、手动备份、从备份恢复。

对话框与文案提示属于界面（sheets / TrashSheet），"先检查什么、成功后
停哪些定时器、何时退出"这些顺序属于这里。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Literal

from PyQt6.QtWidgets import QApplication, QFileDialog

from ..diagnostics import report
from ..widgets import sheets
from ..widgets.trash_sheet import TrashSheet


class TrashBrowser:
    """回收站分页读取。"""

    PAGE_SIZE = 50

    def __init__(self, service):
        self.service = service
        self.offset = 0

    def load(self, step: int = 0):
        offset = max(0, self.offset + step)
        while True:
            items = self.service.db.trash(limit=self.PAGE_SIZE + 1, offset=offset)
            if items or offset == 0:
                self.offset = offset
                return items[:self.PAGE_SIZE], len(items) > self.PAGE_SIZE, offset
            offset = max(0, offset - self.PAGE_SIZE)

    @staticmethod
    def restore_destination(item) -> str:
        if item.is_archived:
            return '归档复盘 · 已归档'
        if item.is_completed:
            return '待办清单 · 已完成（受显示设置影响）'
        return '待办清单 · 进行中'

    def restore(self, task_id) -> bool:
        return self.restore_result(task_id) == 'restored'

    def restore_result(self, task_id) -> Literal['restored', 'stale', 'error']:
        if task_id is None:
            return 'stale'
        failed = False

        def mark_failed(_message):
            nonlocal failed
            failed = True

        # TaskService 同步报告写入失败；单纯没有改动表示条目已不在回收站。
        self.service.failed.connect(mark_failed)
        try:
            restored = self.service.undelete(task_id)
        except (sqlite3.Error, OSError, ValueError) as exc:
            report('undelete', exc)
            return 'error'
        finally:
            self.service.failed.disconnect(mark_failed)
        if restored:
            return 'restored'
        return 'error' if failed else 'stale'


class MaintenanceController:
    def __init__(self, owner):
        self.owner = owner

    def run(self, operation: str) -> None:
        owner = self.owner
        parent = QApplication.activeWindow() or owner
        if operation == 'trash':
            self.open_trash(parent)
            return
        if owner._edit_dialog and owner._edit_dialog.isVisible():
            owner._show_error('请先保存或关闭正在编辑的任务。')
            return
        try:
            if owner.backups.busy() or any(panel.export_in_progress() for panel in owner.review_panels()):
                owner._show_error('备份或导出尚未完成，请稍后再试。')
                return
            if not owner.editing.flush() or not owner.notes.flush() or not owner._flush_settings():
                owner._show_error('请先处理未保存的内容。')
                return
            if operation == 'backup':
                if not owner.backups.start('manual'):
                    owner._show_error('备份未开始，请检查是否有正在进行的操作。')
                else:
                    owner._notify('正在创建本地备份，可以继续使用待办。')
                return
            if operation != 'restore':
                return
            directory = owner.db.db_path.parent / 'backups'
            name, _ = QFileDialog.getOpenFileName(parent, '选择本工具生成的备份', str(directory),
                                                    'SQLite 备份 (*.db *.sqlite *.sqlite3);;全部文件 (*)')
            if not name:
                return
            answer = sheets.ask(
                parent, '恢复待办和设置',
                f'要用 {Path(name).name} 替换当前内容吗？\n将先备份现有数据，恢复成功后程序会退出。请重新打开。',
                ok='恢复', cancel='取消', danger=True, palette=owner._palette,
            )
            if not answer:
                return
            if (owner.backups.busy() or any(p.export_in_progress() for p in owner.review_panels())
                    or not owner.editing.flush() or not owner.notes.flush() or not owner._flush_settings()):
                owner._show_error('仍有未完成的操作，未替换数据。请稍后重试。')
                return
            snapshot = owner.db.restore_backup(Path(name))
        except Exception as exc:
            report('restore', exc)
            owner._show_error('操作未完成。请保留数据目录及备份，检查备份版本、文件与存储空间。')
            return
        owner._stop_background_timers()
        sheets.alert(parent, '已恢复，请重新打开程序', f'恢复前的内容已保存在：\n{snapshot}', palette=owner._palette)
        owner._quit_app(restored=True)

    def open_trash(self, parent) -> None:
        sheet = TrashSheet(TrashBrowser(self.owner.service), parent, self.owner._palette)
        sheet.exec()
        sheet.deleteLater()
