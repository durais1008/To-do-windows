"""本地数据维护对话框。只在用户打开时加载回收站。"""
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel,
                             QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)


def show_trash(owner, parent):
    dlg = QDialog(parent)
    dlg.setWindowTitle('回收站 · 恢复后保留原有状态')
    dlg.resize(435, 390)
    layout = QVBoxLayout(dlg)
    layout.addWidget(QLabel('选择要找回的事项。已归档的事项恢复后仍在「归档复盘」。'))
    rows = QListWidget(dlg)
    layout.addWidget(rows)
    bar = QHBoxLayout()
    prev, nxt, restore = [QPushButton(label) for label in ('上一页', '下一页', '恢复选中项')]
    for btn in (prev, nxt, restore):
        bar.addWidget(btn)
    layout.addLayout(bar)
    offset = 0

    def load(step=0):
        nonlocal offset
        offset = max(0, offset + step)
        items = owner.db.trash(limit=51, offset=offset)
        if offset and not items:
            return load(-50)
        rows.clear()
        for item in items[:50]:
            row = QListWidgetItem(f'{item.deleted_at[:16]}   {item.title}')
            row.setData(Qt.ItemDataRole.UserRole, item.id)
            rows.addItem(row)
        if items:
            rows.setCurrentRow(0)
        else:
            rows.addItem('回收站为空')
        restore.setEnabled(bool(items))
        prev.setEnabled(offset > 0)
        nxt.setEnabled(len(items) > 50)

    def recover():
        row = rows.currentItem()
        if row and owner.service.undelete(row.data(Qt.ItemDataRole.UserRole)):
            load()

    prev.clicked.connect(lambda: load(-50))
    nxt.clicked.connect(lambda: load(50))
    restore.clicked.connect(recover)
    load()
    dlg.exec()
    dlg.deleteLater()


def manage_data(owner, operation):
    parent = QApplication.activeWindow() or owner
    if operation == 'trash':
        show_trash(owner, parent)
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
        answer = QMessageBox.question(parent, '恢复待办和设置',
            f'要用 {Path(name).name} 替换当前内容吗？\n将先备份现有数据，恢复成功后程序会退出。请重新打开。',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        if (owner.backups.busy() or any(p.export_in_progress() for p in owner.review_panels())
                or not owner.editing.flush() or not owner.notes.flush() or not owner._flush_settings()):
            owner._show_error('仍有未完成的操作，未替换数据。请稍后重试。')
            return
        snapshot = owner.db.restore_backup(Path(name))
    except Exception as exc:
        from ..diagnostics import report
        report('restore', exc)
        owner._show_error('操作未完成。请保留数据目录及备份，检查备份版本、文件与存储空间。')
        return
    owner._day_timer.stop()
    owner._screen_timer.stop()
    owner._watchdog_timer.stop()
    owner._mirror_timer.stop()
    owner._save_timer.stop()
    owner._backup_timer.stop()
    owner._review_timer.stop()
    QMessageBox.information(parent, '已恢复，请重新打开程序', f'恢复前的内容已保存在：\n{snapshot}')
    owner._quit_app(restored=True)
