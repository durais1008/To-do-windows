"""紧凑复盘页与独立复盘窗口。列表、日历和心得各自按需更新。"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from weakref import WeakValueDictionary

from PyQt6.QtCore import (
    QEasingCurve, QPropertyAnimation, QSignalBlocker, Qt, QTimer, pyqtSignal,
)
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from ..models import CATEGORIES, TodoItem
from ..review import period_bounds
from ..review_export import ReviewExport
from ..theme import ThemePalette, build_stylesheet
from .apple_calendar import AppleCalendarWidget
from .custom_controls import (
    AppleDropdownButton,
    AppleSegmentedControl,
    FramelessGlassWindow,
    WindowsCaptionButton,
)
from .note_session import NoteKey, NoteSession
from .todo_row import TodoRowWidget

if TYPE_CHECKING:
    from ..database import TodoDatabase
    from ..task_service import TaskService


class ReviewContentWidget(QWidget):
    """由主窗口在首次显示、任务变动或跨日时调用 refresh。"""

    popout_requested = pyqtSignal()
    edit_todo_requested = pyqtSignal(int)
    PAGE_SIZE = 50
    MAX_PAGES = 3
    # 同一库的内嵌页与独立窗不能同时发起导出（包括选择路径的嵌套事件循环）。
    _export_owners = WeakValueDictionary()

    def __init__(
        self,
        db: TodoDatabase,
        palette: ThemePalette,
        compact: bool = True,
        parent: Optional[QWidget] = None,
        *,
        service: TaskService,
        notes: NoteSession,
    ):
        super().__init__(parent)
        self.db = db
        self.service = service
        self.notes = notes
        self._palette = palette
        self._compact = compact
        self._range_index = 0
        self._selected_date = date.today().isoformat()
        self._period = None
        self._note_key: NoteKey | None = None
        self._groups: list[tuple[str, list[TodoItem]]] = []
        self._offset = 0
        self._window_start = 0
        self._rows_released = False
        self._export_job: ReviewExport | None = None
        self._export_token = None
        self._export_timer = QTimer(self)
        self._export_timer.setInterval(30)
        self._export_timer.timeout.connect(self._finish_export)
        self._cal_anim: QPropertyAnimation | None = None
        self.apple_calendar: AppleCalendarWidget | None = None
        self._month_summary = {}
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)
        self._search_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._search_timer.timeout.connect(self._filters_changed)
        self._build_ui()
        self.notes.edited.connect(self._on_note_edited)
        self.notes.saved.connect(self._on_note_saved)
        self.notes.failed.connect(self._update_save_error)
        self.apply_theme(palette)
        self._update_save_error()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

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

        # 先占位，第一次选日期才创建日历控件并读取当月数据。
        self.calendar_holder = QWidget(self)
        self.calendar_holder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.calendar_holder.setFixedHeight(0)
        self.calendar_holder.hide()
        root.addWidget(self.calendar_holder)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索历史归档 / 待办关键字...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(lambda: self._search_timer.start())
        filter_row.addWidget(self.search_input, 1)

        self.status_drop = AppleDropdownButton(self, align_right=True)
        self.status_drop.add_item("全部状态", "all")
        self.status_drop.add_item("仅已归档", "archived", dot_color="#AF52DE")
        self.status_drop.add_item("已完成", "done", dot_color="#34C759")
        self.status_drop.add_item("进行中", "active", dot_color="#007AFF")
        self.status_drop.current_changed.connect(self._filters_changed)
        filter_row.addWidget(self.status_drop)

        self.cat_drop = AppleDropdownButton(self, align_right=True)
        self.cat_drop.add_item("全部分类", None)
        for c in CATEGORIES:
            self.cat_drop.add_item(c, c)
        self.cat_drop.current_changed.connect(self._filters_changed)
        filter_row.addWidget(self.cat_drop)
        root.addLayout(filter_row)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(6)
        self.stat_total = self._make_stat_card("涉及事项", "0")
        self.stat_done = self._make_stat_card("期内完成", "0")
        self.stat_rate = self._make_stat_card("新建完成率", "0%")
        self.stat_avg = self._make_stat_card("平均耗时", "—")
        self.stat_total[0].setToolTip("期间新建或完成的事项总数，按任务去重")
        self.stat_done[0].setToolTip("期间实际完成过的事项数，含之后重新打开的事项")
        self.stat_rate[0].setToolTip("期间新建的事项中，目前已完成的比例；仅归档不算完成")
        self.stat_avg[0].setToolTip("从新建到期间最后一次完成的平均耗时")
        for card, _ in (self.stat_total, self.stat_done, self.stat_rate, self.stat_avg):
            stats_row.addWidget(card, 1)
        root.addLayout(stats_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(5)
        self.progress.setAccessibleName("期内新建事项完成率")
        root.addWidget(self.progress)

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
        self.list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.more_btn = QPushButton("查看更多")
        self.more_btn.setObjectName("SoftBtn")
        self.more_btn.clicked.connect(self._load_more)
        self.more_btn.hide()
        self.previous_btn = QPushButton("上一页")
        self.previous_btn.setObjectName("SoftBtn")
        self.previous_btn.clicked.connect(self._load_previous)
        self.previous_btn.hide()
        navigation = QHBoxLayout()
        navigation.addWidget(self.previous_btn)
        navigation.addWidget(self.more_btn)
        self.list_layout.addLayout(navigation)
        self.scroll.setWidget(self.list_container)
        root.addWidget(self.scroll, 1)

        # 独立于心得卡片：紧凑页展开日历后仍能看到错误并重试其他周期的草稿。
        self.retry_btn = QPushButton("保存失败，已保留草稿 · 点击重试")
        self.retry_btn.setObjectName("SoftBtn")
        self.retry_btn.clicked.connect(self.notes.flush)
        root.addWidget(self.retry_btn)

        self.reflection_card = QFrame()
        self.reflection_card.setObjectName("GlassCard")
        ref_lay = QVBoxLayout(self.reflection_card)
        ref_lay.setContentsMargins(10, 8, 10, 8)
        ref_lay.setSpacing(6)

        ref_top = QHBoxLayout()
        ref_top.setSpacing(4)
        self.ref_title_lbl = QLabel("复盘心得")
        self.ref_title_lbl.setStyleSheet("font-size: 12px; font-weight: 700; background: transparent;")
        self.ref_title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.ref_saved_lbl = QLabel("")
        self.ref_saved_lbl.setObjectName("RefSavedHint")
        self.legacy_btn = QPushButton("旧版")
        self.legacy_btn.setObjectName("SoftBtn")
        self.legacy_btn.setToolTip("只读回阅旧版周、月复盘心得")
        self.legacy_btn.clicked.connect(self._show_legacy_notes)
        self.save_ref_btn = QPushButton("保存复盘")
        self.save_ref_btn.setObjectName("AccentPillBtn")
        self.save_ref_btn.clicked.connect(self._save_reflection)
        self.export_btn = QPushButton("导出 MD")
        self.export_btn.setObjectName("SoftBtn")
        self.export_btn.setToolTip("导出所有符合筛选条件的事项。每次单独选择是否附带敏感内容。")
        self.export_btn.clicked.connect(self._show_export_menu)
        self._build_export_menu()
        self.save_ref_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        if self._compact:
            for button in (self.legacy_btn, self.export_btn, self.save_ref_btn):
                button.setStyleSheet("padding: 5px 6px; font-size: 11px;")
        ref_top.addWidget(self.ref_title_lbl, 1)
        ref_top.addWidget(self.ref_saved_lbl)
        ref_top.addWidget(self.legacy_btn)
        ref_top.addWidget(self.export_btn)
        ref_top.addWidget(self.save_ref_btn)
        ref_lay.addLayout(ref_top)

        self.reflection_edit = QTextEdit()
        self.reflection_edit.setAcceptRichText(False)
        self.reflection_edit.setReadOnly(True)
        self.reflection_edit.setPlaceholderText("写下今日/本阶段复盘：完成了什么？卡点在哪？明天如何优化？")
        self.reflection_edit.setFixedHeight(58 if self._compact else 74)
        self.reflection_edit.textChanged.connect(self._draft_changed)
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
        changed = self._palette != palette
        self._palette = palette
        self.range_seg.set_palette(palette)
        self.status_drop.set_palette(palette)
        self.cat_drop.set_palette(palette)
        if self.apple_calendar:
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
            lbl.setStyleSheet(f"color: {palette.text_secondary}; font-size: 10px; background: transparent;")
        self.ref_saved_lbl.setStyleSheet(
            f"color: {palette.green}; font-size: 10.5px; font-weight: 600; background: transparent;"
        )
        self.retry_btn.setStyleSheet(f"color: {palette.red};")
        # 行内文字自带样式，切换主题时只用已加载的分页数据重绘。
        if changed and self._period is not None and not self._rows_released:
            self._reset_rows()
            for day, items in self._groups:
                self._draw_group(day, items)
            if not self._groups:
                self._show_empty()

    def _ensure_calendar(self) -> None:
        if self.apple_calendar is not None:
            return
        self._selected_date = date.today().isoformat()
        lay = QVBoxLayout(self.calendar_holder)
        lay.setContentsMargins(0, 0, 0, 0)
        self.apple_calendar = AppleCalendarWidget(compact=self._compact, parent=self.calendar_holder)
        self.apple_calendar.set_palette(self._palette)
        self.apple_calendar.date_selected.connect(self._on_calendar_date_selected)
        self.apple_calendar.month_changed.connect(self._on_calendar_month_changed)
        self._last_cal_ym = self.apple_calendar.current_year_month()
        lay.addWidget(self.apple_calendar)

    def _animate_calendar_visible(self, visible: bool) -> None:
        if self._cal_anim:
            self._cal_anim.stop()
            self._cal_anim.deleteLater()
            self._cal_anim = None
        if self._compact:
            self.reflection_card.setVisible(not visible)
        if visible:
            self._ensure_calendar()
            self.calendar_holder.show()

        def finish():
            self.calendar_holder.setFixedHeight(self.apple_calendar.ideal_height() if visible else 0)
            self.calendar_holder.setVisible(visible)

        if not self.isVisible():
            finish()
            return
        anim = QPropertyAnimation(self.calendar_holder, b"maximumHeight", self)
        anim.setDuration(220)
        anim.setStartValue(self.calendar_holder.height())
        anim.setEndValue(self.apple_calendar.ideal_height() if visible else 0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.calendar_holder.setMinimumHeight(0)
        anim.finished.connect(finish)
        self._cal_anim = anim
        anim.start()

    def _refresh_calendar_data(self, direction: int = 0) -> None:
        if self._range_index != 4:
            return
        y, m = self.apple_calendar.current_year_month()
        self._month_summary = self.db.get_month_day_summary(y, m, **self._filters())
        self.apple_calendar.set_month_summary(self._month_summary, direction=direction)
        if not self._cal_anim or self._cal_anim.state() != QPropertyAnimation.State.Running:
            self.calendar_holder.setFixedHeight(self.apple_calendar.ideal_height())

    def _on_calendar_month_changed(self, year: int, month: int) -> None:
        direction = 1 if (year, month) > self._last_cal_ym else -1
        self._last_cal_ym = (year, month)
        self._refresh_calendar_data(direction)

    def _on_calendar_date_selected(self, date_str: str) -> None:
        self._selected_date = date_str
        self._bind_period()
        # 跨月点击已由 month_changed 读取当月汇总，同月选日也无需重查。
        if self._search_timer.isActive():
            self._filters_changed()
        else:
            self._load_page(0)

    def _on_range_changed(self, idx: int) -> None:
        if self.range_seg.current_index() != idx:
            self.range_seg.set_current_index(idx, animate=False)
        if (self._range_index == 4) != (idx == 4):
            self._animate_calendar_visible(idx == 4)
        self._range_index = idx
        self.refresh()

    def refresh(self) -> None:
        self._rows_released = False
        self._bind_period()
        self._filters_changed()

    def ensure_rows(self) -> None:
        """实际显示或隐藏主窗绘制壁纸快照前，按需恢复内容。"""
        if self._rows_released:
            self.refresh()

    def release_rows(self) -> None:
        """只释放时间线，保留筛选条件、编辑器、撤销记录与跨窗口草稿。"""
        self._search_timer.stop()
        self._rows_released = True
        self._reset_rows()
        self._groups.clear()
        self._window_start = self._offset = 0
        self.more_btn.hide()
        self.previous_btn.hide()

    def _bind_period(self) -> None:
        period = period_bounds(self._range_index, self._selected_date)
        if self._period == period:
            return
        # 先保存编辑器原先绑定的键，不能用更新后的日期反推旧草稿的归属。
        self._save_current()
        self._period = period
        _, _, label, kind, key = period
        self.ref_title_lbl.setText(f"复盘心得 · {label}")
        self.ref_title_lbl.setToolTip(self.ref_title_lbl.text())
        if self._note_key == (kind, key):
            return
        text = self.notes.read((kind, key))
        self._note_key = (kind, key)
        self._set_note_text(text)
        self.ref_saved_lbl.setText("待保存" if self.notes.pending(self._note_key) else "")
        self.reflection_edit.setReadOnly(False)
        self.save_ref_btn.setEnabled(True)
        self.export_btn.setEnabled(True)

    def _filters(self) -> dict:
        return dict(search=self.search_input.text().strip(), category=self.cat_drop.current_data(),
                    status_filter=self.status_drop.current_data() or "all")

    def _filters_changed(self) -> None:
        self._search_timer.stop()
        if self._period is not None and not self._rows_released:
            self._load_page(0)
            self._refresh_calendar_data()

    def _load_previous(self) -> None:
        if self._search_timer.isActive():
            self._filters_changed()
        else:
            self._load_page(max(0, self._window_start - self.PAGE_SIZE))

    def _load_more(self) -> None:
        # 搜索停顿前点击旧的“更多”时，不把新结果拼到旧列表后面。
        if self._search_timer.isActive():
            self._filters_changed()
        else:
            self._load_page(self._offset)

    def _load_page(self, offset: int) -> None:
        if self._rows_released:
            return
        d_from, d_to = self._period[:2]
        data = self.db.get_review_data(date_from=d_from, date_to=d_to, limit=self.PAGE_SIZE,
                                       offset=offset, **self._filters())
        stats = data["stats"]
        self.stat_total[1].setText(str(stats["total"]))
        self.stat_done[1].setText(str(stats["done_count"]))
        self.stat_rate[1].setText(f"{stats['completion_rate']:g}%")
        self.stat_avg[1].setText(stats["avg_duration_text"])
        self.progress.setValue(round(stats["completion_rate"]))
        created = stats["created_count"]
        self.stat_total[0].setToolTip(f"期间新建或完成的事项共 {stats['total']} 项（去重），其中新建 {created} 项")
        self.progress.setToolTip(f"期间新建 {created} 项，当前完成率 {stats['completion_rate']:g}%")

        # 前几页仍可连续阅读；达到上限后改为翻页，而非无限追加常驻控件。
        if not offset or self._window_start or offset >= self.MAX_PAGES * self.PAGE_SIZE:
            self.scroll.verticalScrollBar().setValue(0)
            self._reset_rows()
            self._groups.clear()
            self._window_start = offset
        self._offset = offset
        for day, items in data["by_day"]:
            # 同一天可能跨越页边界，仅更新原日期头的数量，而不重建上一页。
            if self._groups and self._groups[-1][0] == day:
                previous = self._groups[-1][1]
                previous.extend(items)
                self._draw_group(day, items, previous_count=len(previous) - len(items))
            else:
                self._groups.append((day, list(items)))
                self._draw_group(day, items)
            self._offset += len(items)
        if not self._groups:
            self._show_empty()
        self.previous_btn.setVisible(bool(self._window_start))
        action = "下一页" if self._window_start or self._offset >= self.MAX_PAGES * self.PAGE_SIZE else "查看更多"
        self.more_btn.setText(f"{action}（{self._offset} / {stats['total']}）")
        self.more_btn.setVisible(offset < self._offset < stats["total"])

    def _reset_rows(self) -> None:
        self._day_header = None
        # 末尾始终保留分页按钮。
        while self.list_layout.count() > 1:
            w = self.list_layout.takeAt(0).widget()
            w.hide()
            w.setParent(None)
            w.deleteLater()

    def _show_empty(self) -> None:
        empty = QLabel("该时间段暂无符合条件的待办或归档记录")
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.setStyleSheet(
            f"color: {self._palette.text_tertiary}; font-size: 12.5px; padding: 32px 0; background: transparent;"
        )
        self.list_layout.insertWidget(0, empty)

    def _draw_group(self, day: str, items: list[TodoItem], previous_count: int = 0) -> None:
        if not previous_count:
            self._day_header = QLabel()
            self._day_header.setStyleSheet(
                f"color: {self._palette.text_secondary}; font-size: 11px; font-weight: 700; "
                "padding: 4px 4px 1px 4px; background: transparent;"
            )
            self.list_layout.insertWidget(self.list_layout.count() - 1, self._day_header)
        today = date.today()
        suffix = {today.isoformat(): " · 今天", (today - timedelta(days=1)).isoformat(): " · 昨天"}
        self._day_header.setText(f"{day}{suffix.get(day, '')}  ({previous_count + len(items)})")
        for item in items:
            row = TodoRowWidget(item, self._palette, compact=True, parent=self.list_container)
            if hasattr(self.service, "bind_row"):
                self.service.bind_row(row)
            row.toggle_requested.connect(self.service.toggle)
            row.inline_renamed.connect(lambda key, text: self.service.update(key, title=text))
            row.edit_requested.connect(self.edit_todo_requested.emit)
            row.archive_requested.connect(self.service.archive)
            row.restore_requested.connect(self.service.restore)
            row.delete_requested.connect(self.service.delete)
            row.priority_changed.connect(lambda key, value: self.service.update(key, priority=value))
            row.category_changed.connect(lambda key, value: self.service.update(key, category=value))
            self.list_layout.insertWidget(self.list_layout.count() - 1, row)

    def _set_note_text(self, text: str) -> None:
        # 切换周期时即使两篇内容相同也要重置撤销历史，防止从上一个周期撤销出旧文。
        with QSignalBlocker(self.reflection_edit):
            self.reflection_edit.setPlainText(text)

    def _draft_changed(self) -> None:
        if self._note_key is not None:
            self.notes.edit(self._note_key, self.reflection_edit.toPlainText())

    def _on_note_edited(self, key: NoteKey, text: str) -> None:
        if key == self._note_key:
            if self.reflection_edit.toPlainText() != text:
                self._set_note_text(text)
            self.ref_saved_lbl.setText("待保存")

    def _on_note_saved(self, key: NoteKey, text: str) -> None:
        self._update_save_error()
        if key == self._note_key:
            self.ref_saved_lbl.setText("已保存")
        # 日心得不受任务筛选影响。直接更新已展开日历上的笔记点，不重查列表或整月。
        if self._range_index == 4 and key[0] == "day":
            y, m = self.apple_calendar.current_year_month()
            if key[1].startswith(f"{y:04d}-{m:02d}-"):
                info = self._month_summary.setdefault(key[1], {"total": 0, "finished": 0})
                info["has_note"] = bool(text.strip())
                if not info["has_note"] and not info["total"]:
                    del self._month_summary[key[1]]
                self.apple_calendar.set_month_summary(self._month_summary)

    def _update_save_error(self) -> None:
        errors = self.notes.errors()
        self.retry_btn.setVisible(bool(errors))
        self.retry_btn.setToolTip("\n".join(f"{kind}/{key}：{msg}" for (kind, key), msg in errors.items()))
        if self._note_key in errors:
            self.ref_saved_lbl.setText("保存失败")

    def _save_current(self) -> bool:
        return self._note_key is None or self.notes.save(self._note_key)

    def _save_reflection(self) -> None:
        if self._save_current():
            self.ref_saved_lbl.setText("已保存")

    def closeEvent(self, event) -> None:
        self.cancel_export(wait=False)
        if not self._save_current():
            event.ignore()
            return
        self.release_rows()
        super().closeEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.ensure_rows()

    def hideEvent(self, event) -> None:
        self.cancel_export(wait=False)
        self._search_timer.stop()
        self._save_current()
        # 壁纸是隐藏主窗的 render() 快照，后续还会重新取图。只为当前可见页保留一屏。
        owner = self.window()
        wants_mirror = getattr(owner, "_want_mirror", None)
        if self._compact and wants_mirror and wants_mirror() and self.isVisibleTo(owner):
            if self._offset - self._window_start > self.PAGE_SIZE:
                self._load_page(0)
        else:
            self.release_rows()
        super().hideEvent(event)

    def _show_legacy_notes(self) -> None:
        # 周、月旧键均存于 day 命名空间，只读展示，不做推测迁移。
        entries = self.db.legacy_notes()
        dialog = QDialog(self)
        dialog.setWindowTitle("旧版周 / 月复盘 · 只读")
        dialog.resize(420, 320)
        lay = QVBoxLayout(dialog)
        selector = QComboBox()
        viewer = QTextEdit()
        viewer.setReadOnly(True)
        for key, text in entries:
            selector.addItem(f"{'周' if key.startswith('week-') else '月'}复盘 · {key}", text)
        if entries:
            selector.currentIndexChanged.connect(lambda: viewer.setPlainText(selector.currentData()))
            viewer.setPlainText(selector.currentData())
            lay.addWidget(selector)
        else:
            viewer.setPlaceholderText("暂无旧版周、月复盘心得")
        lay.addWidget(viewer)
        dialog.exec()
        dialog.deleteLater()

    def _build_export_menu(self) -> None:
        self.export_menu = QMenu(self)
        action = QWidgetAction(self.export_menu)
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setSpacing(6)
        layout.addWidget(QLabel("默认导出标题、分类、优先级、状态及按日统计。\n仅本次额外包含："))
        self.export_checks = {}
        for name, label in (
            ("include_reflection", "个人复盘心得（整个周期，不受筛选限制）"),
            ("include_notes", "任务备注"),
            ("include_times", "具体时间和耗时（含导出时间）"),
            ("include_search", "搜索词原文"),
        ):
            check = QCheckBox(label)
            self.export_checks[name] = check
            layout.addWidget(check)
        self.export_confirm_btn = QPushButton("选择保存位置…")
        self.export_confirm_btn.setObjectName("AccentPillBtn")
        self.export_confirm_btn.clicked.connect(self._confirm_export)
        layout.addWidget(self.export_confirm_btn)
        action.setDefaultWidget(box)
        self.export_menu.addAction(action)
        self.export_menu.aboutToHide.connect(self._reset_export_checks)

    def _reset_export_checks(self) -> None:
        for check in self.export_checks.values():
            check.setChecked(False)

    def _show_export_menu(self) -> None:
        if self.export_in_progress():
            self.cancel_export(wait=False)
            return
        self._reset_export_checks()
        self.export_checks["include_search"].setEnabled(bool(self.search_input.text().strip()))
        self.export_menu.popup(self.export_btn.mapToGlobal(self.export_btn.rect().bottomLeft()))

    def _confirm_export(self) -> None:
        options = {name: check.isChecked() for name, check in self.export_checks.items()}
        self.export_menu.close()
        self._export_markdown(**options)

    def export_in_progress(self) -> bool:
        return self._export_token is not None

    def cancel_export(self, *, wait: bool = True) -> None:
        """主窗退出/恢复备份前默认等待清理。普通隐藏和按钮取消不阻塞界面。"""
        self.export_menu.close()
        job = self._export_job
        if job is not None:
            job.cancel()
            if not wait and job.running():
                self.export_btn.setText("取消中…")
                self.export_btn.setEnabled(False)
                return
        if self.export_in_progress():
            self._reset_export()

    def _reset_export(self) -> None:
        self._export_timer.stop()
        job = self._export_job
        self._export_job = self._export_token = None
        self._export_owners.pop(id(self.db), None)
        self.export_btn.setText("导出 MD")
        self.export_btn.setEnabled(self._period is not None)
        if job is not None:
            self.destroyed.disconnect(job.discard)
            job.discard()

    def _finish_export(self) -> None:
        job = self._export_job
        if job is None or job.running():
            return
        try:
            try:
                if job.publish():
                    self.ref_saved_lbl.setText("已导出")
            finally:
                self._reset_export()
        except Exception as exc:
            from ..diagnostics import report
            report('export', exc)
            QMessageBox.warning(self, "导出失败", f"未能导出复盘报告。\n{exc}")

    def _export_markdown(
        self, *, include_reflection: bool = False, include_notes: bool = False,
        include_times: bool = False, include_search: bool = False,
    ) -> None:
        if self._period is None or self.export_in_progress():
            return
        if id(self.db) in self._export_owners:
            self.ref_saved_lbl.setText("另一窗口导出中")
            return
        if include_reflection is True and not self._save_current():
            return
        # 在文件对话框的嵌套事件循环之前固定周期和筛选。关闭、取消后即使选到路径也不能写。
        token = self._export_token = object()
        self._export_owners[id(self.db)] = self
        d_from, d_to, label, kind, key = self._period
        options = dict(date_from=d_from, date_to=d_to, range_label=label, reflection_type=kind,
                       reflection_key=key, include_reflection=include_reflection, include_notes=include_notes,
                       include_times=include_times, include_search=include_search, **self._filters())
        try:
            path, _ = QFileDialog.getSaveFileName(
                self, "导出复盘报告 (Markdown)", f"待办复盘_{date.today():%Y%m%d}.md", "Markdown 文件 (*.md)"
            )
            if not path or token is not self._export_token:
                return
            target = Path(path)
            if not target.suffix:
                target = target.with_suffix(".md")
                if target.exists() and QMessageBox.question(
                    self, "确认覆盖", f"{target.name} 已存在，是否覆盖？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
                ) != QMessageBox.StandardButton.Yes:
                    return
            if token is not self._export_token:
                return
            database = Path(self.db.db_path)
            job = self._export_job = ReviewExport(database, target)
            self.destroyed.connect(job.discard)
            if database == Path(":memory:"):
                job.stage((self.db.export_review_markdown(**options),))
                self._finish_export()
            else:
                self.export_btn.setText("取消导出")
                job.start(options)
                self._export_timer.start()
        except Exception as exc:
            if token is self._export_token:
                self._reset_export()
                QMessageBox.warning(self, "导出失败", f"未能导出复盘报告。\n{exc}")
        finally:
            if token is self._export_token and self._export_job is None:
                self._reset_export()


class ReviewWindow(FramelessGlassWindow):
    """独立复盘窗口，关闭后可由主窗口再次打开。"""

    def __init__(
        self,
        db: TodoDatabase,
        palette: ThemePalette,
        corner_radius: int = 20,
        parent: Optional[QWidget] = None,
        *,
        service: TaskService,
        notes: NoteSession,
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
        self.close_btn.clicked.connect(self.close)
        header.addLayout(title_col, 1)
        header.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        self.content = ReviewContentWidget(db, palette, compact=False, parent=self, service=service, notes=notes)
        root.addWidget(self.content, 1)
        self.apply_theme(palette, corner_radius)

    def closeEvent(self, event) -> None:
        self.content.cancel_export(wait=False)
        if not self.content._save_current():
            event.ignore()
            return
        self.content.release_rows()
        super().closeEvent(event)

    def apply_theme(self, palette: ThemePalette, corner_radius: int = 20) -> None:
        self.set_glass_style(palette, 0.95, corner_radius)
        self.setStyleSheet(build_stylesheet(palette))
        self.close_btn.set_palette(palette)
        for lbl in self.findChildren(QLabel, "SubSubtitle"):
            lbl.setStyleSheet(f"color: {palette.text_tertiary}; font-size: 11px; background: transparent;")
        self.content.apply_theme(palette)
