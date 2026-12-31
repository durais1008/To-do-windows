"""Bespoke Apple macOS / iOS style Calendar widget with smooth month slide transitions and activity dots."""

from __future__ import annotations

import calendar
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import (
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    pyqtProperty,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QToolTip, QVBoxLayout, QWidget

from ..theme import ThemePalette, get_palette
from ..ui import motion
from ..ui.tokens import TYPO, px

WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"]


class _NavCircleButton(QPushButton):
    """Crisp circular Apple chevron button for prev/next month navigation."""

    def __init__(self, direction: int, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._dir = direction  # -1 = prev, +1 = next
        self._hover = 0.0
        self._palette = get_palette("light")
        self.setFixedSize(26, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._anim = QPropertyAnimation(self, b"hoverVal", self)
        self._anim.setDuration(motion.ms(motion.INSTANT))
        self._anim.setEasingCurve(motion.CURVE)

    def _get_h(self) -> float:
        return self._hover

    def _set_h(self, v: float) -> None:
        self._hover = v
        self.update()

    hoverVal = pyqtProperty(float, fget=_get_h, fset=_set_h)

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
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(0.0)
        self._anim.start()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p = self._palette

        if self._hover > 0.01:
            bg = QColor(118, 118, 128, int((72 if p.is_dark else 36) * self._hover))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawEllipse(QRectF(1, 1, self.width() - 2, self.height() - 2))

        col = QColor(p.accent if self._hover > 0.5 else p.text_secondary)
        painter.setPen(QPen(col, 1.65, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        cx, cy = self.width() / 2.0, self.height() / 2.0
        d = 2.6 * self._dir
        painter.drawLine(QPointF(cx - d * 0.6, cy - 4.0), QPointF(cx + d, cy))
        painter.drawLine(QPointF(cx + d, cy), QPointF(cx - d * 0.6, cy + 4.0))
        painter.end()


class _CalendarGrid(QWidget):
    """Custom-painted 6x7 Apple Calendar date grid with animated month transition & activity dots."""

    date_clicked = pyqtSignal(date)

    def __init__(self, compact: bool = True, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._compact = compact
        self._year = date.today().year
        self._month = date.today().month
        self._selected = date.today()
        self._hovered_idx = -1
        self._palette = get_palette("light")
        self._summary: Dict[str, Dict[str, Any]] = {}
        self._cells: List[Tuple[date, bool]] = []  # (day_date, is_current_month)
        self._slide_offset = 0.0
        self._fade_alpha = 1.0

        self.setMouseTracking(True)
        self._row_count = 5
        self._row_h = 25 if compact else 28
        self._hdr_h = 19 if compact else 21
        self.setFixedHeight(self._hdr_h + self._row_h * 5)

        self._slide_anim = QPropertyAnimation(self, b"slideOffset", self)
        self._slide_anim.setDuration(motion.ms(motion.MOVE))
        self._slide_anim.setEasingCurve(motion.CURVE)

        self._rebuild_cells()

    def _get_slide(self) -> float:
        return self._slide_offset

    def _set_slide(self, v: float) -> None:
        self._slide_offset = v
        self._fade_alpha = max(0.25, 1.0 - abs(v) / 36.0)
        self.update()

    slideOffset = pyqtProperty(float, fget=_get_slide, fset=_set_slide)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def set_month(self, year: int, month: int, summary: Dict[str, Dict[str, Any]], direction: int = 0) -> None:
        self._year = year
        self._month = month
        self._summary = dict(summary)
        self._rebuild_cells()
        if direction != 0:
            self._slide_anim.stop()
            self._slide_anim.setStartValue(28.0 * direction)
            self._slide_anim.setEndValue(0.0)
            self._slide_anim.start()
        else:
            self._slide_offset = 0.0
            self._fade_alpha = 1.0
            self.update()

    def set_selected(self, d: date) -> None:
        self._selected = d
        self.update()

    def _rebuild_cells(self) -> None:
        cal = calendar.Calendar(firstweekday=0)
        days = list(cal.itermonthdates(self._year, self._month))
        # Use exact needed weeks (4, 5, or 6 rows) just like native Apple macOS Calendar
        self._row_count = max(5, (len(days) + 6) // 7)
        target_cells = self._row_count * 7
        while len(days) < target_cells:
            last = days[-1]
            days.append(date.fromordinal(last.toordinal() + 1))
        self._cells = [(d, d.month == self._month) for d in days[:target_cells]]
        self.setFixedHeight(self._hdr_h + self._row_h * self._row_count)

    def _cell_index_at(self, pos: QPointF) -> int:
        hdr_h = float(self._hdr_h)
        if pos.y() < hdr_h:
            return -1
        col_w = self.width() / 7.0
        row_h = (self.height() - hdr_h) / self._row_count
        col = int(pos.x() // col_w)
        row = int((pos.y() - hdr_h) // row_h)
        if 0 <= col < 7 and 0 <= row < self._row_count:
            return row * 7 + col
        return -1

    def mouseMoveEvent(self, event) -> None:
        idx = self._cell_index_at(event.position())
        if idx != self._hovered_idx:
            self._hovered_idx = idx
            self.setCursor(Qt.CursorShape.PointingHandCursor if idx >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()
            if idx >= 0:
                d, _ = self._cells[idx]
                key = d.strftime("%Y-%m-%d")
                info = self._summary.get(key)
                if info:
                    parts = [key]
                    if info["total"] > 0:
                        parts.append(f"共 {info['total']} 项（当天完成 {info['finished']} 项）")
                    if info["has_note"]:
                        parts.append("含复盘心得")
                    QToolTip.showText(event.globalPosition().toPoint(), " · ".join(parts), self)
                else:
                    QToolTip.hideText()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered_idx = -1
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self._cell_index_at(event.position())
            if idx >= 0:
                d, _ = self._cells[idx]
                self._selected = d
                self.update()
                self.date_clicked.emit(d)
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p = self._palette

        hdr_h = float(self._hdr_h)
        col_w = self.width() / 7.0
        row_h = (self.height() - hdr_h) / self._row_count

        # Weekday strip
        wf = QFont(painter.font())
        wf.setPixelSize(int(round(TYPO.caption)))
        wf.setWeight(600)
        painter.setFont(wf)
        for col, wd in enumerate(WEEKDAYS):
            cell = QRectF(col * col_w, 0, col_w, hdr_h)
            col_txt = QColor(p.text_tertiary)
            if col >= 5:
                col_txt.setAlpha(190)
            painter.setPen(col_txt)
            painter.drawText(cell, Qt.AlignmentFlag.AlignCenter, wd)

        # Date cells with smooth horizontal slide
        painter.save()
        painter.translate(self._slide_offset, 0.0)
        painter.setOpacity(self._fade_alpha)

        today = date.today()
        df = QFont(painter.font())
        df.setPixelSize(int(round(TYPO.caption if self._compact else TYPO.callout)))
        circle_d = min(col_w - 8.0, row_h - 7.0, 21.0 if self._compact else 25.0)

        for idx, (d, in_month) in enumerate(self._cells):
            row, col = divmod(idx, 7)
            cell = QRectF(col * col_w, hdr_h + row * row_h, col_w, row_h)
            cx = cell.center().x()
            cy = cell.top() + (row_h - 5.5) / 2.0
            c_rect = QRectF(cx - circle_d / 2.0, cy - circle_d / 2.0, circle_d, circle_d)

            is_selected = d == self._selected
            is_today = d == today
            is_hover = idx == self._hovered_idx

            if is_selected:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(p.accent))
                painter.drawEllipse(c_rect)
            elif is_today:
                painter.setPen(QPen(QColor(p.accent), 1.2))
                bg = QColor(p.accent)
                bg.setAlpha(36 if p.is_dark else 26)
                painter.setBrush(bg)
                painter.drawEllipse(c_rect)
            elif is_hover:
                painter.setPen(Qt.PenStyle.NoPen)
                bg = QColor(255, 255, 255, 26) if p.is_dark else QColor(0, 0, 0, 14)
                painter.setBrush(bg)
                painter.drawEllipse(c_rect)

            # Day numeral
            df.setWeight(700 if (is_selected or is_today) else 500)
            painter.setFont(df)
            if is_selected:
                txt_col = QColor("#FFFFFF")
            elif is_today:
                txt_col = QColor(p.accent)
            elif not in_month:
                txt_col = QColor(p.text_tertiary)
                txt_col.setAlpha(86)
            else:
                txt_col = QColor(p.text_primary)
            painter.setPen(txt_col)
            painter.drawText(c_rect, Qt.AlignmentFlag.AlignCenter, str(d.day))

            # Activity indicator dots below day circle
            info = self._summary.get(d.strftime("%Y-%m-%d"))
            if info:
                dots: List[QColor] = []
                if info["total"] > 0:
                    all_done = info["finished"] >= info["total"]
                    dots.append(QColor("#FFFFFF" if is_selected else (p.green if all_done else p.accent)))
                if info["has_note"]:
                    dots.append(QColor("#FFE5B4" if is_selected else p.orange))

                dot_y = cell.bottom() - 3.0
                dot_r = 1.9
                spacing = 5.4
                start_x = cx - ((len(dots) - 1) * spacing) / 2.0
                painter.setPen(Qt.PenStyle.NoPen)
                for j, dc in enumerate(dots):
                    # On selected day keep dots crisp colored below the blue circle
                    if is_selected:
                        if j == 0 and info["total"] > 0:
                            dc = QColor(p.green if info["finished"] >= info["total"] else p.accent)
                        else:
                            dc = QColor(p.orange)
                    painter.setBrush(dc)
                    painter.drawEllipse(QPointF(start_x + j * spacing, dot_y), dot_r, dot_r)

        painter.restore()
        painter.end()


class AppleCalendarWidget(QFrame):
    """Complete Apple-style Calendar Card with month header, Today pill, legend, and activity dots."""

    date_selected = pyqtSignal(str)  # YYYY-MM-DD
    month_changed = pyqtSignal(int, int)

    def __init__(self, compact: bool = True, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._compact = compact
        self._year = date.today().year
        self._month = date.today().month
        self._selected = date.today()
        self._palette = get_palette("light")
        self.setObjectName("GlassCard")

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 9, 10, 8)
        root.setSpacing(6)

        # Header row: 2026年 12月   [今天]  <  >
        hdr = QHBoxLayout()
        hdr.setSpacing(6)

        self.month_lbl = QLabel(f"{self._year}年 {self._month}月")
        self.month_lbl.setStyleSheet(f"font-size: {px(TYPO.body)}; font-weight: 700; background: transparent;")
        hdr.addWidget(self.month_lbl)
        hdr.addStretch()

        self.today_btn = QPushButton("今天")
        self.today_btn.setObjectName("AccentPillBtn")
        self.today_btn.setFixedHeight(23)
        self.today_btn.setStyleSheet(f"padding: 2px 9px; font-size: {px(TYPO.caption)};")
        self.today_btn.clicked.connect(self.jump_to_today)
        hdr.addWidget(self.today_btn)

        self.prev_btn = _NavCircleButton(-1, self)
        self.prev_btn.setToolTip("上个月")
        self.prev_btn.clicked.connect(lambda: self._shift_month(-1))
        hdr.addWidget(self.prev_btn)

        self.next_btn = _NavCircleButton(1, self)
        self.next_btn.setToolTip("下个月")
        self.next_btn.clicked.connect(lambda: self._shift_month(1))
        hdr.addWidget(self.next_btn)

        root.addLayout(hdr)

        self.grid = _CalendarGrid(compact=compact, parent=self)
        self.grid.date_clicked.connect(self._on_grid_clicked)
        root.addWidget(self.grid)

        # Subtle color dot legend
        legend = QHBoxLayout()
        legend.setContentsMargins(2, 0, 2, 0)
        legend.setSpacing(10)
        self._legend_lbl = QLabel("● 待办  ● 已完成  ● 含复盘笔记")
        self._legend_lbl.setFixedHeight(15)
        self._legend_lbl.setObjectName("CalLegend")
        legend.addStretch()
        legend.addWidget(self._legend_lbl)
        root.addLayout(legend)
        self._sync_fixed_height()

    def ideal_height(self) -> int:
        # top/bottom margins (9+8=17) + header (26) + spacing*2 (12) + grid + legend (15) + border (4)
        return 17 + 26 + 12 + self.grid.height() + 15 + 4

    def _sync_fixed_height(self) -> None:
        self.setFixedHeight(self.ideal_height())

    def current_year_month(self) -> Tuple[int, int]:
        return self._year, self._month

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.prev_btn.set_palette(palette)
        self.next_btn.set_palette(palette)
        self.grid.set_palette(palette)
        self._legend_lbl.setText(
            f"<span style='color:{palette.accent};'>●</span> 待办 &nbsp;"
            f"<span style='color:{palette.green};'>●</span> 已完成 &nbsp;"
            f"<span style='color:{palette.orange};'>●</span> 有复盘笔记"
        )
        self._legend_lbl.setStyleSheet(f"color: {palette.text_tertiary}; font-size: {px(TYPO.micro)}; background: transparent;")

    def set_month_summary(self, summary: Dict[str, Dict[str, Any]], direction: int = 0) -> None:
        self.month_lbl.setText(f"{self._year}年 {self._month}月")
        self.grid.set_month(self._year, self._month, summary, direction=direction)
        self._sync_fixed_height()

    def _shift_month(self, delta: int) -> None:
        m = self._month + delta
        y = self._year
        if m < 1:
            m = 12
            y -= 1
        elif m > 12:
            m = 1
            y += 1
        self._year, self._month = y, m
        self.month_lbl.setText(f"{y}年 {m}月")
        self.month_changed.emit(y, m)

    def jump_to_today(self) -> None:
        today = date.today()
        prev_ym = (self._year, self._month)
        self._year, self._month = today.year, today.month
        self._selected = today
        self.grid.set_selected(today)
        self.month_lbl.setText(f"{self._year}年 {self._month}月")
        if prev_ym != (self._year, self._month):
            self.month_changed.emit(self._year, self._month)
        self.date_selected.emit(today.strftime("%Y-%m-%d"))

    def _on_grid_clicked(self, d: date) -> None:
        self._selected = d
        if (d.year, d.month) != (self._year, self._month):
            self._year, self._month = d.year, d.month
            self.month_lbl.setText(f"{self._year}年 {self._month}月")
            self.month_changed.emit(self._year, self._month)
        self.date_selected.emit(d.strftime("%Y-%m-%d"))
