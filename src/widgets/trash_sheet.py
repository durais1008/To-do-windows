"""回收站面板（仅界面）。

分页读取与找回由 ``controllers.maintenance.TrashBrowser`` 负责，
这里只负责把条目列出来、把按钮意图转成调用。
"""
from __future__ import annotations

import sqlite3
from typing import Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QWidget

from ..diagnostics import report
from ..theme import ThemePalette, get_palette
from ..ui.tokens import TYPO, px
from .sheets import GlassSheet


class TrashSheet(GlassSheet):
    """圆角玻璃回收站面板：列表找回，不再是系统直角对话框。"""

    def __init__(self, browser, parent: Optional[QWidget] = None, palette: Optional[ThemePalette] = None):
        palette = palette or get_palette('light')
        super().__init__(parent, palette, '回收站', width=460)
        self._browser = browser
        self._items: list = []

        hint = QLabel('恢复会保留事项原来的状态。请选择要找回的事项。')
        hint.setWordWrap(True)
        hint.setStyleSheet(
            f'color: {palette.text_secondary}; font-size: {px(TYPO.callout)}; background: transparent;'
        )
        self.body.addWidget(hint)

        self.rows = QListWidget(self)
        self.rows.setMinimumHeight(260)
        self.rows.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.rows.currentItemChanged.connect(lambda *_: self._update_selection())
        self.body.addWidget(self.rows)

        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.setStyleSheet(
            f'color: {palette.text_secondary}; font-size: {px(TYPO.callout)}; background: transparent;'
        )
        self.feedback.hide()
        self.body.addWidget(self.feedback)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.prev_btn = QPushButton('上一页')
        self.next_btn = QPushButton('下一页')
        for btn in (self.prev_btn, self.next_btn):
            btn.setObjectName('SoftBtn')
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setEnabled(False)
        self.reload_btn = QPushButton('重试加载')
        self.reload_btn.setObjectName('SoftBtn')
        self.reload_btn.hide()
        self.reload_btn.clicked.connect(lambda: self.load())
        self.restore_btn = QPushButton('恢复选中项')
        self.restore_btn.setObjectName('AccentPillBtn')
        self.restore_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.restore_btn.setEnabled(False)
        bar.addWidget(self.prev_btn)
        bar.addWidget(self.next_btn)
        bar.addStretch(1)
        bar.addWidget(self.reload_btn)
        bar.addWidget(self.restore_btn)
        self.body.addLayout(bar)

        self.prev_btn.clicked.connect(lambda: self.load(-browser.PAGE_SIZE))
        self.next_btn.clicked.connect(lambda: self.load(browser.PAGE_SIZE))
        self.restore_btn.clicked.connect(self.recover)
        self.load()

    def _show_feedback(self, text: str) -> None:
        self.feedback.setText(text)
        self.feedback.setVisible(bool(text))

    def _update_selection(self) -> None:
        row = self.rows.currentItem()
        self.restore_btn.setEnabled(row is not None and row.data(Qt.ItemDataRole.UserRole) is not None)

    def load(self, step: int = 0, *, message: str = '') -> None:
        try:
            items, has_more, offset = self._browser.load(step)
        except (sqlite3.Error, OSError, ValueError) as exc:
            report('trash', exc)
            self._show_feedback((message + ' ' if message else '') + '回收站加载失败，请重试。')
            self.reload_btn.show()
            return
        self.reload_btn.hide()
        self._items = items
        self.rows.clear()
        for item in items:
            destination = self._browser.restore_destination(item)
            row = QListWidgetItem(f'{item.deleted_at[:16]}   {item.title}\n恢复到：{destination}')
            row.setData(Qt.ItemDataRole.UserRole, item.id)
            row.setData(Qt.ItemDataRole.UserRole + 1, destination)
            self.rows.addItem(row)
        if items:
            self.rows.setCurrentRow(0)
        else:
            row = QListWidgetItem('回收站为空')
            row.setFlags(Qt.ItemFlag.NoItemFlags)
            self.rows.addItem(row)
        self._update_selection()
        self.prev_btn.setEnabled(offset > 0)
        self.next_btn.setEnabled(has_more)
        self._show_feedback(message)

    def recover(self) -> None:
        row = self.rows.currentItem()
        if row is None or (task_id := row.data(Qt.ItemDataRole.UserRole)) is None:
            return
        destination = row.data(Qt.ItemDataRole.UserRole + 1)
        result = self._browser.restore_result(task_id)
        if result == 'restored':
            self.load(message=f'已恢复到：{destination}。')
        elif result == 'stale':
            self.load(message='这条记录已不在回收站。')
        else:
            self._show_feedback('未能恢复该事项，请检查存储状态后重试。')
