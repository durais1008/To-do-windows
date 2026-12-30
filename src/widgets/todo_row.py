"""Todo item card widget (with animated check, smooth hover actions, inline edit) and edit dialog."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QFont
from PyQt6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..models import CATEGORIES, PRIORITY_LABELS, TodoItem
from ..theme import ThemePalette, build_stylesheet
from .custom_controls import (
    AppleCheckButton,
    AppleDropdownButton,
    FramelessGlassWindow,
    WindowsCaptionButton,
)

PRIORITY_DOTS = {
    0: "#8E8E93",
    1: "#FF9500",
    2: "#FF3B30",
}


class EditTodoDialog(FramelessGlassWindow):
    """Apple-style sheet dialog to edit todo text, memo, category, and priority."""

    saved = pyqtSignal(int, str, str, str, int)

    def __init__(self, item: TodoItem, palette: ThemePalette, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._item = item
        self._resizable = False
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Dialog
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setFixedSize(376, 346)
        self.set_glass_style(palette, 0.96, 18)
        self.setStyleSheet(build_stylesheet(palette))

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        header = QHBoxLayout()
        title_lbl = QLabel("编辑待办详情")
        title_lbl.setStyleSheet("font-size: 14.5px; font-weight: 700; background: transparent;")
        close_btn = WindowsCaptionButton("close", self)
        close_btn.set_palette(palette)
        close_btn.setToolTip("关闭")
        close_btn.clicked.connect(self.close)
        header.addWidget(title_lbl)
        header.addStretch()
        header.addWidget(close_btn)
        root.addLayout(header)

        self.title_input = QLineEdit(item.title)
        self.title_input.setPlaceholderText("待办内容...")
        root.addWidget(self.title_input)

        row_meta = QHBoxLayout()
        row_meta.setSpacing(8)

        cat_lbl = QLabel("分类")
        cat_lbl.setStyleSheet(f"color: {palette.text_secondary}; font-size: 12px; background: transparent;")
        self.cat_drop = AppleDropdownButton(self)
        self.cat_drop.set_palette(palette)
        cats = list(CATEGORIES)
        if item.category not in cats:
            cats.append(item.category)
        for c in cats:
            self.cat_drop.add_item(c, c)
        self.cat_drop.set_current_text(item.category)

        prio_lbl = QLabel("优先级")
        prio_lbl.setStyleSheet(f"color: {palette.text_secondary}; font-size: 12px; background: transparent;")
        self.prio_drop = AppleDropdownButton(self)
        self.prio_drop.set_palette(palette)
        for k, v in PRIORITY_LABELS.items():
            self.prio_drop.add_item(v, k, dot_color=PRIORITY_DOTS[k])
        p_idx = self.prio_drop.find_data(item.priority)
        if p_idx >= 0:
            self.prio_drop.set_current_index(p_idx)

        row_meta.addWidget(cat_lbl)
        row_meta.addWidget(self.cat_drop, 1)
        row_meta.addWidget(prio_lbl)
        row_meta.addWidget(self.prio_drop, 1)
        root.addLayout(row_meta)

        note_lbl = QLabel("备注 / 补充说明")
        note_lbl.setStyleSheet(f"color: {palette.text_secondary}; font-size: 12px; background: transparent;")
        root.addWidget(note_lbl)

        self.note_edit = QTextEdit()
        self.note_edit.setPlainText(item.note)
        self.note_edit.setPlaceholderText("可记录背景细节、链接或完成后的复盘要点...")
        self.note_edit.setFixedHeight(88)
        root.addWidget(self.note_edit)

        ts_parts = [f"创建: {item.created_at}"]
        if item.completed_at:
            ts_parts.append(f"完成: {item.completed_at}")
        if item.archived_at:
            ts_parts.append(f"归档: {item.archived_at}")
        ts_label = QLabel("  ·  ".join(ts_parts))
        ts_label.setWordWrap(True)
        ts_label.setStyleSheet(f"color: {palette.text_tertiary}; font-size: 10.5px; background: transparent;")
        root.addWidget(ts_label)

        btn_row = QHBoxLayout()
        self.status_lbl = QLabel('')
        self.status_lbl.setStyleSheet(f'color:{palette.text_secondary};font-size:11px;')
        btn_row.addWidget(self.status_lbl)
        btn_row.addStretch()
        cancel_btn = QPushButton('放弃草稿')
        cancel_btn.setObjectName('SoftBtn')
        cancel_btn.clicked.connect(self._discard)
        save_btn = QPushButton("保存修改")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        root.addLayout(btn_row)

    def bind_service(self, service):
        self._service = service
        self._base, changes = service.drafts.restore_fields('detail', self._item)
        # 恢复时，未改动的字段显示最新值。仅保留草稿字段的原始比较基准。
        from dataclasses import replace
        self._base = replace(self._item, **{k: getattr(self._base, k) for k in changes})
        self.title_input.setText(changes.get('title', self._item.title))
        self.note_edit.setPlainText(changes.get('note', self._item.note))
        self.cat_drop.set_current_text(changes.get('category', self._item.category))
        self.prio_drop.set_current_index(self.prio_drop.find_data(changes.get('priority', self._item.priority)))
        self._resolved = False
        for signal in (self.title_input.textChanged, self.note_edit.textChanged,
                       self.cat_drop.current_changed, self.prio_drop.current_changed):
            signal.connect(self._stage)
        self.status_lbl.setText('已找回草稿' if changes else '关闭保留草稿')

    def fields(self):
        return dict(title=self.title_input.text(), note=self.note_edit.toPlainText(),
                    category=self.cat_drop.current_text(), priority=int(self.prio_drop.current_data()))

    def _stage(self, *_):
        if not self._resolved:
            self._service.drafts.save_fields('detail', self._base, self.fields())
            self.status_lbl.setText('关闭保留草稿')

    def _discard(self):
        if hasattr(self, '_service') and not self._service.drafts.clear('detail:' + self._item.uid):
            return
        self._resolved = True
        self.close()

    def closeEvent(self, event):
        if hasattr(self, '_service') and not self._resolved and not self._service.drafts.flush():
            self.status_lbl.setText('草稿写入失败，请重试')
            event.ignore()
            return
        super().closeEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def _on_save(self) -> None:
        new_title = self.title_input.text().strip()
        if not new_title:
            self.status_lbl.setText('请填写标题')
            self.title_input.setFocus()
            return
        self.saved.emit(
            self._item.id,
            new_title,
            self.note_edit.toPlainText().strip(),
            self.cat_drop.current_text(),
            int(self.prio_drop.current_data()),
        )


class TodoRowWidget(QFrame):
    """Single Apple-style todo card with animated check, inline edit, auto-timestamps, and fading actions."""

    toggle_requested = pyqtSignal(int)
    edit_requested = pyqtSignal(int)
    inline_renamed = pyqtSignal(int, str)
    archive_requested = pyqtSignal(int)
    restore_requested = pyqtSignal(int)
    delete_requested = pyqtSignal(int)
    priority_changed = pyqtSignal(int, int)
    category_changed = pyqtSignal(int, str)

    def __init__(
        self,
        item: TodoItem,
        palette: ThemePalette,
        compact: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.item = item
        self._palette = palette
        self._compact = compact
        self._editing_inline = False

        self.setObjectName("TodoCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

        self._build_ui()

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(0)
        return hint

    def _build_ui(self) -> None:
        p = self._palette
        is_done = self.item.is_completed

        root = QHBoxLayout(self)
        root.setContentsMargins(11, 9 if not self._compact else 7, 10, 9 if not self._compact else 7)
        root.setSpacing(10)

        self.check_btn = AppleCheckButton(checked=is_done, priority=self.item.priority, parent=self)
        self.check_btn.set_state(is_done, self.item.priority, p, animate=False)
        self.check_btn.clicked.connect(self._on_check_clicked)
        if self.item.status == "archived":
            self.check_btn.setToolTip("点击可恢复为待办")
        else:
            self.check_btn.setToolTip("标记完成 / 取消完成")
        root.addWidget(self.check_btn, 0, Qt.AlignmentFlag.AlignTop)

        center = QVBoxLayout()
        center.setContentsMargins(0, 0, 0, 0)
        center.setSpacing(3)

        self.title_label = QLabel(self.item.title)
        self.title_label.setWordWrap(True)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        font = QFont()
        font.setPointSizeF(9.8)
        font.setWeight(500 if not is_done else 400)
        font.setStrikeOut(is_done)
        self.title_label.setFont(font)
        self.title_label.setStyleSheet(
            f"color: {p.text_completed if is_done else p.text_primary}; background: transparent;"
        )
        self.title_label.setToolTip("双击可快速编辑文字")
        center.addWidget(self.title_label)

        self.inline_edit = QLineEdit(self.item.title)
        self.inline_edit.setVisible(False)
        self.inline_edit.setFixedHeight(28)
        self.inline_edit.returnPressed.connect(self._commit_inline_edit)
        self.inline_edit.editingFinished.connect(self._finish_inline_edit)
        center.addWidget(self.inline_edit)

        if self.item.note:
            note_preview = self.item.note.replace("\n", " ")
            if len(note_preview) > 64:
                note_preview = note_preview[:63] + "…"
            note_lbl = QLabel(note_preview)
            note_lbl.setWordWrap(True)
            note_lbl.setStyleSheet(f"color: {p.text_secondary}; font-size: 11px; background: transparent;")
            note_lbl.setToolTip(self.item.note)
            center.addWidget(note_lbl)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 1, 0, 0)
        meta_row.setSpacing(6)

        if self.item.category and self.item.category != "默认":
            cat_badge = QLabel(self.item.category)
            cat_badge.setStyleSheet(
                f"background: {p.accent_soft}; color: {p.accent}; "
                "border-radius: 5px; padding: 1px 6px; font-size: 10px; font-weight: 600;"
            )
            meta_row.addWidget(cat_badge)

        if self.item.priority > 0:
            prio_color = p.red if self.item.priority == 2 else p.orange
            prio_badge = QLabel(PRIORITY_LABELS[self.item.priority])
            prio_badge.setStyleSheet(
                f"color: {prio_color}; background: transparent; font-size: 10px; font-weight: 600;"
            )
            meta_row.addWidget(prio_badge)

        time_parts = [f"记录 {self.item.created_short()}"]
        if self.item.completed_at:
            dur = self.item.duration_text()
            done_str = f"完成 {self.item.completed_short()}"
            if dur:
                done_str += f" ({dur})"
            time_parts.append(done_str)
        if self.item.status == "archived" and self.item.archived_at:
            time_parts.append(f"已归档 {self.item.archived_short()}")

        time_lbl = QLabel(" · ".join(time_parts))
        time_lbl.setStyleSheet(f"color: {p.text_tertiary}; font-size: 10.5px; background: transparent;")
        time_lbl.setToolTip(
            f"创建时间: {self.item.created_at}"
            + (f"\n完成时间: {self.item.completed_at}" if self.item.completed_at else "")
            + (f"\n归档时间: {self.item.archived_at}" if self.item.archived_at else "")
        )
        time_lbl.setWordWrap(True)
        time_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        meta_row.addWidget(time_lbl, 1)
        center.addLayout(meta_row)

        root.addLayout(center, 1)

        # Smoothly fading hover action bar
        self.action_bar = QWidget(self)
        self.action_bar.setStyleSheet("background: transparent;")
        actions = QHBoxLayout(self.action_bar)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(2)

        self.edit_btn = QPushButton("✎")
        self.edit_btn.setObjectName("IconBtn")
        self.edit_btn.setFixedSize(24, 24)
        self.edit_btn.setToolTip("编辑详情 / 添加备注")
        self.edit_btn.clicked.connect(lambda: self.edit_requested.emit(self.item.id))
        actions.addWidget(self.edit_btn)

        if self.item.status == "archived":
            self.arch_btn = QPushButton("↩")
            self.arch_btn.setObjectName("IconBtn")
            self.arch_btn.setFixedSize(24, 24)
            self.arch_btn.setToolTip("从归档恢复为待办")
            self.arch_btn.clicked.connect(lambda: self.restore_requested.emit(self.item.id))
        else:
            self.arch_btn = QPushButton("▤")
            self.arch_btn.setObjectName("IconBtn")
            self.arch_btn.setFixedSize(24, 24)
            self.arch_btn.setToolTip("归档到数据库")
            self.arch_btn.clicked.connect(lambda: self.archive_requested.emit(self.item.id))
        actions.addWidget(self.arch_btn)

        self.del_btn = QPushButton("✕")
        self.del_btn.setObjectName("IconBtn")
        self.del_btn.setFixedSize(24, 24)
        self.del_btn.setToolTip("删除")
        self.del_btn.clicked.connect(lambda: self.delete_requested.emit(self.item.id))
        actions.addWidget(self.del_btn)

        self._action_opacity = QGraphicsOpacityEffect(self.action_bar)
        self._action_opacity.setOpacity(0.0)
        self.action_bar.setGraphicsEffect(self._action_opacity)
        self.action_bar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._action_anim = QPropertyAnimation(self._action_opacity, b"opacity", self)
        self._action_anim.setDuration(150)
        self._action_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        root.addWidget(self.action_bar, 0)

    def bind_service(self, service):
        self._service = service
        self.inline_edit.textChanged.connect(self._stage_inline)
        self.inline_edit.installEventFilter(self)
        self._draft_key = 'inline:' + self.item.uid
        if service.drafts.read(self._draft_key):
            self.title_label.setToolTip('有未提交的标题草稿，双击继续编辑')

    def _stage_inline(self, text):
        if self._editing_inline and hasattr(self, '_service'):
            self._service.drafts.save_fields('inline', self._inline_base, {'title': text})

    def eventFilter(self, obj, event):
        if (obj is self.inline_edit and event.type() == event.Type.KeyPress
                and event.key() == Qt.Key.Key_Escape):
            if self._service.drafts.clear(self._draft_key):
                self._end_edit()
            return True
        return super().eventFilter(obj, event)

    def _on_check_clicked(self) -> None:
        # 只由写入后的行状态决定是否打勾，写入失败时保留原画面。
        self.toggle_requested.emit(self.item.id)

    def _fade_actions(self, target: float) -> None:
        self._action_anim.stop()
        self._action_anim.setStartValue(self._action_opacity.opacity())
        self._action_anim.setEndValue(target)
        self._action_anim.start()
        self.action_bar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, target < 0.5)

    def enterEvent(self, event) -> None:
        if not self._editing_inline:
            self._fade_actions(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._fade_actions(0.0)
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._start_inline_edit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _start_inline_edit(self) -> None:
        if self._editing_inline:
            return
        self._inline_base, pending = (self._service.drafts.restore_fields('inline', self.item)
                                      if hasattr(self, '_service') else (self.item, {}))
        self.title_label.hide()
        self._fade_actions(0.0)
        self.inline_edit.setText(pending.get('title', self.item.title))
        self._editing_inline = True
        self.inline_edit.show()
        self.inline_edit.setFocus()
        self.inline_edit.selectAll()

    def _end_edit(self):
        self._editing_inline = False
        self.inline_edit.hide()
        self.title_label.show()

    def _commit_inline_edit(self) -> None:
        if not self._editing_inline or getattr(self, '_committing', False):
            return
        text = self.inline_edit.text().strip()
        if not text:
            self.inline_edit.setPlaceholderText('标题不能为空，Esc 放弃')
            return
        if not hasattr(self, '_service'):
            self._end_edit()
            if text != self.item.title:
                self.inline_renamed.emit(self.item.id, text)
            return
        self._committing = True
        try:
            if text == self.item.title:
                if self._service.drafts.clear(self._draft_key):
                    self._end_edit()
                return
            if self._service.update(self.item.id, title=text, base=self._inline_base, draft_key=self._draft_key):
                self._end_edit()
            else:
                self.inline_edit.setToolTip('未提交。回车重试，Esc 放弃草稿')
        finally:
            self._committing = False

    def _finish_inline_edit(self) -> None:
        if self._editing_inline and not getattr(self, '_committing', False):
            if self.isVisible() and self.inline_edit.isVisible() and not self.inline_edit.hasFocus():
                self._commit_inline_edit()

    def _show_context_menu(self, pos) -> None:
        menu = QMenu(self)
        act_edit = menu.addAction("编辑内容与备注...")
        act_edit.triggered.connect(lambda: self.edit_requested.emit(self.item.id))

        if self.item.status != "archived":
            act_toggle = menu.addAction("取消完成" if self.item.status == "completed" else "标记为已完成")
            act_toggle.triggered.connect(lambda: self.toggle_requested.emit(self.item.id))
            act_arch = menu.addAction("立即归档到数据库")
            act_arch.triggered.connect(lambda: self.archive_requested.emit(self.item.id))
        else:
            act_restore = menu.addAction("恢复为进行中待办")
            act_restore.triggered.connect(lambda: self.restore_requested.emit(self.item.id))

        menu.addSeparator()
        prio_menu = menu.addMenu("设置优先级")
        for k, label in PRIORITY_LABELS.items():
            a = QAction(f"{'✓ ' if self.item.priority == k else '   '}{label}", prio_menu)
            a.triggered.connect(lambda checked=False, pv=k: self.priority_changed.emit(self.item.id, pv))
            prio_menu.addAction(a)

        cat_menu = menu.addMenu("修改分类")
        for cat in CATEGORIES:
            a = QAction(f"{'✓ ' if self.item.category == cat else '   '}{cat}", cat_menu)
            a.triggered.connect(lambda checked=False, cv=cat: self.category_changed.emit(self.item.id, cv))
            cat_menu.addAction(a)

        menu.addSeparator()
        act_del = menu.addAction("删除该事项")
        act_del.triggered.connect(lambda: self.delete_requested.emit(self.item.id))

        menu.exec(self.mapToGlobal(pos))
        menu.deleteLater()
