"""待办列表底板：按行区间绘制 iOS inset-grouped 卡片背景。

行本身不画卡片边框，只画 hover 与分隔线；分组的外形、圆角、描边由这里统一画。
好处是：
- 分组随内容自然伸缩，增删行不用重建容器；
- 只在底板画一次，不产生每行一个卡片的额外绘制；
- 完成 / 进行中两个分组用同一套外观，不会一处处写样式。
"""

from __future__ import annotations

from typing import List

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QPainter, QPen
from PyQt6.QtWidgets import QLayout, QSizePolicy, QVBoxLayout, QWidget

from ..theme import ThemePalette
from ..ui import colors
from ..ui.tokens import RADIUS, SPACE
from .todo_row import TodoRowWidget


class TodoListSurface(QWidget):
    """列表底：负责分组卡片背景、行分隔线的编排。"""

    def __init__(self, palette: ThemePalette, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

        self._layout = QVBoxLayout(self)
        self._layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self._layout.setContentsMargins(0, SPACE.xs, SPACE.xs, SPACE.md)
        self._layout.setSpacing(0)

    def rows_layout(self) -> QVBoxLayout:
        return self._layout

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        for row in self.row_widgets():
            row._palette = palette
            row.action_bar.set_palette(palette)
            row.update()
        self.update()

    def row_widgets(self) -> List[TodoRowWidget]:
        rows: List[TodoRowWidget] = []
        for i in range(self._layout.count()):
            item = self._layout.itemAt(i)
            widget = item.widget() if item else None
            if isinstance(widget, TodoRowWidget):
                rows.append(widget)
        return rows

    def refresh_chrome(self) -> None:
        """重排分隔线：只有同组内相邻两行之间才画线。"""
        rows = self.row_widgets()
        for idx, row in enumerate(rows):
            nxt = rows[idx + 1] if idx + 1 < len(rows) else None
            row.set_show_separator(nxt is not None and nxt.item.is_completed == row.item.is_completed)
        self.update()

    def _groups(self) -> List[List[TodoRowWidget]]:
        groups: List[List[TodoRowWidget]] = []
        current: List[TodoRowWidget] = []
        for row in self.row_widgets():
            if not row.isVisible():
                continue
            if current and row.item.is_completed != current[-1].item.is_completed:
                groups.append(current)
                current = [row]
            else:
                current.append(row)
        if current:
            groups.append(current)
        return groups

    def paintEvent(self, event) -> None:
        groups = self._groups()
        if not groups:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p = self._palette
        margins = self._layout.contentsMargins()
        left = float(margins.left())
        width = float(self.width() - margins.left() - margins.right())

        for group in groups:
            top = group[0].geometry().top()
            bottom = group[-1].geometry().bottom() + 1
            rect = QRectF(left, float(top), width, float(bottom - top))
            painter.setPen(QPen(colors.parse(p.row_separator), 1.0))
            painter.setBrush(colors.parse(p.group_bg))
            radius = float(RADIUS.card)
            painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        painter.end()


__all__ = ["TodoListSurface"]
