"""Archive & Retrospective (复盘中心) panel and pop-out dashboard window with bespoke Apple Calendar."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..database import TodoDatabase
from ..models import CATEGORIES
from ..theme import ThemePalette, build_stylesheet
from .apple_calendar import AppleCalendarWidget
from .custom_controls import (
    AppleDropdownButton,
    AppleSegmentedControl,
    FramelessGlassWindow,
    WindowsCaptionButton,
)
from .todo_row import TodoRowWidget


class ReviewContentWidget(QWidget):
    """Comprehensive retrospective & SQLite archive browser with Apple Calendar and animated dropdowns."""

    data_mutated = pyqtSignal()
    popout_requested = pyqtSignal()
    edit_todo_requested = pyqtSignal(int)

    def __init__(
        self,
        db: TodoDatabase,
        palette: ThemePalette,
        compact: bool = True,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.db = db
        self._palette = palette
        self._compact = compact
        self._range_index = 0  # 0: 今日, 1: 近7天, 2: 本月, 3: 全部, 4: 选日期
        self._selected_date = datetime.now().strftime("%Y-%m-%d")
        self._last_cal_ym = (datetime.now().year, datetime.now().month)
        self._cal_anim: Optional[QPropertyAnimation] = None
        self._build_ui()
        self.apply_theme(palette)
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Range segmented selector
        range_row = QHBoxLayout()
        range_row.setSpacing(6)
        self.range_seg = AppleSegmentedControl(["今日", "近7天", "本月", "全部", "选日期"])
        self.range_seg.current_changed.connect(self._on_range_changed)
        range_row.addWidget(self.range_seg, 1)

        if self._compact:
            self.popout_btn = QPushButton("独立大屏")
            self.popout_btn.setObjectName("AccentPillBtn")
            self.popout_btn.setToolTip("打开独立复盘窗口，带日历与完整复盘笔记")
            self.popout_btn.clicked.connect(self.popout_requested.emit)
            range_row.addWidget(self.popout_btn)
        root.addLayout(range_row)

        # Bespoke Apple Calendar container with smooth animated height reveal
        self.calendar_holder = QWidget(self)
        self.calendar_holder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.calendar_holder.setFixedHeight(0)
        self.calendar_holder.setVisible(False)
        cal_lay = QVBoxLayout(self.calendar_holder)
        cal_lay.setContentsMargins(0, 0, 0, 0)
        self.apple_calendar = AppleCalendarWidget(compact=self._compact, parent=self.calendar_holder)
        self.apple_calendar.date_selected.connect(self._on_calendar_date_selected)
        self.apple_calendar.month_changed.connect(self._on_calendar_month_changed)
        cal_lay.addWidget(self.apple_calendar)
        root.addWidget(self.calendar_holder)

        # Search + Animated Apple Dropdown Filters
        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索历史归档 / 待办关键字...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self.refresh)
        filter_row.addWidget(self.search_input, 1)

        self.status_drop = AppleDropdownButton(self, align_right=True)
        self.status_drop.add_item("全部状态", "all")
        self.status_drop.add_item("仅已归档", "archived", dot_color="#AF52DE")
        self.status_drop.add_item("完成+归档", "done", dot_color="#34C759")
        self.status_drop.add_item("进行中", "active", dot_color="#007AFF")
        self.status_drop.current_changed.connect(lambda _: self.refresh())
        filter_row.addWidget(self.status_drop)

        self.cat_drop = AppleDropdownButton(self, align_right=True)
        self.cat_drop.add_item("全部分类", None)
        for c in CATEGORIES:
            self.cat_drop.add_item(c, c)
        self.cat_drop.current_changed.connect(lambda _: self.refresh())
        filter_row.addWidget(self.cat_drop)
        root.addLayout(filter_row)

        # KPI Stats strip
        stats_row = QHBoxLayout()
        stats_row.setSpacing(6)
        self.stat_total = self._make_stat_card("总记录", "0")
        self.stat_done = self._make_stat_card("已完成/归档", "0")
        self.stat_rate = self._make_stat_card("完成率", "0%")
        self.stat_avg = self._make_stat_card("平均耗时", "—")
        for card, _ in (self.stat_total, self.stat_done, self.stat_rate, self.stat_avg):
            stats_row.addWidget(card, 1)
        root.addLayout(stats_row)

        # Sleek completion progress bar
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(5)
        root.addWidget(self.progress)

        # Scrollable timeline grouped by date
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumHeight(60 if self._compact else 90)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_container = QWidget()
        self.list_container.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.list_layout.setContentsMargins(0, 2, 6, 6)
        self.list_layout.setSpacing(6)
        self.scroll.setWidget(self.list_container)
        root.addWidget(self.scroll, 1)

        # Retrospective Reflection Card (复盘心得)
        self.reflection_card = QFrame()
        self.reflection_card.setObjectName("GlassCard")
        ref_lay = QVBoxLayout(self.reflection_card)
        ref_lay.setContentsMargins(10, 8, 10, 8)
        ref_lay.setSpacing(6)

        ref_top = QHBoxLayout()
        self.ref_title_lbl = QLabel("复盘心得")
        self.ref_title_lbl.setStyleSheet("font-size: 12px; font-weight: 700; background: transparent;")
        self.ref_saved_lbl = QLabel("")
        self.ref_saved_lbl.setObjectName("RefSavedHint")
        self.save_ref_btn = QPushButton("保存复盘")
        self.save_ref_btn.setObjectName("AccentPillBtn")
        self.save_ref_btn.clicked.connect(self._save_reflection)
        self.export_btn = QPushButton("导出 MD")
        self.export_btn.setObjectName("SoftBtn")
        self.export_btn.setToolTip("导出当前时间段的 Markdown 复盘报告")
        self.export_btn.clicked.connect(self._export_markdown)

        ref_top.addWidget(self.ref_title_lbl)
        ref_top.addWidget(self.ref_saved_lbl)
        ref_top.addStretch()
        ref_top.addWidget(self.export_btn)
        ref_top.addWidget(self.save_ref_btn)
        ref_lay.addLayout(ref_top)

        self.reflection_edit = QTextEdit()
        self.reflection_edit.setPlaceholderText("写下今日/本阶段复盘：完成了什么？卡点在哪？明天如何优化？")
        self.reflection_edit.setFixedHeight(58 if self._compact else 74)
        ref_lay.addWidget(self.reflection_edit)
        root.addWidget(self.reflection_card)

    def _make_stat_card(self, label: str, val: str) -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setObjectName("StatCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(1)
        val_lbl = QLabel(val)
        val_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        val_lbl.setObjectName("StatValue")
        txt_lbl = QLabel(label)
        txt_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        txt_lbl.setObjectName("StatLabel")
        lay.addWidget(val_lbl)
        lay.addWidget(txt_lbl)
        return card, val_lbl

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.range_seg.set_palette(palette)
        self.status_drop.set_palette(palette)
        self.cat_drop.set_palette(palette)
        self.apple_calendar.set_palette(palette)
        self.progress.setStyleSheet(
            f"""
            QProgressBar {{
                background: {palette.pill_bg};
                border: none;
                border-radius: 2.5px;
            }}
            QProgressBar::chunk {{
                background: {palette.accent};
                border-radius: 2.5px;
            }}
            """
        )
        for lbl in self.findChildren(QLabel, "StatValue"):
            lbl.setStyleSheet(
                f"color: {palette.text_primary}; font-size: 14px; font-weight: 700; background: transparent;"
            )
        for lbl in self.findChildren(QLabel, "StatLabel"):
            lbl.setStyleSheet(
                f"color: {palette.text_tertiary}; font-size: 10px; background: transparent;"
            )
        self.ref_saved_lbl.setStyleSheet(
            f"color: {palette.green}; font-size: 10.5px; font-weight: 600; background: transparent;"
        )
        self._refresh_calendar_data(direction=0)
        self.refresh()

    def _animate_calendar_visible(self, visible: bool, animate: bool = True) -> None:
        if self._cal_anim:
            self._cal_anim.stop()

        # In compact widget mode, temporarily fold reflection card while calendar is open so zero overlap occurs
        if self._compact:
            self.reflection_card.setVisible(not visible)

        if visible:
            self.calendar_holder.setVisible(True)
            self._refresh_calendar_data(direction=0)
            target_h = self.apple_calendar.ideal_height()
        else:
            target_h = 0

        if not animate or not self.isVisible():
            self.calendar_holder.setMinimumHeight(target_h)
            self.calendar_holder.setMaximumHeight(target_h)
            if not visible:
                self.calendar_holder.setVisible(False)
            return

        start_h = self.calendar_holder.height()
        self.calendar_holder.setMinimumHeight(0)
        anim = QPropertyAnimation(self.calendar_holder, b"maximumHeight", self)
        anim.setDuration(220)
        anim.setStartValue(start_h)
        anim.setEndValue(target_h)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _done():
            if visible:
                h = self.apple_calendar.ideal_height()
                self.calendar_holder.setMinimumHeight(h)
                self.calendar_holder.setMaximumHeight(h)
            else:
                self.calendar_holder.setMinimumHeight(0)
                self.calendar_holder.setMaximumHeight(0)
                self.calendar_holder.setVisible(False)

        anim.finished.connect(_done)
        self._cal_anim = anim
        anim.start()

    def _refresh_calendar_data(self, direction: int = 0) -> None:
        y, m = self.apple_calendar.current_year_month()
        summary = self.db.get_month_day_summary(y, m)
        self.apple_calendar.set_month_summary(summary, direction=direction)
        if self.calendar_holder.isVisible() and (not self._cal_anim or self._cal_anim.state() != QPropertyAnimation.State.Running):
            h = self.apple_calendar.ideal_height()
            self.calendar_holder.setMinimumHeight(h)
            self.calendar_holder.setMaximumHeight(h)

    def _on_calendar_month_changed(self, year: int, month: int) -> None:
        prev_y, prev_m = self._last_cal_ym
        direction = 1 if (year, month) > (prev_y, prev_m) else -1
        self._last_cal_ym = (year, month)
        self._refresh_calendar_data(direction=direction)

    def _on_calendar_date_selected(self, date_str: str) -> None:
        self._selected_date = date_str
        self.refresh()

    def _current_date_bounds(self) -> tuple[Optional[str], Optional[str], str, str]:
        today = datetime.now().date()
        if self._range_index == 0:
            d = today.strftime("%Y-%m-%d")
            return d, d, "今日", d
        if self._range_index == 1:
            d_from = (today - timedelta(days=6)).strftime("%Y-%m-%d")
            d_to = today.strftime("%Y-%m-%d")
            return d_from, d_to, "近7天", f"week-{today.strftime('%Y-W%W')}"
        if self._range_index == 2:
            d_from = today.replace(day=1).strftime("%Y-%m-%d")
            d_to = today.strftime("%Y-%m-%d")
            return d_from, d_to, "本月", today.strftime("%Y-%m")
        if self._range_index == 4:
            return self._selected_date, self._selected_date, self._selected_date, self._selected_date
        return None, None, "全部历史", today.strftime("%Y-%m-%d")

    def _on_range_changed(self, idx: int) -> None:
        self._range_index = idx
        self._animate_calendar_visible(idx == 4, animate=True)
        self.refresh()

    def refresh(self) -> None:
        d_from, d_to, range_label, note_key = self._current_date_bounds()
        status_filter = self.status_drop.current_data() or "all"
        cat = self.cat_drop.current_data()

        data = self.db.get_review_data(
            date_from=d_from,
            date_to=d_to,
            search=self.search_input.text(),
            status_filter=status_filter,
            category=cat,
        )
        stats = data["stats"]

        self.stat_total[1].setText(str(stats["total"]))
        self.stat_done[1].setText(str(stats["finished_count"]))
        self.stat_rate[1].setText(f"{stats['completion_rate']:.0f}%")
        self.stat_avg[1].setText(stats["avg_duration_text"])
        self.progress.setValue(int(round(stats["completion_rate"])))

        if self.calendar_holder.isVisible():
            self._refresh_calendar_data(direction=0)

        self.ref_title_lbl.setText(f"复盘心得 · {range_label}")
        saved_note = self.db.get_review_note("day", note_key)
        if self.reflection_edit.toPlainText() != saved_note:
            self.reflection_edit.setPlainText(saved_note)
        self.ref_saved_lbl.setText("")

        while self.list_layout.count():
            child = self.list_layout.takeAt(0)
            w = child.widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        p = self._palette
        if not data["by_day"]:
            empty = QLabel("该时间段暂无待办或归档记录")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(
                f"color: {p.text_tertiary}; font-size: 12.5px; padding: 32px 0; background: transparent;"
            )
            self.list_layout.addWidget(empty)
        else:
            today_str = datetime.now().strftime("%Y-%m-%d")
            yesterday_str = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
            for day_str, items in data["by_day"]:
                suffix = ""
                if day_str == today_str:
                    suffix = " · 今天"
                elif day_str == yesterday_str:
                    suffix = " · 昨天"
                day_hdr = QLabel(f"{day_str}{suffix}  ({len(items)})")
                day_hdr.setStyleSheet(
                    f"color: {p.text_secondary}; font-size: 11px; font-weight: 700; "
                    "padding: 4px 4px 1px 4px; background: transparent;"
                )
                self.list_layout.addWidget(day_hdr)

                for item in items:
                    row = TodoRowWidget(item, p, compact=True, parent=self.list_container)
                    row.toggle_requested.connect(self._on_toggle_item)
                    row.inline_renamed.connect(self._on_rename_item)
                    row.edit_requested.connect(self.edit_todo_requested.emit)
                    row.archive_requested.connect(self._on_archive_item)
                    row.restore_requested.connect(self._on_restore_item)
                    row.delete_requested.connect(self._on_delete_item)
                    row.priority_changed.connect(self._on_priority_changed)
                    row.category_changed.connect(self._on_category_changed)
                    self.list_layout.addWidget(row)

        self.list_layout.addStretch()

    def _on_toggle_item(self, todo_id: int) -> None:
        item = self.db.get_todo(todo_id)
        if item and item.status == "archived":
            self.db.restore_todo(todo_id, to_status="active")
        else:
            self.db.toggle_complete(todo_id)
        self.data_mutated.emit()
        self.refresh()

    def _on_rename_item(self, todo_id: int, new_title: str) -> None:
        self.db.update_todo(todo_id, title=new_title)
        self.data_mutated.emit()
        self.refresh()

    def _on_archive_item(self, todo_id: int) -> None:
        self.db.archive_todo(todo_id)
        self.data_mutated.emit()
        self.refresh()

    def _on_restore_item(self, todo_id: int) -> None:
        self.db.restore_todo(todo_id, to_status="active")
        self.data_mutated.emit()
        self.refresh()

    def _on_delete_item(self, todo_id: int) -> None:
        self.db.delete_todo(todo_id)
        self.data_mutated.emit()
        self.refresh()

    def _on_priority_changed(self, todo_id: int, prio: int) -> None:
        self.db.update_todo(todo_id, priority=prio)
        self.data_mutated.emit()
        self.refresh()

    def _on_category_changed(self, todo_id: int, cat: str) -> None:
        self.db.update_todo(todo_id, category=cat)
        self.data_mutated.emit()
        self.refresh()

    def _save_reflection(self) -> None:
        _, _, _, note_key = self._current_date_bounds()
        self.db.save_review_note("day", note_key, self.reflection_edit.toPlainText())
        self.ref_saved_lbl.setText("已存入数据库 ✓")
        if self.calendar_holder.isVisible():
            self._refresh_calendar_data(direction=0)

    def _export_markdown(self) -> None:
        d_from, d_to, range_label, note_key = self._current_date_bounds()
        md = self.db.export_review_markdown(
            date_from=d_from,
            date_to=d_to,
            range_label=range_label,
            reflection_key=note_key,
        )
        default_name = f"待办复盘_{datetime.now().strftime('%Y%m%d')}.md"
        path, _ = QFileDialog.getSaveFileName(
            self, "导出复盘报告 (Markdown)", default_name, "Markdown Files (*.md);;All Files (*)"
        )
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(md)
            self.ref_saved_lbl.setText("已导出 Markdown ✓")


class ReviewWindow(FramelessGlassWindow):
    """Spacious pop-out Apple-style Retrospective Dashboard (always accessible via Tray/Button)."""

    def __init__(
        self,
        db: TodoDatabase,
        palette: ThemePalette,
        corner_radius: int = 20,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("归档与复盘中心 · 待办浮窗")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Window
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.resize(640, 760)
        self.setMinimumSize(480, 620)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 16)
        root.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("归档与复盘中心")
        title.setStyleSheet("font-size: 16px; font-weight: 700; background: transparent;")
        sub = QLabel("随时回顾每条待办的时间线、完成效率与复盘思考")
        sub.setObjectName("SubSubtitle")
        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        title_col.addWidget(title)
        title_col.addWidget(sub)

        self.close_btn = WindowsCaptionButton("close", self)
        self.close_btn.setToolTip("关闭复盘窗口")
        self.close_btn.clicked.connect(self.hide)
        header.addLayout(title_col, 1)
        header.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        self.content = ReviewContentWidget(db, palette, compact=False, parent=self)
        root.addWidget(self.content, 1)

        self.apply_theme(palette, corner_radius)

    def apply_theme(self, palette: ThemePalette, corner_radius: int = 20) -> None:
        self.set_glass_style(palette, 0.95, corner_radius)
        self.setStyleSheet(build_stylesheet(palette))
        self.close_btn.set_palette(palette)
        for lbl in self.findChildren(QLabel, "SubSubtitle"):
            lbl.setStyleSheet(f"color: {palette.text_tertiary}; font-size: 11px; background: transparent;")
        self.content.apply_theme(palette)
