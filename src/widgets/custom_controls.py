"""Apple macOS / iOS inspired animated custom widgets and frameless glass windows."""

from __future__ import annotations

import math
from typing import Any, List, Optional, Tuple

from PyQt6.QtCore import (
    QParallelAnimationGroup,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    pyqtProperty,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..theme import ThemePalette, get_palette
from ..ui import motion
from ..ui.tokens import TYPO


def paint_apple_glass_background(
    painter: QPainter,
    rect: QRectF,
    palette: ThemePalette,
    opacity: float,
    corner_radius: int,
    draw_resize_grip: bool = True,
    opaque_fill: bool = False,
) -> None:
    """Paint a crisp Apple macOS translucent frosted-glass rounded panel."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    outer_rect = rect.adjusted(0.5, 0.5, -0.5, -0.5)
    r = max(4.0, min(float(corner_radius), min(outer_rect.width(), outer_rect.height()) / 2.0))

    path = QPainterPath()
    path.addRoundedRect(outer_rect, r, r)

    alpha_byte = 255 if opaque_fill else max(38, min(255, int(round(opacity * 255))))
    br, bg, bb = palette.bg_rgb
    painter.fillPath(path, QColor(br, bg, bb, alpha_byte))

    # Subtle vertical Apple glass specular sheen
    grad = QLinearGradient(outer_rect.topLeft(), outer_rect.bottomLeft())
    hr, hg, hb, ha = palette.bg_top_highlight_rgba
    scaled_top_a = int(ha * (1.0 if opaque_fill else max(0.35, opacity)))
    grad.setColorAt(0.0, QColor(hr, hg, hb, scaled_top_a))
    grad.setColorAt(0.28, QColor(hr, hg, hb, int(scaled_top_a * 0.18)))
    grad.setColorAt(1.0, QColor(0, 0, 0, 12 if not palette.is_dark else 36))
    painter.fillPath(path, QBrush(grad))

    # Inner bright glass specular rim
    inner_rect = outer_rect.adjusted(1.0, 1.0, -1.0, -1.0)
    inner_path = QPainterPath()
    inner_path.addRoundedRect(inner_rect, max(2.0, r - 1.0), max(2.0, r - 1.0))
    ir, ig, ib, ia = palette.border_inner_rgba
    painter.setPen(QPen(QColor(ir, ig, ib, int(ia * max(0.45, opacity))), 1.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(inner_path)

    # Crisp 1px outer hairline border
    or_, og, ob, oa = palette.border_outer_rgba
    painter.setPen(QPen(QColor(or_, og, ob, oa), 1.0))
    painter.drawPath(path)

    # Subtle bottom-right resize cue arcs
    if draw_resize_grip:
        grip_color = QColor(255, 255, 255, 58) if palette.is_dark else QColor(60, 60, 67, 52)
        painter.setPen(QPen(grip_color, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        bx = outer_rect.right() - 7.0
        by = outer_rect.bottom() - 7.0
        painter.drawLine(QPointF(bx - 6.0, by), QPointF(bx, by - 6.0))
        painter.drawLine(QPointF(bx - 2.5, by), QPointF(bx, by - 2.5))

    painter.restore()


class WindowsCaptionButton(QPushButton):
    """Crisp vector-painted Windows 11 style caption button with smooth hover animation."""

    def __init__(self, kind: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._kind = kind  # "minimize" | "collapse" | "restore" | "close"
        self._hover_progress = 0.0
        self._pressed = False
        self._palette = get_palette("light")
        self.setFixedSize(26, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._hover_anim = QPropertyAnimation(self, b"hoverProgress", self)
        self._hover_anim.setDuration(motion.ms(motion.INSTANT))
        self._hover_anim.setEasingCurve(motion.CURVE)

    def _get_hover(self) -> float:
        return self._hover_progress

    def _set_hover(self, val: float) -> None:
        self._hover_progress = val
        self.update()

    hoverProgress = pyqtProperty(float, fget=_get_hover, fset=_set_hover)

    def set_kind(self, kind: str) -> None:
        self._kind = kind
        self.update()

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def enterEvent(self, event) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_progress)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._pressed = False
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_progress)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        is_close = self._kind == "close"
        t = self._hover_progress

        if t > 0.01:
            if is_close:
                base = QColor("#C42B1C" if self._pressed else "#E81123")
                bg = QColor(base.red(), base.green(), base.blue(), int(255 * t))
            elif self._palette.is_dark:
                bg = QColor(255, 255, 255, int((38 if self._pressed else 26) * t))
            else:
                bg = QColor(0, 0, 0, int((26 if self._pressed else 16) * t))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(rect, 7.0, 7.0)

        c0 = QColor(self._palette.text_secondary)
        c1 = QColor("#FFFFFF") if is_close else QColor(self._palette.text_primary)
        glyph_color = QColor(
            int(c0.red() + (c1.red() - c0.red()) * t),
            int(c0.green() + (c1.green() - c0.green()) * t),
            int(c0.blue() + (c1.blue() - c0.blue()) * t),
        )

        pen = QPen(glyph_color, 1.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        cx = self.width() / 2.0
        cy = self.height() / 2.0

        if self._kind == "minimize":
            painter.drawLine(QPointF(cx - 4.3, cy + 0.5), QPointF(cx + 4.3, cy + 0.5))
        elif self._kind == "collapse":
            painter.drawRoundedRect(QRectF(cx - 4.0, cy - 4.0, 8.0, 8.0), 1.3, 1.3)
        elif self._kind == "restore":
            painter.drawRoundedRect(QRectF(cx - 4.3, cy - 2.1, 6.4, 6.4), 1.1, 1.1)
            back = QPainterPath()
            back.moveTo(cx - 2.0, cy - 2.1)
            back.lineTo(cx - 2.0, cy - 4.3)
            back.lineTo(cx + 4.3, cy - 4.3)
            back.lineTo(cx + 4.3, cy + 2.0)
            back.lineTo(cx + 2.1, cy + 2.0)
            painter.drawPath(back)
        elif self._kind == "close":
            painter.drawLine(QPointF(cx - 4.0, cy - 4.0), QPointF(cx + 4.0, cy + 4.0))
            painter.drawLine(QPointF(cx + 4.0, cy - 4.0), QPointF(cx - 4.0, cy + 4.0))

        painter.end()


class WindowsWindowControls(QWidget):
    """Windows 11 style top-right window controls: Minimize (to tray), Collapse/Restore, Close."""

    minimize_clicked = pyqtSignal()
    collapse_clicked = pyqtSignal()
    close_clicked = pyqtSignal()

    def __init__(self, show_collapse: bool = True, parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)

        self.min_btn = WindowsCaptionButton("minimize", self)
        self.min_btn.setToolTip("最小化到系统托盘")
        self.min_btn.clicked.connect(self.minimize_clicked.emit)
        lay.addWidget(self.min_btn)

        self.collapse_btn: Optional[WindowsCaptionButton] = None
        if show_collapse:
            self.collapse_btn = WindowsCaptionButton("collapse", self)
            self.collapse_btn.setToolTip("折叠 / 展开迷你条")
            self.collapse_btn.clicked.connect(self.collapse_clicked.emit)
            lay.addWidget(self.collapse_btn)

        self.close_btn = WindowsCaptionButton("close", self)
        self.close_btn.setToolTip("关闭程序")
        self.close_btn.clicked.connect(self.close_clicked.emit)
        lay.addWidget(self.close_btn)

    def set_collapsed(self, collapsed: bool) -> None:
        if self.collapse_btn is not None:
            self.collapse_btn.set_kind("restore" if collapsed else "collapse")
            self.collapse_btn.setToolTip("展开完整浮窗" if collapsed else "折叠迷你条")

    def set_palette(self, palette: ThemePalette) -> None:
        self.min_btn.set_palette(palette)
        if self.collapse_btn is not None:
            self.collapse_btn.set_palette(palette)
        self.close_btn.set_palette(palette)


class AppleSwitch(QWidget):
    """Smooth animated iOS / macOS toggle switch."""

    toggled = pyqtSignal(bool)

    def __init__(self, checked: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._checked = checked
        self._offset = 1.0 if checked else 0.0
        self._active_color = QColor("#34C759")
        self._inactive_color = QColor(120, 120, 128, 72)

        self.setFixedSize(43, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(motion.ms(motion.MOVE))
        self._anim.setEasingCurve(motion.CURVE)

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, val: float) -> None:
        self._offset = val
        self.update()

    offset = pyqtProperty(float, fget=_get_offset, fset=_set_offset)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, checked: bool, animate: bool = False) -> None:
        if self._checked == checked:
            return
        self._checked = checked
        if animate:
            self._anim.stop()
            self._anim.setStartValue(self._offset)
            self._anim.setEndValue(1.0 if checked else 0.0)
            self._anim.start()
        else:
            self._offset = 1.0 if checked else 0.0
            self.update()

    def set_theme_colors(self, palette: ThemePalette) -> None:
        self._active_color = QColor(palette.green)
        self._inactive_color = QColor(120, 120, 128, 105 if palette.is_dark else 72)
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.setChecked(not self._checked, animate=True)
            self.toggled.emit(self._checked)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = self.width(), self.height()
        radius = h / 2.0

        r = int(self._inactive_color.red() + (self._active_color.red() - self._inactive_color.red()) * self._offset)
        g = int(self._inactive_color.green() + (self._active_color.green() - self._inactive_color.green()) * self._offset)
        b = int(self._inactive_color.blue() + (self._active_color.blue() - self._inactive_color.blue()) * self._offset)
        a = int(self._inactive_color.alpha() + (255 - self._inactive_color.alpha()) * self._offset)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(r, g, b, a))
        painter.drawRoundedRect(QRectF(0, 0, w, h), radius, radius)

        margin = 2.0
        thumb_d = h - margin * 2.0
        travel = w - thumb_d - margin * 2.0
        x = margin + travel * self._offset

        painter.setBrush(QColor(0, 0, 0, 32))
        painter.drawEllipse(QRectF(x, margin + 0.8, thumb_d, thumb_d))

        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(QRectF(x, margin, thumb_d, thumb_d))
        painter.end()


class AppleSegmentedControl(QWidget):
    """Apple iOS/macOS rounded pill segmented tab switcher with smooth sliding indicator."""

    current_changed = pyqtSignal(int)

    def __init__(self, labels: List[str], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._labels = list(labels)
        self._current_index = 0
        self._indicator_pos = 0.0
        self._hovered_index = -1
        self._palette = get_palette("light")

        self.setFixedHeight(32)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

        self._anim = QPropertyAnimation(self, b"indicatorPos", self)
        self._anim.setDuration(motion.ms(motion.MOVE))
        self._anim.setEasingCurve(motion.CURVE)

    def _get_indicator_pos(self) -> float:
        return self._indicator_pos

    def _set_indicator_pos(self, val: float) -> None:
        self._indicator_pos = val
        self.update()

    indicatorPos = pyqtProperty(float, fget=_get_indicator_pos, fset=_set_indicator_pos)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def set_labels(self, labels: List[str]) -> None:
        self._labels = list(labels)
        if self._current_index >= len(self._labels):
            self._current_index = max(0, len(self._labels) - 1)
            self._indicator_pos = float(self._current_index)
        self.update()

    def current_index(self) -> int:
        return self._current_index

    def set_current_index(self, idx: int, animate: bool = True, emit_signal: bool = False) -> None:
        if not (0 <= idx < len(self._labels)):
            return
        changed = idx != self._current_index
        self._current_index = idx
        if animate:
            self._anim.stop()
            self._anim.setStartValue(self._indicator_pos)
            self._anim.setEndValue(float(idx))
            self._anim.setEasingCurve(motion.CURVE)
            self._anim.setDuration(motion.ms(motion.MOVE))
            self._anim.start()
        else:
            self._indicator_pos = float(idx)
            self.update()
        if changed and emit_signal:
            self.current_changed.emit(idx)

    def _index_at(self, x: float) -> int:
        if not self._labels and not self.width():
            return -1
        count = len(self._labels)
        if count <= 0:
            return -1
        seg_w = self.width() / count
        return max(0, min(count - 1, int(x // seg_w)))

    def mouseMoveEvent(self, event) -> None:
        idx = self._index_at(event.position().x())
        if idx != self._hovered_index:
            self._hovered_index = idx
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hovered_index != -1:
            self._hovered_index = -1
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._labels:
            seg_w = self.width() / len(self._labels)
            idx = int(event.position().x() // seg_w)
            idx = max(0, min(len(self._labels) - 1, idx))
            if idx != self._current_index:
                self.set_current_index(idx, animate=True, emit_signal=True)
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        if not self._labels:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = float(self.width()), float(self.height())
        p = self._palette
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(118, 118, 128, 52 if p.is_dark else 32))
        painter.drawRoundedRect(QRectF(0, 0, w, h), 9.0, 9.0)

        pad = 2.5
        n = len(self._labels)
        seg_w = (w - pad * 2.0) / n

        # 悬停：只在未选中的段上铺一层极轻的底色，选中的段由指示块表达。
        if 0 <= self._hovered_index < n and self._hovered_index != self._current_index:
            hover_rect = QRectF(pad + seg_w * self._hovered_index, pad, seg_w, h - pad * 2.0)
            painter.setBrush(QColor(255, 255, 255, 56 if p.is_dark else 96))
            painter.drawRoundedRect(hover_rect, 7.5, 7.5)

        pill_x = pad + seg_w * self._indicator_pos
        pill_rect = QRectF(pill_x, pad, seg_w, h - pad * 2.0)

        # 选中块：更亮的底 + 一道极浅阴影，表示"浮起来"，不用强调色填充。
        if not p.is_dark:
            painter.setBrush(QColor(0, 0, 0, 14))
            painter.drawRoundedRect(pill_rect.translated(0, 0.7), 7.5, 7.5)
            painter.setBrush(QColor(255, 255, 255, 246))
        else:
            painter.setBrush(QColor(0, 0, 0, 70))
            painter.drawRoundedRect(pill_rect.translated(0, 0.7), 7.5, 7.5)
            painter.setBrush(QColor(99, 99, 102, 240))
        painter.drawRoundedRect(pill_rect, 7.5, 7.5)

        # 文字颜色随指示块位置插值：滑动过程中两段颜色连续过渡，不是硬切。
        idle = QColor(p.text_secondary)
        active = QColor(p.text_primary)
        font = painter.font()
        font.setPixelSize(int(round(TYPO.callout)))
        font.setWeight(500)
        painter.setFont(font)
        for idx, text in enumerate(self._labels):
            cell = QRectF(pad + seg_w * idx, 0, seg_w, h)
            weight = 1.0 - min(1.0, abs(float(idx) - self._indicator_pos))
            painter.setPen(motion.mix(idle, active, weight))
            painter.drawText(cell, Qt.AlignmentFlag.AlignCenter, text)

        painter.end()


class AppleDropdownPopup(QWidget):
    """Frameless Apple translucent dropdown popover with smooth fade + vertical slide animation."""

    item_selected = pyqtSignal(int)
    closed = pyqtSignal()

    ROW_H = 32
    PAD = 6

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

        self._items: List[Tuple[str, Any, Optional[str]]] = []  # (label, data, optional hex dot)
        self._selected_idx = 0
        self._hovered_idx = -1
        self._pressed_idx = -1
        self._keyboard_idx = -1
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._palette = get_palette("light")
        self._anim_group: Optional[QParallelAnimationGroup] = None
        self._closing = False

    def configure(
        self,
        items: List[Tuple[str, Any, Optional[str]]],
        selected_idx: int,
        palette: ThemePalette,
        min_width: int = 128,
    ) -> None:
        self._items = list(items)
        self._selected_idx = selected_idx
        self._hovered_idx = self._pressed_idx = self._keyboard_idx = -1
        self._palette = palette
        self._closing = False

        fm = self.fontMetrics()
        max_text_w = max((fm.horizontalAdvance(lbl) for lbl, _, _ in self._items), default=60)
        has_dots = any(dot for _, _, dot in self._items)
        w = max(min_width, max_text_w + (68 if has_dots else 54))
        h = self.PAD * 2 + self.ROW_H * len(self._items)
        self.setFixedSize(w, h)

    def show_animated(self, anchor_global: QPoint, align_right_x: Optional[int] = None) -> None:
        screen = QApplication.screenAt(anchor_global) or QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)

        x = anchor_global.x()
        if align_right_x is not None:
            x = align_right_x - self.width()
        x = max(avail.left() + 6, min(avail.right() - self.width() - 6, x))

        y = anchor_global.y() + 4
        if y + self.height() > avail.bottom() - 8:
            y = max(avail.top() + 6, anchor_global.y() - self.height() - 32)

        start_pos = QPoint(x, y - 8)
        end_pos = QPoint(x, y)

        self.move(start_pos)
        self.setWindowOpacity(0.0)
        self.show()
        self.setFocus(Qt.FocusReason.PopupFocusReason)

        if self._anim_group:
            self._anim_group.stop()
        grp = QParallelAnimationGroup()

        pos_anim = QPropertyAnimation(self, b"pos", grp)
        pos_anim.setDuration(motion.ms(motion.MOVE))
        pos_anim.setStartValue(start_pos)
        pos_anim.setEndValue(end_pos)
        pos_anim.setEasingCurve(motion.CURVE)

        op_anim = QPropertyAnimation(self, b"windowOpacity", grp)
        op_anim.setDuration(motion.ms(motion.STANDARD))
        op_anim.setStartValue(0.0)
        op_anim.setEndValue(1.0)
        op_anim.setEasingCurve(motion.CURVE)

        grp.addAnimation(pos_anim)
        grp.addAnimation(op_anim)
        self._anim_group = grp
        grp.start()

    def _row_rect(self, idx: int) -> QRect:
        return QRect(self.PAD, self.PAD + idx * self.ROW_H, self.width() - self.PAD * 2, self.ROW_H)

    def _row_at(self, pos: QPointF) -> int:
        idx = int((pos.y() - self.PAD) // self.ROW_H)
        if 0 <= idx < len(self._items):
            row = self._row_rect(idx)
            if row.x() <= pos.x() < row.x() + row.width():
                return idx
        return -1

    def mouseMoveEvent(self, event) -> None:
        idx = self._row_at(event.position())
        if idx != self._hovered_idx or self._keyboard_idx >= 0:
            self._keyboard_idx = -1
            self._hovered_idx = idx
            self.setCursor(Qt.CursorShape.PointingHandCursor if idx >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered_idx = self._pressed_idx = -1
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed_idx = self._row_at(event.position())
            if self._pressed_idx >= 0:
                event.accept()
                return
            if not self.rect().contains(event.pos()):
                self.hide()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._pressed_idx >= 0:
            idx, self._pressed_idx = self._pressed_idx, -1
            event.accept()
            if idx == self._row_at(event.position()):
                self._choose(idx)
            return
        super().mouseReleaseEvent(event)

    def _choose(self, idx: int) -> None:
        self._selected_idx = idx
        self.hide()
        self.item_selected.emit(idx)

    def keyPressEvent(self, event) -> None:
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        key = event.key()
        if mods != Qt.KeyboardModifier.NoModifier:
            super().keyPressEvent(event)
            return
        if key == Qt.Key.Key_Escape:
            event.accept()
            self.hide()
            return
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Home, Qt.Key.Key_End,
                   Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self._items:
            event.accept()
            idx = self._keyboard_idx if self._keyboard_idx >= 0 else self._selected_idx
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                if not event.isAutoRepeat():
                    self._choose(idx)
                return
            last = len(self._items) - 1
            if key == Qt.Key.Key_Home:
                idx = 0
            elif key == Qt.Key.Key_End:
                idx = last
            else:
                idx += 1 if key == Qt.Key.Key_Down else -1
            self._hovered_idx = -1
            self._keyboard_idx = max(0, min(last, idx))
            self.update()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.closed.emit()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect())
        p = self._palette

        # Glass rounded menu backdrop
        paint_apple_glass_background(painter, rect, p, 0.96, 13, draw_resize_grip=False)

        font = painter.font()
        font.setPixelSize(int(round(TYPO.callout)))

        for idx, (label, _, dot_hex) in enumerate(self._items):
            row_rect = QRectF(self._row_rect(idx))
            is_hover = idx == self._hovered_idx or idx == self._keyboard_idx
            is_sel = idx == self._selected_idx

            if is_hover:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(p.accent))
                painter.drawRoundedRect(row_rect.adjusted(1, 1, -1, -1), 8.0, 8.0)

            x_cursor = row_rect.left() + 10.0

            # Optional status dot
            if dot_hex:
                dot_col = QColor("#FFFFFF") if is_hover else QColor(dot_hex)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(dot_col)
                painter.drawEllipse(QPointF(x_cursor + 3.5, row_rect.center().y()), 3.5, 3.5)
                x_cursor += 14.0

            # Label
            font.setWeight(600 if is_sel else 500)
            painter.setFont(font)
            text_col = QColor("#FFFFFF") if is_hover else QColor(p.accent if is_sel else p.text_primary)
            painter.setPen(text_col)
            text_rect = QRectF(x_cursor, row_rect.top(), row_rect.right() - x_cursor - 24, row_rect.height())
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)

            # Crisp vector checkmark for selected option
            if is_sel:
                ck_col = QColor("#FFFFFF") if is_hover else QColor(p.accent)
                painter.setPen(QPen(ck_col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                cx = row_rect.right() - 14.0
                cy = row_rect.center().y()
                painter.drawLine(QPointF(cx - 3.6, cy + 0.2), QPointF(cx - 1.0, cy + 3.0))
                painter.drawLine(QPointF(cx - 1.0, cy + 3.0), QPointF(cx + 4.2, cy - 3.0))

        painter.end()


_UNSET = object()


class AppleDropdownButton(QPushButton):
    """Sleek Apple pill dropdown with smoothly rotating vector chevron and animated glass popover."""

    current_changed = pyqtSignal(int)

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        fixed_prefix: str = "",
        borderless: bool = False,
        align_right: bool = False,
    ):
        super().__init__(parent)
        self._items: List[Tuple[str, Any, Optional[str]]] = []
        self._current_index = 0
        self._palette = get_palette("light")
        self._fixed_prefix = fixed_prefix
        self._borderless = borderless
        self._align_right = align_right

        self._chevron_angle = 0.0
        self._hover_progress = 0.0
        self._popup_open = False

        self._popup = AppleDropdownPopup(self)
        self._popup.item_selected.connect(self._on_popup_selected)
        self._popup.closed.connect(self._on_popup_closed)

        self._chev_anim = QPropertyAnimation(self, b"chevronAngle", self)
        self._chev_anim.setDuration(motion.ms(motion.MOVE))
        self._chev_anim.setEasingCurve(motion.CURVE)

        self._hover_anim = QPropertyAnimation(self, b"hoverProgress", self)
        self._hover_anim.setDuration(motion.ms(motion.INSTANT))
        self._hover_anim.setEasingCurve(motion.CURVE)

        self.setFixedHeight(26 if borderless else 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._toggle_popup)

    def _get_chevron_angle(self) -> float:
        return self._chevron_angle

    def _set_chevron_angle(self, val: float) -> None:
        self._chevron_angle = val
        self.update()

    chevronAngle = pyqtProperty(float, fget=_get_chevron_angle, fset=_set_chevron_angle)

    def _get_hover_progress(self) -> float:
        return self._hover_progress

    def _set_hover_progress(self, val: float) -> None:
        self._hover_progress = val
        self.update()

    hoverProgress = pyqtProperty(float, fget=_get_hover_progress, fset=_set_hover_progress)

    def add_item(self, label: str, data: Any = _UNSET, dot_color: Optional[str] = None) -> None:
        self._items.append((label, label if data is _UNSET else data, dot_color))
        self.updateGeometry()
        self.update()

    def set_items(self, items: List[Tuple[str, Any, Optional[str]]]) -> None:
        self._items = list(items)
        if self._current_index >= len(self._items):
            self._current_index = 0
        self.updateGeometry()
        self.update()

    def set_fixed_prefix(self, text: str) -> None:
        """只改按钮上显示的文字，不改变选中项；用于把长选项压成固定短标签。"""
        if self._fixed_prefix != text:
            self._fixed_prefix = text
            self.updateGeometry()
            self.update()

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def current_index(self) -> int:
        return self._current_index

    def current_text(self) -> str:
        if 0 <= self._current_index < len(self._items):
            return self._items[self._current_index][0]
        return ""

    def current_data(self) -> Any:
        if 0 <= self._current_index < len(self._items):
            return self._items[self._current_index][1]
        return None

    def find_data(self, target: Any) -> int:
        for i, (_, data, _) in enumerate(self._items):
            if data == target:
                return i
        return -1

    def count(self) -> int:
        return len(self._items)

    def set_current_index(self, idx: int, emit_signal: bool = False) -> None:
        if 0 <= idx < len(self._items):
            changed = idx != self._current_index
            self._current_index = idx
            self.updateGeometry()
            self.update()
            if changed and emit_signal:
                self.current_changed.emit(idx)

    def set_current_text(self, text: str, emit_signal: bool = False) -> None:
        for i, (lbl, _, _) in enumerate(self._items):
            if lbl == text:
                self.set_current_index(i, emit_signal=emit_signal)
                return

    def sizeHint(self) -> QSize:
        display = self._fixed_prefix or self.current_text() or "选择"
        fm = self.fontMetrics()
        tw = fm.horizontalAdvance(display)
        has_dot = (
            not self._fixed_prefix
            and 0 <= self._current_index < len(self._items)
            and bool(self._items[self._current_index][2])
        )
        extra = (44 if has_dot else 34) if not self._borderless else 28
        return QSize(max(52, tw + extra), self.height())

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def enterEvent(self, event) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_progress)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_progress)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(event)

    def _animate_chevron(self, target_angle: float) -> None:
        self._chev_anim.stop()
        self._chev_anim.setStartValue(self._chevron_angle)
        self._chev_anim.setEndValue(target_angle)
        self._chev_anim.start()

    def keyPressEvent(self, event) -> None:
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if ((mods == Qt.KeyboardModifier.NoModifier and event.key() in
             (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Up, Qt.Key.Key_Down))
                or (mods == Qt.KeyboardModifier.AltModifier and event.key() == Qt.Key.Key_Down)):
            event.accept()
            if not event.isAutoRepeat() and not self._popup_open:
                self._toggle_popup()
            return
        super().keyPressEvent(event)

    def _toggle_popup(self) -> None:
        if self._popup.isVisible():
            self._popup.hide()
            return
        if not self._items:
            return
        self._popup_open = True
        self._animate_chevron(180.0)
        self._popup.configure(self._items, self._current_index, self._palette, min_width=max(112, self.width() + 18))
        anchor = self.mapToGlobal(QPoint(0, self.height()))
        align_rx = self.mapToGlobal(QPoint(self.width(), self.height())).x() if self._align_right else None
        self._popup.show_animated(anchor, align_right_x=align_rx)

    def _on_popup_selected(self, idx: int) -> None:
        self._current_index = idx
        self.updateGeometry()
        self.update()
        self.current_changed.emit(idx)

    def _on_popup_closed(self) -> None:
        self._popup_open = False
        self._animate_chevron(0.0)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p = self._palette
        t = max(self._hover_progress, 1.0 if self._popup_open else 0.0)

        focused = self.hasFocus() or self._popup_open
        if self._borderless:
            if t > 0.01:
                bg = QColor(118, 118, 128, int((66 if p.is_dark else 34) * t))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(bg)
                painter.drawRoundedRect(rect, 8.0, 8.0)
            if focused:
                painter.setPen(QPen(QColor(p.accent), 1.25))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rect, 8.0, 8.0)
        else:
            # Pill background
            base_bg = QColor(62, 62, 65, 220) if p.is_dark else QColor(255, 255, 255, 200)
            hover_bg = QColor(76, 76, 80, 240) if p.is_dark else QColor(255, 255, 255, 240)
            fill = QColor(
                int(base_bg.red() + (hover_bg.red() - base_bg.red()) * t),
                int(base_bg.green() + (hover_bg.green() - base_bg.green()) * t),
                int(base_bg.blue() + (hover_bg.blue() - base_bg.blue()) * t),
                int(base_bg.alpha() + (hover_bg.alpha() - base_bg.alpha()) * t),
            )
            border_col = QColor(p.accent) if focused else (
                QColor(255, 255, 255, int(30 + 28 * t)) if p.is_dark else QColor(0, 0, 0, int(22 + 24 * t))
            )
            painter.setBrush(fill)
            painter.setPen(QPen(border_col, 1.25 if focused else 1.0))
            painter.drawRoundedRect(rect, 9.0, 9.0)

        # Leading dot (optional)
        x = 9.0 if not self._borderless else 7.0
        dot_hex = (
            None
            if self._fixed_prefix or not (0 <= self._current_index < len(self._items))
            else self._items[self._current_index][2]
        )
        if dot_hex:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(dot_hex))
            painter.drawEllipse(QPointF(x + 3.2, rect.center().y()), 3.2, 3.2)
            x += 11.0

        # Text
        display = self._fixed_prefix or self.current_text()
        font = painter.font()
        font.setPixelSize(int(round(TYPO.subhead)))
        font.setWeight(600 if self._borderless else 500)
        painter.setFont(font)
        text_col = QColor(p.accent if self._popup_open else (p.text_primary if not self._borderless else (p.text_primary if t > 0.5 else p.text_secondary)))
        painter.setPen(text_col)
        text_rect = QRectF(x, 0, self.width() - x - 20.0, self.height())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, display)

        # Smoothly rotating vector chevron
        cx = self.width() - (11.5 if not self._borderless else 9.5)
        cy = self.height() / 2.0
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(self._chevron_angle)
        chev_col = QColor(p.accent if self._popup_open else p.text_secondary)
        painter.setPen(QPen(chev_col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawLine(QPointF(-3.4, -1.4), QPointF(0.0, 2.0))
        painter.drawLine(QPointF(0.0, 2.0), QPointF(3.4, -1.4))
        painter.restore()
        painter.end()


class DotsButton(QPushButton):
    """iOS 风格的"更多"按钮：三个点。

    用文本 "⋯" 在不同字体下会渲染成一条横线，所以这里直接画点，
    顺便带上 hover 底色和按下反馈。
    """

    def __init__(self, palette: ThemePalette, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._palette = palette
        self._hover = 0.0
        self._pressed = False
        self.setFixedSize(26, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setStyleSheet("background: transparent; border: none;")

        self._anim = QPropertyAnimation(self, b"hoverProgress", self)
        self._anim.setDuration(motion.ms(motion.INSTANT))
        self._anim.setEasingCurve(motion.CURVE)

    def _get_hover(self) -> float:
        return self._hover

    def _set_hover(self, value: float) -> None:
        self._hover = value
        self.update()

    hoverProgress = pyqtProperty(float, fget=_get_hover, fset=_set_hover)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def enterEvent(self, event) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(1.0)
        self._anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._pressed = False
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(0.0)
        self._anim.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._pressed:
            self._pressed = False
            self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p = self._palette
        rect = QRectF(0, 0, self.width(), self.height())

        if self._hover > 0.01 or self._pressed:
            tone = 58 if self._pressed else 34
            alpha = int(tone * max(self._hover, 0.4))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(118, 118, 128, alpha))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 7.0, 7.0)

        color = QColor(p.text_primary if self._hover > 0.5 or self._pressed else p.text_secondary)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        cy = rect.center().y()
        cx = rect.center().x()
        for dx in (-4.5, 0.0, 4.5):
            painter.drawEllipse(QPointF(cx + dx, cy), 1.45, 1.45)
        painter.end()


class AppleCheckButton(QPushButton):
    """Apple Reminders circular checkbox with crisp vector checkmark and press feedback."""

    def __init__(self, checked: bool = False, priority: int = 0, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._checked = checked
        self._priority = priority
        self._hovered = False
        self._pressed = False
        self._palette = get_palette("light")
        self._check_progress = 1.0 if checked else 0.0

        self.setFixedSize(22, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._anim = QPropertyAnimation(self, b"checkProgress", self)
        self._anim.setDuration(motion.ms(motion.MOVE))
        self._anim.setEasingCurve(motion.CURVE)

    def _get_progress(self) -> float:
        return self._check_progress

    def _set_progress(self, val: float) -> None:
        self._check_progress = val
        self.update()

    checkProgress = pyqtProperty(float, fget=_get_progress, fset=_set_progress)

    def set_state(self, checked: bool, priority: int, palette: ThemePalette, animate: bool = False) -> None:
        prev = self._checked
        self._checked = checked
        self._priority = priority
        self._palette = palette
        if animate and prev != checked:
            self._anim.stop()
            self._anim.setStartValue(self._check_progress)
            self._anim.setEndValue(1.0 if checked else 0.0)
            self._anim.start()
        else:
            self._check_progress = 1.0 if checked else 0.0
            self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._pressed:
            self._pressed = False
            self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(2.0, 2.0, 18.0, 18.0)
        t = max(0.0, min(1.0, self._check_progress))

        # 按下反馈：整个人缩到 0.92，松手回弹。幅度小，但手感差别很大。
        if self._pressed:
            center = rect.center()
            painter.translate(center)
            painter.scale(0.92, 0.92)
            painter.translate(-center)

        if t > 0.05:
            r = 9.0 * t
            center = rect.center()
            fill = QColor(self._palette.accent)
            fill.setAlpha(int(255 * t))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawEllipse(center, r, r)

            if t > 0.25:
                pen = QPen(
                    QColor("#FFFFFF"),
                    2.0,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
                painter.setPen(pen)
                p1 = QPointF(6.8, 11.2)
                p2 = QPointF(9.7, 14.0)
                p3 = QPointF(15.2, 8.0)
                prog = min(1.0, (t - 0.25) / 0.75)
                if prog < 0.45:
                    f = prog / 0.45
                    mid = QPointF(p1.x() + (p2.x() - p1.x()) * f, p1.y() + (p2.y() - p1.y()) * f)
                    painter.drawLine(p1, mid)
                else:
                    painter.drawLine(p1, p2)
                    f = (prog - 0.45) / 0.55
                    mid = QPointF(p2.x() + (p3.x() - p2.x()) * f, p2.y() + (p3.y() - p2.y()) * f)
                    painter.drawLine(p2, mid)
        else:
            if self._priority == 2:
                ring_color = QColor(self._palette.red)
            elif self._priority == 1:
                ring_color = QColor(self._palette.orange)
            else:
                ring_color = QColor(self._palette.accent if self._hovered else self._palette.text_tertiary)

            fill = QColor(ring_color.red(), ring_color.green(), ring_color.blue(), 30 if self._hovered else 0)
            painter.setBrush(fill)
            painter.setPen(QPen(ring_color, 1.7))
            painter.drawEllipse(rect)
        painter.end()


class AnimatedStackedWidget(QStackedWidget):
    """QStackedWidget with a light crossfade between pages.

    旧实现给切页前后各抓一张整页 pixmap 做推拉，代价随页面复杂度上升，
    首次进入 50 行的归档页会明显卡一下。现在只对新页做一次透明度过渡：
    切页成本与页面有多少控件无关，也符合 iOS 的"瞬切 + 轻微淡入"。
    """

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._fade_anim: Optional[QPropertyAnimation] = None
        self._fade_page: Optional[QWidget] = None

    def _release_fade(self) -> None:
        anim, page = self._fade_anim, self._fade_page
        self._fade_anim = self._fade_page = None
        if anim is not None:
            anim.stop()
            anim.deleteLater()
        if page is not None:
            # 接管关系由 Qt 管理：置空即销毁，界面回到无特效的常态绘制。
            page.setGraphicsEffect(None)

    def set_current_index_animated(self, idx: int, animate: bool = True) -> None:
        if idx == self.currentIndex() or not (0 <= idx < self.count()):
            return
        self.setCurrentIndex(idx)
        page = self.widget(idx)
        if not animate or page is None or not self.isVisible() or not motion.motion_enabled():
            return

        self._release_fade()
        effect = QGraphicsOpacityEffect(page)
        effect.setOpacity(0.0)
        page.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(motion.ms(motion.STANDARD))
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(motion.CURVE)
        anim.finished.connect(self._release_fade)
        self._fade_anim, self._fade_page = anim, page
        anim.start()


class DesktopLayerMirror(QWidget):
    """Dedicated non-ULW mirror window embedded inside Progman/WorkerW behind desktop icons.

    Avoids WA_TranslucentBackground so Windows 11 24H2/25H2 Progman composites it cleanly
    via SetLayeredWindowAttributes(LWA_ALPHA) + CreateRoundRectRgn without corrupting the
    interactive main window's UpdateLayeredWindow surface.
    """

    def __init__(self):
        super().__init__()
        self._snapshot = QPixmap()
        self.setWindowTitle("桌面待办 · Desktop Layer")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    def set_snapshot(self, pixmap: QPixmap) -> None:
        self._snapshot = pixmap
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if not self._snapshot.isNull():
            painter.drawPixmap(self.rect(), self._snapshot)
        painter.end()


class FramelessGlassWindow(QWidget):
    """Frameless rounded glass window with 8-direction resize, dragging, and smooth fade-in."""

    geometry_finished = pyqtSignal(int, int, int, int)

    RESIZE_MARGIN = 8

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._palette = get_palette("light")
        self._opacity = 0.88
        self._corner_radius = 20
        self._resizable = True
        self._drag_locked = False
        self._drag_header_height = 46
        self._opaque_capture_mode = False

        self._resize_edges = ""
        self._dragging = False
        self._press_global_pos = QPoint()
        self._press_geometry = QRect()

        self._fade_anim: Optional[QPropertyAnimation] = None

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

    def set_glass_style(self, palette: ThemePalette, opacity: float, corner_radius: int) -> None:
        self._palette = palette
        self._opacity = max(0.25, min(1.0, float(opacity)))
        self._corner_radius = max(8, min(32, int(corner_radius)))
        self.update()

    def set_drag_locked(self, locked: bool) -> None:
        self._drag_locked = locked

    def fade_show(self, duration: int = motion.STANDARD) -> None:
        """Show window with a crisp macOS-like opacity fade-in."""
        if self._fade_anim:
            self._fade_anim.stop()
        span = motion.ms(duration)
        if not span:
            self.setWindowOpacity(1.0)
            self.show()
            return
        self.setWindowOpacity(0.0)
        self.show()
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(span)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(motion.CURVE)
        self._fade_anim = anim
        anim.start()

    def render_opaque_snapshot(self) -> QPixmap:
        """Render the window onto an opaque glass backing (for LWA_ALPHA desktop-layer mirror)."""
        self._opaque_capture_mode = True
        try:
            dpr = self.devicePixelRatioF()
            pix = QPixmap(int(round(self.width() * dpr)), int(round(self.height() * dpr)))
            pix.setDevicePixelRatio(dpr)
            br, bg, bb = self._palette.bg_rgb
            pix.fill(QColor(br, bg, bb, 255))
            self.render(pix)
            return pix
        finally:
            self._opaque_capture_mode = False

    def _hit_test_edges(self, pos: QPoint) -> str:
        if not self._resizable:
            return ""
        m = self.RESIZE_MARGIN
        edges = ""
        if pos.y() <= m:
            edges += "T"
        elif pos.y() >= self.height() - m:
            edges += "B"
        if pos.x() <= m:
            edges += "L"
        elif pos.x() >= self.width() - m:
            edges += "R"
        return edges

    def _cursor_for_edges(self, edges: str) -> Qt.CursorShape:
        if edges in ("TL", "BR"):
            return Qt.CursorShape.SizeFDiagCursor
        if edges in ("TR", "BL"):
            return Qt.CursorShape.SizeBDiagCursor
        if edges in ("L", "R"):
            return Qt.CursorShape.SizeHorCursor
        if edges in ("T", "B"):
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            edges = self._hit_test_edges(pos)
            if edges:
                self._resize_edges = edges
                self._press_global_pos = event.globalPosition().toPoint()
                self._press_geometry = self.geometry()
                event.accept()
                return
            if not self._drag_locked and pos.y() <= self._drag_header_height:
                self._dragging = True
                self._press_global_pos = event.globalPosition().toPoint()
                self._press_geometry = self.geometry()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        global_pos = event.globalPosition().toPoint()
        if self._resize_edges:
            delta = global_pos - self._press_global_pos
            geo = QRect(self._press_geometry)
            min_w = max(260, self.minimumWidth())
            min_h = max(240, self.minimumHeight())

            if "R" in self._resize_edges:
                geo.setRight(max(geo.left() + min_w - 1, geo.right() + delta.x()))
            if "B" in self._resize_edges:
                geo.setBottom(max(geo.top() + min_h - 1, geo.bottom() + delta.y()))
            if "L" in self._resize_edges:
                new_left = min(geo.right() - min_w + 1, geo.left() + delta.x())
                geo.setLeft(new_left)
            if "T" in self._resize_edges:
                new_top = min(geo.bottom() - min_h + 1, geo.top() + delta.y())
                geo.setTop(new_top)

            self.setGeometry(geo)
            event.accept()
            return

        if self._dragging:
            delta = global_pos - self._press_global_pos
            self.move(self._press_geometry.topLeft() + delta)
            event.accept()
            return

        edges = self._hit_test_edges(event.position().toPoint())
        self.setCursor(self._cursor_for_edges(edges))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and (self._resize_edges or self._dragging):
            self._resize_edges = ""
            self._dragging = False
            g = self.geometry()
            self.geometry_finished.emit(g.x(), g.y(), g.width(), g.height())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        if not self._resize_edges and not self._dragging:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        paint_apple_glass_background(
            painter,
            QRectF(self.rect()),
            self._palette,
            self._opacity,
            self._corner_radius,
            draw_resize_grip=self._resizable and not self._opaque_capture_mode,
            opaque_fill=self._opaque_capture_mode,
        )
        painter.end()
