"""待办行与详情编辑弹窗。

行是自绘的（``RowCard`` + ``RowActionBar``），不再依赖逐行 ``QGraphicsOpacityEffect``：
- hover 底色、新增闪现、操作条滑入都由一个 float 进度驱动，逐帧插值；
- 少了每行一个离屏合成层，滚动长列表时更稳；
- 图标全部矢量绘制，换主题不需要准备两套图片。
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from PyQt6.QtCore import QEvent, QPropertyAnimation, QPointF, QRectF, Qt, pyqtProperty, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (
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

from ..models import CATEGORIES, PRIORITY_LABELS, TodoItem, parse_dt
from ..theme import ThemePalette, build_stylesheet, display_font
from ..ui import colors, motion
from ..ui.tokens import METRIC, RADIUS, SPACE, TYPO, px
from .custom_controls import (
    AppleCheckButton,
    AppleDropdownButton,
    FramelessGlassWindow,
    WindowsCaptionButton,
)
from .glass_menu import glass_menu
from .icons import render_icon

PRIORITY_DOTS = {
    0: "#8E8E93",
    1: "#FF9500",
    2: "#FF3B30",
}

# 标题字重：普通与 Win 常规字重一致，重要/紧急加粗（微软雅黑 UI 没有 600 档，600 会渲染成常规）。
TITLE_WEIGHTS = {0: 500, 1: 700, 2: 700}
# 徽标文字：浅色主题用同色系的深一档保证对比度，深色主题用系统亮色。
PRIORITY_INK = {
    "light": {1: "#B45309", 2: "#C81E1E"},
    "dark": {1: "#FF9F0A", 2: "#FF453A"},
}
# 达到一分钟才值得展示"用时"；秒级的 0 秒/45 秒只是噪音。
MIN_DURATION_DISPLAY_SEC = 60
# 一级列表里距今超过这么多天的进行中任务，改为显示记录日期。
RELATIVE_DAYS_LIMIT = 7


def rgba_str(color: str, alpha: int) -> str:
    c = QColor(color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha / 255:.3f})"


def meta_time_text(item: TodoItem, today: Optional[date] = None) -> str:
    """一级列表只保留有判断价值的时间。

    - 已完成：完成时刻 + 用时（不足一分钟不显示）；
    - 仅归档：归档时刻；
    - 进行中：只在"不是今天新建"时提示——昨天/几天前记录、或具体的记录日期。
      当天新建的任务不显示时间，"记录 15:40" 不提供任何决策信息。
    完整时间戳仍保留在悬停提示和详情弹窗里。
    """
    today = today or date.today()
    if item.completed_at:
        text = f"完成 {item.completed_short()}"
        seconds = item.duration_seconds()
        if seconds is not None and seconds >= MIN_DURATION_DISPLAY_SEC:
            text += f" · 用时 {item.duration_text()}"
        return text
    if item.status == "archived" and item.archived_at:
        return f"归档 {item.archived_short()}"
    created = parse_dt(item.created_at)
    if not created:
        return ""
    days = (today - created.date()).days
    if days <= 0:
        return ""
    if days == 1:
        return "昨天记录"
    if days < RELATIVE_DAYS_LIMIT:
        return f"{days} 天前记录"
    return f"记录于 {item.created_short()}"

# 每个操作按钮 24×24 的可点区域（保持原来 74px 的总宽，不挤占标题），
# 里面放 15px 的线性图标，比旧的手绘 8px 线条大近一倍。
ACTION_ICON_SIZE = 24
ACTION_ICON_GAP = 1
ACTION_GLYPH_SIZE = 15
# 状态变化的闪现时长：比常规动效长一些，因为它要跨越一次布局重排。
FLASH_MS = 460


class RowActionBar(QWidget):
    """行内操作条：三个线性图标（编辑 / 归档或恢复 / 删除），整体按进度淡入。

    图标用 SVG 路径渲染，换主题只需改颜色；自绘而不是叠三个 QPushButton，
    是为了让"出现/隐藏"只改一个进度值，不给每行挂 QGraphicsOpacityEffect，
    也不触发布局重算。
    """

    triggered = pyqtSignal(str)

    def __init__(self, palette: ThemePalette, archived: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._palette = palette
        self._archived = archived
        self._progress = 0.0
        self._hover_index = -1
        self._pressed_index = -1
        count = 3
        self.setFixedSize(
            count * ACTION_ICON_SIZE + (count - 1) * ACTION_ICON_GAP,
            ACTION_ICON_SIZE,
        )
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._anim = QPropertyAnimation(self, b"progress", self)
        self._anim.setDuration(motion.ms(motion.STANDARD))
        self._anim.setEasingCurve(motion.CURVE)

    # ---- 进度属性：0 隐藏，1 完全出现 -------------------------------------
    def _get_progress(self) -> float:
        return self._progress

    def _set_progress(self, value: float) -> None:
        self._progress = value
        self.update()

    progress = pyqtProperty(float, fget=_get_progress, fset=_set_progress)

    def reveal(self, show: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._progress)
        self._anim.setEndValue(1.0 if show else 0.0)
        self._anim.start()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not show)
        if not show:
            self._hover_index = self._pressed_index = -1

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def set_archived(self, archived: bool) -> None:
        self._archived = archived
        self.update()

    def _kinds(self) -> tuple[str, ...]:
        return ("edit", "restore" if self._archived else "archive", "delete")

    def _tips(self) -> dict[str, str]:
        if self._archived:
            return {"edit": "编辑内容与备注", "restore": "恢复为进行中待办", "delete": "移至回收站"}
        return {"edit": "编辑内容与备注", "archive": "归档到数据库", "delete": "移至回收站"}

    def _cell(self, idx: int) -> QRectF:
        return QRectF(idx * (ACTION_ICON_SIZE + ACTION_ICON_GAP), 0, ACTION_ICON_SIZE, ACTION_ICON_SIZE)

    def _index_at(self, pos: QPointF) -> int:
        for idx in range(len(self._kinds())):
            cell = self._cell(idx)
            if cell.left() <= pos.x() < cell.right() and cell.top() <= pos.y() < cell.bottom():
                return idx
        return -1

    def mouseMoveEvent(self, event) -> None:
        idx = self._index_at(event.position())
        if idx != self._hover_index:
            self._hover_index = idx
            self.setCursor(
                Qt.CursorShape.PointingHandCursor if idx >= 0 else Qt.CursorShape.ArrowCursor
            )
            kinds = self._kinds()
            self.setToolTip(self._tips().get(kinds[idx], "") if idx >= 0 else "")
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_index != -1 or self._pressed_index != -1:
            self._hover_index = self._pressed_index = -1
            self.setToolTip("")
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed_index = -1
            idx = self._index_at(event.position())
            if idx >= 0 and not self.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents):
                self._pressed_index = idx
                self.update()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._pressed_index >= 0:
            idx = self._pressed_index
            self._pressed_index = -1
            self.update()
            event.accept()
            if idx == self._index_at(event.position()):
                self.triggered.emit(self._kinds()[idx])
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        if self._progress <= 0.01:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p = self._palette
        painter.setOpacity(self._progress)
        dpr = self.devicePixelRatioF()
        for idx, kind in enumerate(self._kinds()):
            cell = self._cell(idx)
            hovered = idx == self._hover_index
            pressed = idx == self._pressed_index
            active = hovered or pressed
            is_delete = kind == "delete"

            if active:
                if is_delete:
                    fill = QColor(p.red)
                    fill.setAlpha(52 if pressed else 34)
                else:
                    fill = QColor(118, 118, 128, 64 if pressed else 40)
                    if p.is_dark:
                        fill.setAlpha(96 if pressed else 66)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(fill)
                painter.drawRoundedRect(cell.adjusted(1, 1, -1, -1), RADIUS.chip, RADIUS.chip)

            if is_delete:
                color = p.red if active else p.text_secondary
            else:
                color = p.text_primary if active else p.text_secondary

            pix = render_icon(kind, color, ACTION_GLYPH_SIZE, dpr)
            if pix is not None:
                gw, gh = pix.width() / pix.devicePixelRatio(), pix.height() / pix.devicePixelRatio()
                painter.drawPixmap(
                    QPointF(cell.center().x() - gw / 2.0, cell.center().y() - gh / 2.0), pix
                )

        painter.end()


class EditTodoDialog(FramelessGlassWindow):
    """Apple-style sheet dialog to edit todo text, memo, category, and priority."""

    saved = pyqtSignal(int, str, str, str, int)
    closed = pyqtSignal()

    def __init__(self, item: TodoItem, palette: ThemePalette, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._item = item
        self._resizable = False
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Dialog
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setFixedSize(392, 372)
        self.set_glass_style(palette, 0.96, 18)
        self.setStyleSheet(build_stylesheet(palette))

        root = QVBoxLayout(self)
        root.setContentsMargins(SPACE.xl, SPACE.lg, SPACE.xl, SPACE.xl)
        root.setSpacing(SPACE.md)

        header = QHBoxLayout()
        title_lbl = QLabel("编辑待办")
        title_lbl.setFont(display_font(TYPO.title, 700, -0.3))
        title_lbl.setStyleSheet("background: transparent;")
        close_btn = WindowsCaptionButton("close", self)
        close_btn.set_palette(palette)
        close_btn.setToolTip("关闭")
        close_btn.clicked.connect(self.close)
        header.addWidget(title_lbl)
        header.addStretch()
        header.addWidget(close_btn)
        root.addLayout(header)

        self.title_input = QLineEdit(item.title)
        self.title_input.setPlaceholderText("待办内容…")
        self.title_input.setFixedHeight(METRIC.input_height)
        root.addWidget(self.title_input)

        row_meta = QHBoxLayout()
        row_meta.setSpacing(SPACE.sm)

        cat_lbl = QLabel("分类")
        cat_lbl.setStyleSheet(f"color: {palette.text_secondary}; font-size: {px(TYPO.caption)}; background: transparent;")
        self.cat_drop = AppleDropdownButton(self)
        self.cat_drop.set_palette(palette)
        cats = list(CATEGORIES)
        if item.category not in cats:
            cats.append(item.category)
        for c in cats:
            self.cat_drop.add_item(c, c)
        self.cat_drop.set_current_text(item.category)

        prio_lbl = QLabel("优先级")
        prio_lbl.setStyleSheet(f"color: {palette.text_secondary}; font-size: {px(TYPO.caption)}; background: transparent;")
        self.prio_drop = AppleDropdownButton(self)
        self.prio_drop.set_palette(palette)
        for k, v in PRIORITY_LABELS.items():
            self.prio_drop.add_item(v, k, dot_color=PRIORITY_DOTS[k])
        p_idx = self.prio_drop.find_data(item.priority)
        if p_idx >= 0:
            self.prio_drop.set_current_index(p_idx)

        row_meta.addWidget(cat_lbl)
        row_meta.addWidget(self.cat_drop, 1)
        row_meta.addSpacing(SPACE.sm)
        row_meta.addWidget(prio_lbl)
        row_meta.addWidget(self.prio_drop, 1)
        root.addLayout(row_meta)

        note_lbl = QLabel("备注")
        note_lbl.setStyleSheet(f"color: {palette.text_secondary}; font-size: {px(TYPO.caption)}; background: transparent;")
        root.addWidget(note_lbl)

        self.note_edit = QTextEdit()
        self.note_edit.setPlainText(item.note)
        self.note_edit.setPlaceholderText("背景细节、链接，或完成后的复盘要点…")
        self.note_edit.setFixedHeight(96)
        root.addWidget(self.note_edit)

        ts_parts = [f"创建 {item.created_at}"]
        if item.completed_at:
            ts_parts.append(f"完成 {item.completed_at}")
        if item.archived_at:
            ts_parts.append(f"归档 {item.archived_at}")
        ts_label = QLabel("  ·  ".join(ts_parts))
        ts_label.setWordWrap(True)
        ts_label.setStyleSheet(f"color: {palette.text_tertiary}; font-size: {px(TYPO.micro)}; background: transparent;")
        root.addWidget(ts_label)
        root.addStretch()

        btn_row = QHBoxLayout()
        btn_row.setSpacing(SPACE.sm)
        self.status_lbl = QLabel('')
        self.status_lbl.setStyleSheet(f'color:{palette.text_secondary};font-size:{px(TYPO.caption)};background:transparent;')
        btn_row.addWidget(self.status_lbl, 1)
        cancel_btn = QPushButton('放弃草稿')
        cancel_btn.setObjectName('SoftBtn')
        cancel_btn.clicked.connect(self._discard)
        save_btn = QPushButton("保存修改")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._on_save)
        for btn in (cancel_btn, save_btn):
            btn.setFixedHeight(METRIC.control_height)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        root.addLayout(btn_row)
        self._preedit_widget = None
        for widget in (self.title_input, self.cat_drop, self.prio_drop, self.note_edit,
                       cancel_btn, save_btn, close_btn):
            widget.installEventFilter(self)
        self.setTabOrder(save_btn, close_btn)

    def showEvent(self, event):
        super().showEvent(event)
        self.title_input.setFocus(Qt.FocusReason.OtherFocusReason)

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
        if event.isAccepted():
            self.closed.emit()

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Type.InputMethod:
            self._preedit_widget = widget if event.preeditString() else None
        elif event.type() == QEvent.Type.FocusOut and self._preedit_widget is widget:
            self._preedit_widget = None
        elif event.type() == QEvent.Type.KeyPress and self._handle_key(event):
            return True
        return super().eventFilter(widget, event)

    def _handle_key(self, event):
        if self._preedit_widget is not None:
            return False
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if event.key() == Qt.Key.Key_Escape and mods == Qt.KeyboardModifier.NoModifier:
            action = self.close
        elif (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and mods == Qt.KeyboardModifier.ControlModifier):
            action = self._on_save
        else:
            return False
        event.accept()
        if not event.isAutoRepeat():
            action()
        return True

    def keyPressEvent(self, event):
        if not self._handle_key(event):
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


class TodoRowWidget(QWidget):
    """单条待办。

    自绘背景：hover 底色、新增闪现、完成态退后都在 ``paintEvent`` 里插值，
    子控件（标题、元信息、勾选圈、操作条）负责各自的内容与交互。
    """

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
        self._inline_preedit = False
        self._space_armed = False
        self._hover_progress = 0.0
        self._pulse = 0.0
        self._show_separator = True

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(item.title)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

        self._hover_anim = QPropertyAnimation(self, b"hoverProgress", self)
        self._hover_anim.setDuration(motion.ms(motion.INSTANT))
        self._hover_anim.setEasingCurve(motion.CURVE)

        self._pulse_anim = QPropertyAnimation(self, b"pulse", self)
        self._pulse_anim.setDuration(motion.ms(motion.MOVE))
        self._pulse_anim.setEasingCurve(motion.CURVE)

        self._build_ui()

    # ---- 进度属性 ---------------------------------------------------------
    def _get_hover(self) -> float:
        return self._hover_progress

    def _set_hover(self, value: float) -> None:
        self._hover_progress = value
        self.update()

    hoverProgress = pyqtProperty(float, fget=_get_hover, fset=_set_hover)

    def _get_pulse(self) -> float:
        return self._pulse

    def _set_pulse(self, value: float) -> None:
        self._pulse = value
        self.update()

    pulse = pyqtProperty(float, fget=_get_pulse, fset=_set_pulse)

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(0)
        return hint

    def set_show_separator(self, show: bool) -> None:
        """由列表容器决定这一行下面要不要画分隔线（最后一行不画）。"""
        if self._show_separator != show:
            self._show_separator = show
            self.update()

    def flash_change(self) -> None:
        """行状态或位置刚变过，做一次淡蓝闪现，让用户一眼找到它去了哪。"""
        if not motion.motion_enabled():
            return
        self._pulse_anim.stop()
        self._pulse_anim.setStartValue(1.0)
        self._pulse_anim.setEndValue(0.0)
        self._pulse_anim.setDuration(motion.ms(FLASH_MS))
        self._pulse_anim.start()

    def _build_ui(self) -> None:
        p = self._palette
        is_done = self.item.is_completed
        vpad = 7 if self._compact else 9

        root = QHBoxLayout(self)
        root.setContentsMargins(SPACE.lg, vpad, SPACE.md, vpad)
        root.setSpacing(SPACE.md)

        self.check_btn = AppleCheckButton(checked=is_done, priority=self.item.priority, parent=self)
        self.check_btn.set_state(is_done, self.item.priority, p, animate=False)
        self.check_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.check_btn.setFocusProxy(self)  # 旧调用方给勾选按钮回焦时，仍落在唯一的行焦点上。
        self.check_btn.clicked.connect(self._on_check_clicked)
        if self.item.status == "archived":
            self.check_btn.setToolTip("点击可恢复为待办")
        else:
            self.check_btn.setToolTip("标记完成 / 取消完成")
        root.addWidget(self.check_btn, 0, Qt.AlignmentFlag.AlignTop)

        center = QVBoxLayout()
        center.setContentsMargins(0, 0, 0, 0)
        center.setSpacing(SPACE.xxs + 1)

        self.title_label = QLabel(self.item.title)
        self.title_label.setWordWrap(True)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.title_label.setFont(self._title_font(is_done))
        self.title_label.setStyleSheet(
            f"color: {p.text_completed if is_done else p.text_primary}; background: transparent;"
        )
        self.title_label.setToolTip("双击或按 F2 改名，Shift+F10 打开操作菜单")
        center.addWidget(self.title_label)

        self.inline_edit = QLineEdit(self.item.title)
        self.inline_edit.setVisible(False)
        self.inline_edit.setFixedHeight(28)
        self.inline_edit.setStyleSheet(f"font-size: {px(TYPO.body)}; padding: 3px 8px;")
        self.inline_edit.returnPressed.connect(self._commit_inline_edit)
        self.inline_edit.editingFinished.connect(self._finish_inline_edit)
        self.inline_edit.installEventFilter(self)
        center.addWidget(self.inline_edit)

        if self.item.note:
            note_preview = self.item.note.replace("\n", " ")
            if len(note_preview) > 64:
                note_preview = note_preview[:63] + "…"
            note_lbl = QLabel(note_preview)
            note_lbl.setWordWrap(True)
            note_lbl.setStyleSheet(
                f"color: {p.text_secondary if not is_done else p.text_completed}; "
                f"font-size: {px(TYPO.caption)}; background: transparent;"
            )
            note_lbl.setToolTip(self.item.note)
            center.addWidget(note_lbl)

        meta = self._build_meta()
        if meta is not None:
            center.addWidget(meta)

        root.addLayout(center, 1)

        self.action_bar = RowActionBar(p, archived=self.item.status == "archived", parent=self)
        self.action_bar.triggered.connect(self._on_action)
        # 兼容既有调用方：属性名与原来保持一致。
        self.edit_btn = self.action_bar
        self.arch_btn = self.action_bar
        self.del_btn = self.action_bar
        root.addWidget(self.action_bar, 0, Qt.AlignmentFlag.AlignTop)

    def _build_meta(self) -> Optional[QWidget]:
        """只显示有信息量的元数据：优先级在前，其次分类，最后是有价值的时间提示。

        三者都没有时整行不占位（空布局会带来多余的 1px 间距）。
        """
        p = self._palette
        self.time_label = None
        meta = QWidget(self)
        meta.setStyleSheet("background: transparent;")
        row = QHBoxLayout(meta)
        row.setContentsMargins(0, 1, 0, 0)
        row.setSpacing(SPACE.sm)
        filled = False

        if self.item.priority > 0:
            prio_color = p.red if self.item.priority == 2 else p.orange
            ink = PRIORITY_INK["dark" if p.is_dark else "light"][self.item.priority]
            prio_badge = QLabel(PRIORITY_LABELS[self.item.priority], meta)
            prio_badge.setStyleSheet(
                f"background: {rgba_str(prio_color, 66 if p.is_dark else 38)}; color: {ink}; "
                f"border-radius: {px(RADIUS.badge)}; padding: 1px 6px; "
                f"font-size: {px(TYPO.micro)}; font-weight: 700;"
            )
            row.addWidget(prio_badge)
            filled = True

        if self.item.category and self.item.category != "默认":
            cat_badge = QLabel(self.item.category, meta)
            cat_badge.setStyleSheet(
                f"background: {p.accent_soft}; color: {p.accent}; "
                f"border-radius: {px(RADIUS.badge)}; padding: 1px 6px; "
                f"font-size: {px(TYPO.micro)}; font-weight: 600;"
            )
            row.addWidget(cat_badge)
            filled = True

        time_text = meta_time_text(self.item)
        if time_text:
            time_lbl = QLabel(time_text, meta)
            time_lbl.setStyleSheet(
                f"color: {p.text_tertiary}; font-size: {px(TYPO.micro)}; background: transparent;"
            )
            time_lbl.setToolTip(
                f"创建时间: {self.item.created_at}"
                + (f"\n完成时间: {self.item.completed_at}" if self.item.completed_at else "")
                + (f"\n归档时间: {self.item.archived_at}" if self.item.archived_at else "")
            )
            time_lbl.setWordWrap(True)
            time_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            row.addWidget(time_lbl, 1)
            filled = True
        else:
            # 只有徽标时把剩余宽度让给弹簧，胶囊保持自身宽度，不被拉成整行色块。
            row.addStretch(1)

        if not filled:
            meta.deleteLater()
            return None
        self.time_label = time_lbl if time_text else None
        return meta

    def _title_font(self, is_done: bool) -> QFont:
        from ..theme import FONT_STACK

        font = QFont()
        font.setFamilies(list(FONT_STACK))
        font.setPixelSize(int(round(TYPO.headline)))
        weight = 400 if is_done else TITLE_WEIGHTS.get(self.item.priority, 500)
        font.setWeight(QFont.Weight(weight))
        font.setStrikeOut(is_done)
        return font

    def _emphasis_color(self) -> Optional[QColor]:
        """优先级强调色；无优先级或已完成时返回 None。"""
        if self.item.priority <= 0 or self.item.is_completed:
            return None
        return QColor(self._palette.red if self.item.priority == 2 else self._palette.orange)

    def _on_action(self, kind: str) -> None:
        task_id = self.item.id
        if kind == "edit":
            self.edit_requested.emit(task_id)
        elif kind == "archive":
            self.archive_requested.emit(task_id)
        elif kind == "restore":
            self.restore_requested.emit(task_id)
        else:
            self.delete_requested.emit(task_id)

    def bind_service(self, service):
        self._service = service
        self.inline_edit.textChanged.connect(self._stage_inline)
        self._draft_key = 'inline:' + self.item.uid
        if service.drafts.read(self._draft_key):
            self.title_label.setToolTip('有未提交的标题草稿，双击继续编辑')

    def _stage_inline(self, text):
        if self._editing_inline and hasattr(self, '_service'):
            self._service.drafts.save_fields('inline', self._inline_base, {'title': text})

    def eventFilter(self, obj, event):
        if obj is self.inline_edit:
            if event.type() == QEvent.Type.InputMethod:
                self._inline_preedit = bool(event.preeditString())
            elif event.type() == QEvent.Type.FocusOut:
                self._inline_preedit = False
            elif (event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape
                    and event.modifiers() == Qt.KeyboardModifier.NoModifier and not self._inline_preedit):
                if not hasattr(self, '_service') or self._service.drafts.clear(self._draft_key):
                    self._end_edit()
                return True
        return super().eventFilter(obj, event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        self._space_armed = False
        super().focusOutEvent(event)
        self.update()

    def keyPressEvent(self, event):
        if not self.hasFocus() or self._editing_inline:
            super().keyPressEvent(event)
            return
        key, mods = event.key(), event.modifiers()
        if key == Qt.Key.Key_F2 and mods == Qt.KeyboardModifier.NoModifier:
            action = self._start_inline_edit
        elif ((key == Qt.Key.Key_F10 and mods == Qt.KeyboardModifier.ShiftModifier)
              or (key == Qt.Key.Key_Menu and mods == Qt.KeyboardModifier.NoModifier)):
            action = lambda: self._show_context_menu(self.title_label.geometry().bottomLeft())
        elif key == Qt.Key.Key_Space and mods == Qt.KeyboardModifier.NoModifier:
            if not event.isAutoRepeat():
                self._space_armed = True
            event.accept()
            return
        else:
            super().keyPressEvent(event)
            return
        event.accept()
        if not event.isAutoRepeat():
            action()

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space and self._space_armed:
            event.accept()
            if not event.isAutoRepeat():
                self._space_armed = False
                if (event.modifiers() == Qt.KeyboardModifier.NoModifier and self.hasFocus()
                        and not self._editing_inline and self.check_btn.isEnabled()):
                    self._on_check_clicked()
            return
        super().keyReleaseEvent(event)

    def _on_check_clicked(self) -> None:
        # 只由写入后的行状态决定是否打勾，写入失败时保留原画面。
        self.toggle_requested.emit(self.item.id)

    def _reveal_actions(self, show: bool) -> None:
        self.action_bar.reveal(show and not self._editing_inline)

    def enterEvent(self, event) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_progress)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()
        self._reveal_actions(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_progress)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        self._reveal_actions(False)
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
        self._space_armed = False
        self._reveal_actions(False)
        self.inline_edit.setText(pending.get('title', self.item.title))
        self._editing_inline = True
        self.inline_edit.show()
        self.inline_edit.setFocus()
        self.inline_edit.selectAll()

    def _end_edit(self):
        return_to_row = self.inline_edit.hasFocus() and self.isVisible()
        self._editing_inline = False
        self.inline_edit.hide()
        self.title_label.show()
        if return_to_row:
            self.setFocus(Qt.FocusReason.OtherFocusReason)
        self._reveal_actions(self.underMouse())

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
        menu = glass_menu(QMenu(self), self._palette)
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
        prio_menu = glass_menu(menu.addMenu("设置优先级"), self._palette)
        for k, label in PRIORITY_LABELS.items():
            a = QAction(f"{'✓ ' if self.item.priority == k else '   '}{label}", prio_menu)
            a.triggered.connect(lambda checked=False, pv=k: self.priority_changed.emit(self.item.id, pv))
            prio_menu.addAction(a)

        cat_menu = glass_menu(menu.addMenu("修改分类"), self._palette)
        for cat in CATEGORIES:
            a = QAction(f"{'✓ ' if self.item.category == cat else '   '}{cat}", cat_menu)
            a.triggered.connect(lambda checked=False, cv=cat: self.category_changed.emit(self.item.id, cv))
            cat_menu.addAction(a)

        menu.addSeparator()
        act_del = menu.addAction("删除该事项")
        act_del.triggered.connect(lambda: self.delete_requested.emit(self.item.id))

        menu.exec(self.mapToGlobal(pos))
        menu.deleteLater()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p = self._palette
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        if self._pulse > 0.01:
            fill = QColor(p.accent)
            fill.setAlpha(int(34 * self._pulse))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, RADIUS.row, RADIUS.row)

        # 重要 / 紧急的进行中任务：一层极淡的底色 + 左侧 3px 色条，扫一眼就能分出来；
        # 已完成的事项退回统一外观，不再抢注意力。
        emphasis = self._emphasis_color()
        if emphasis is not None:
            tint = QColor(emphasis)
            tint.setAlpha(16 if p.is_dark else 18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tint)
            painter.drawRoundedRect(rect, RADIUS.row, RADIUS.row)

        if self._hover_progress > 0.01:
            fill = QColor(118, 118, 128)
            fill.setAlpha(int((66 if p.is_dark else 26) * self._hover_progress))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, RADIUS.row, RADIUS.row)

        if emphasis is not None:
            bar = QRectF(SPACE.xs + 0.5, 9.0, 3.0, max(8.0, self.height() - 18.0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(emphasis)
            painter.drawRoundedRect(bar, 1.5, 1.5)

        if self._show_separator:
            painter.setPen(QPen(colors.parse(p.row_separator), 1.0))
            y = self.height() - 0.5
            # 从标题文字的起始处开始，到右边距结束，和 iOS 列表的内嵌分隔线一致。
            left = float(METRIC.separator_inset + 22 + SPACE.md)
            painter.drawLine(QPointF(left, y), QPointF(self.width() - SPACE.md, y))
        if self.hasFocus():
            painter.setPen(QPen(QColor(p.accent), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), RADIUS.row, RADIUS.row)
        painter.end()
