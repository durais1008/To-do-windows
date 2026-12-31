"""iOS 风格圆角玻璃模态面板。

替代 QMessageBox 与裸 QDialog：这些默认走 Windows 原生直角窗口，
和主窗口的圆角毛玻璃放在一起很突兀。这里统一：
- 无边框 + 透明底 + 自绘玻璃圆角（沿用主窗口的同一套绘制）；
- 标题用大标题字重，正文次要色，按钮右对齐：取消在左、主操作在右；
- 主操作用强调色，破坏性动作用红色（DangerBtn）。
"""
from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QPoint, QRectF, Qt
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..theme import ThemePalette, build_stylesheet, display_font, get_palette
from ..ui.tokens import METRIC, RADIUS, SPACE, TYPO, px
from .custom_controls import WindowsCaptionButton, paint_apple_glass_background


def _resolve_palette(parent: Optional[QWidget], palette: Optional[ThemePalette]) -> ThemePalette:
    if palette is not None:
        return palette
    for candidate in (parent, parent.window() if parent is not None else None):
        found = getattr(candidate, '_palette', None)
        if found is not None:
            return found
    return get_palette('light')


class GlassSheet(QDialog):
    """无边框圆角玻璃对话框。子类往 ``self.body`` 里放内容。"""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        palette: Optional[ThemePalette] = None,
        title: str = '',
        *,
        width: int = 356,
    ):
        super().__init__(parent)
        self._palette = _resolve_palette(parent, palette)
        self._dragging = False
        self._press_global = QPoint()
        self._press_origin = QPoint()
        self._placed = False
        self._drag_area = 44

        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setStyleSheet(build_stylesheet(self._palette))
        self.setFixedWidth(width)

        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(SPACE.xl, SPACE.lg, SPACE.xl, SPACE.xl)
        self._root.setSpacing(SPACE.md)

        header = QHBoxLayout()
        header.setSpacing(SPACE.xs)
        self.title_lbl = QLabel(title)
        self.title_lbl.setFont(display_font(TYPO.title, 700, -0.3))
        self.title_lbl.setStyleSheet('background: transparent;')
        self.close_btn = WindowsCaptionButton('close', self)
        self.close_btn.set_palette(self._palette)
        self.close_btn.setToolTip('关闭')
        self.close_btn.clicked.connect(self.reject)
        header.addWidget(self.title_lbl, 1)
        header.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignTop)
        self._root.addLayout(header)

        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(SPACE.md)
        self._root.addLayout(self.body)

    # ---- 外观与窗口行为 ---------------------------------------------------
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        paint_apple_glass_background(
            painter,
            QRectF(self.rect()),
            self._palette,
            0.97,
            RADIUS.card,
            draw_resize_grip=False,
        )
        painter.end()

    def _center_on_parent(self) -> None:
        parent = self.parentWidget()
        anchor = parent.window() if parent is not None else None
        if anchor is None or not anchor.isVisible():
            screen = QApplication.primaryScreen()
            if screen is None:
                return
            geo = self.frameGeometry()
            geo.moveCenter(screen.availableGeometry().center())
            self.move(geo.topLeft())
            return
        geo = self.frameGeometry()
        geo.moveCenter(anchor.frameGeometry().center())
        self.move(geo.topLeft())

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.adjustSize()
        if not self._placed:
            self._placed = True
            self._center_on_parent()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)

    # 标题区域可拖动
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= self._drag_area:
            self._dragging = True
            self._press_global = event.globalPosition().toPoint()
            self._press_origin = self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            self.move(self._press_origin + (event.globalPosition().toPoint() - self._press_global))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._dragging = False
        super().mouseReleaseEvent(event)


class MessageSheet(GlassSheet):
    """标题 + 一段说明 + 右对齐按钮的提示面板。"""

    def __init__(
        self,
        parent: Optional[QWidget],
        palette: Optional[ThemePalette],
        title: str,
        text: str,
        *,
        ok: str = '确定',
        cancel: Optional[str] = None,
        danger: bool = False,
    ):
        super().__init__(parent, palette, title, width=352)
        message = QLabel(text)
        message.setWordWrap(True)
        message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        message.setStyleSheet(
            f"color: {self._palette.text_secondary}; font-size: {px(TYPO.body)}; background: transparent;"
        )
        self.body.addWidget(message)
        self.body.addSpacing(SPACE.xs)

        row = QHBoxLayout()
        row.setSpacing(SPACE.sm)
        row.addStretch(1)
        if cancel:
            cancel_btn = QPushButton(cancel)
            cancel_btn.setObjectName('SoftBtn')
            cancel_btn.setAutoDefault(False)
            cancel_btn.setDefault(False)
            cancel_btn.setMinimumHeight(METRIC.control_height)
            cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            cancel_btn.clicked.connect(self.reject)
            row.addWidget(cancel_btn)
        self.ok_btn = QPushButton(ok)
        self.ok_btn.setObjectName('DangerBtn' if danger else 'PrimaryBtn')
        self.ok_btn.setDefault(True)
        self.ok_btn.setMinimumHeight(METRIC.control_height)
        self.ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ok_btn.clicked.connect(self.accept)
        row.addWidget(self.ok_btn)
        self._root.addLayout(row)


def ask(
    parent: Optional[QWidget],
    title: str,
    text: str,
    *,
    ok: str = '确定',
    cancel: str = '取消',
    danger: bool = False,
    palette: Optional[ThemePalette] = None,
) -> bool:
    """确认框：确认返回 True，取消 / 关闭 / Esc 返回 False。"""
    sheet = MessageSheet(parent, palette, title, text, ok=ok, cancel=cancel, danger=danger)
    accepted = sheet.exec() == QDialog.DialogCode.Accepted
    sheet.deleteLater()
    return accepted


def alert(
    parent: Optional[QWidget],
    title: str,
    text: str,
    *,
    ok: str = '好',
    palette: Optional[ThemePalette] = None,
) -> None:
    """单按钮提示框（警告、错误、完成通知）。"""
    sheet = MessageSheet(parent, palette, title, text, ok=ok)
    sheet.exec()
    sheet.deleteLater()


__all__ = ['GlassSheet', 'MessageSheet', 'ask', 'alert']
