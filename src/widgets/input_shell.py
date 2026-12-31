"""iOS 风格的输入胶囊。

一个圆角容器里装输入框和圆形的提交按钮，聚焦时整条描边过渡到强调色——
比"输入框自带边框 + 旁边一个方块按钮"更接近 iOS 的输入体验。
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QPropertyAnimation, QRectF, Qt, pyqtProperty, pyqtSignal
from PyQt6.QtGui import QPainter, QPen
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QPushButton, QWidget

from ..theme import ThemePalette
from ..ui import colors, motion
from ..ui.tokens import TYPO, px


class InputShell(QFrame):
    """圆角输入容器，自带聚焦描边动画。"""

    submitted = pyqtSignal()

    def __init__(
        self,
        palette: ThemePalette,
        placeholder: str = "",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._palette = palette
        self._focus_progress = 0.0
        self.setFixedHeight(44)
        self.setObjectName("InputShell")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 7, 0)
        lay.setSpacing(6)

        self.field = QLineEdit()
        self.field.setObjectName("ShellField")
        self.field.setPlaceholderText(placeholder)
        self.field.setStyleSheet(f"font-size: {px(TYPO.body)};")
        self.field.returnPressed.connect(self.submitted)
        self.field.installEventFilter(self)
        lay.addWidget(self.field, 1)

        self.send_btn = QPushButton("＋")
        self.send_btn.setObjectName("ShellSend")
        self.send_btn.setFixedSize(30, 30)
        self.send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_btn.setToolTip("添加待办（Enter）")
        self.send_btn.clicked.connect(self.submitted)
        lay.addWidget(self.send_btn, 0)

        self._anim = QPropertyAnimation(self, b"focusProgress", self)
        self._anim.setDuration(motion.ms(motion.INSTANT))
        self._anim.setEasingCurve(motion.CURVE)

    def _get_focus(self) -> float:
        return self._focus_progress

    def _set_focus(self, value: float) -> None:
        self._focus_progress = value
        self.update()

    focusProgress = pyqtProperty(float, fget=_get_focus, fset=_set_focus)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def eventFilter(self, obj, event):
        if obj is self.field:
            if event.type() == event.Type.FocusIn:
                self._glide(1.0)
            elif event.type() == event.Type.FocusOut:
                self._glide(0.0)
        return super().eventFilter(obj, event)

    def _glide(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._focus_progress)
        self._anim.setEndValue(target)
        self._anim.start()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p = self._palette
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = rect.height() / 2.0

        painter.setBrush(colors.parse(p.group_bg))
        edge = motion.mix(colors.parse(p.separator), colors.parse(p.accent), self._focus_progress)
        painter.setPen(QPen(edge, 1.0 + 0.6 * self._focus_progress))
        painter.drawRoundedRect(rect, radius, radius)
        painter.end()


__all__ = ["InputShell"]
