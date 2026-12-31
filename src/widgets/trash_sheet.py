"""回收站面板（仅界面）。

分页读取与找回由 ``controllers.maintenance.TrashBrowser`` 负责，
这里只负责把条目列出来、把按钮意图转成调用。
"""
from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QWidget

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

        hint = QLabel('选择要找回的事项。已归档的事项恢复后仍在「归档复盘」。')
        hint.setWordWrap(True)
        hint.setStyleSheet(
            f'color: {palette.text_secondary}; font-size: {px(TYPO.callout)}; background: transparent;'
        )
        self.body.addWidget(hint)

        self.rows = QListWidget(self)
        self.rows.setMinimumHeight(260)
        self.rows.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.body.addWidget(self.rows)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.prev_btn = QPushButton('上一页')
        self.next_btn = QPushButton('下一页')
        for btn in (self.prev_btn, self.next_btn):
            btn.setObjectName('SoftBtn')
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.restore_btn = QPushButton('恢复选中项')
        self.restore_btn.setObjectName('AccentPillBtn')
        self.restore_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        bar.addWidget(self.prev_btn)
        bar.addWidget(self.next_btn)
        bar.addStretch(1)
        bar.addWidget(self.restore_btn)
        self.body.addLayout(bar)

        self.prev_btn.clicked.connect(lambda: self.load(-browser.PAGE_SIZE))
        self.next_btn.clicked.connect(lambda: self.load(browser.PAGE_SIZE))
        self.restore_btn.clicked.connect(self.recover)
        self.load()

    def load(self, step: int = 0) -> None:
        items, has_more, offset = self._browser.load(step)
        self._items = items
        self.rows.clear()
        for item in items:
            row = QListWidgetItem(f'{item.deleted_at[:16]}   {item.title}')
            row.setData(Qt.ItemDataRole.UserRole, item.id)
            self.rows.addItem(row)
        if items:
            self.rows.setCurrentRow(0)
        else:
            self.rows.addItem('回收站为空')
        self.restore_btn.setEnabled(bool(items))
        self.prev_btn.setEnabled(offset > 0)
        self.next_btn.setEnabled(has_more)

    def recover(self) -> None:
        row = self.rows.currentItem()
        if row and self._browser.restore(row.data(Qt.ItemDataRole.UserRole)):
            self.load()
