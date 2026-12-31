"""桌面待办：窗口生命周期、懒加载页面及桌面层切换。"""
from __future__ import annotations

import os
import sys
from ctypes import wintypes
from datetime import datetime, timedelta
from pathlib import Path

from PyQt6.QtCore import QAbstractNativeEventFilter, QEasingCurve, QPropertyAnimation, QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PyQt6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QLayout, QLineEdit, QMenu,
                            QPushButton, QScrollArea, QSizePolicy, QSystemTrayIcon, QVBoxLayout, QWidget)

from .database import TodoDatabase
from .backup_jobs import BackupJobs
from .diagnostics import report
from .window_geometry import fit_window, mirror_rect
from .preferences import Preferences
from .controllers.maintenance import MaintenanceController
from .controllers.note_session import NoteSession
from .controllers.review_controller import ReviewController
from .controllers.task_board import TaskBoard
from .controllers.task_editing import TaskEditing
from .models import CATEGORIES, PRIORITY_LABELS, AppSettings
from .task_service import TaskService
from .theme import build_stylesheet, display_font, get_palette
from .ui import motion
from .ui.tokens import METRIC, RADIUS, SPACE, TYPO, px
from .widgets.custom_controls import (AnimatedStackedWidget, AppleDropdownButton, AppleSegmentedControl,
                                     DesktopLayerMirror, DotsButton, FramelessGlassWindow,
                                     WindowsWindowControls)
from .widgets.input_shell import InputShell
from .widgets.board_filter import BoardFilterBar
from .widgets.review_panel import ReviewContentWidget, ReviewWindow
from .widgets.settings_panel import SettingsWindow
from .widgets.todo_list import TodoListSurface
from .widgets.todo_row import PRIORITY_DOTS, EditTodoDialog, TodoRowWidget
from .widgets import sheets
from .widgets.glass_menu import glass_menu
from .win32_layer import (IS_WINDOWS, WM_HOTKEY, DesktopLayerController, detach_lwa_child,
                          register_global_hotkey, set_acrylic_backdrop, set_launch_at_startup, unregister_global_hotkey)

HOTKEY_ID = 0x544F
WEEKDAY_CN = ['周一','周二','周三','周四','周五','周六','周日']


def create_app_icon():
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor('#007AFF'))
    p.drawRoundedRect(QRectF(4, 4, 56, 56), 16, 16)
    p.setPen(QPen(QColor('white'), 5.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(19, 33, 28, 42)
    p.drawLine(28, 42, 46, 22)
    p.end()
    return QIcon(pix)


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, window):
        super().__init__()
        self.window = window

    def nativeEventFilter(self, eventType, message):
        if eventType in (b'windows_generic_MSG', b'windows_dispatcher_MSG') and message:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                QTimer.singleShot(0, self.window._on_global_hotkey)
                return True, 0
            # 恢复供电、系统时间改变后重新计算下一次本地午夜。
            if (msg.message == 0x1E or (msg.message == 0x218 and msg.wParam in (7, 18))) and msg.hWnd == int(self.window.winId()):
                self.window._day_timer.start(500)
        return False, 0


class FloatingTodoWindow(FramelessGlassWindow):
    def __init__(self, db: TodoDatabase, app_root: Path):
        super().__init__()
        self.db, self.app_root = db, app_root
        self.settings = db.load_settings()
        self._palette = get_palette(self.settings.theme)
        self._layer_ctrl = DesktopLayerController()
        self._desktop_mirror = self._hotkey_filter = None
        self._win32_initialized = self._tray_hidden = self._closing = False
        self._collapsed = False
        self._expanded_height = self.settings.height
        self._collapse_anim = self._edit_dialog = None
        self.inline_review = self.settings_win = self.review_win = None
        self._rows = {}
        self._refreshing_board = False
        self._last_auto_check = None
        self._today = datetime.now().date()
        self.setWindowTitle('桌面待办 · Apple Glass Todo')
        self.setWindowIcon(create_app_icon())
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
        self.setMinimumSize(300, 380)
        self._drag_header_height = 48
        self.service = TaskService(db)
        self.board = TaskBoard(db, self.service)
        self.notes = NoteSession(db)
        self.maintenance = MaintenanceController(self)
        self._watchdog_timer = self._timer(self._on_periodic_check, repeat=True)
        self._mirror_timer = self._timer(self._update_mirror)
        self._day_timer = self._timer(self._check_date)
        self._day_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._save_timer = self._timer(self._flush_settings)
        self._backup_timer = self._timer(self._auto_backup)
        self.notes.saved.connect(lambda *_: self._backup_timer.start(2000))
        self._review_timer = self._timer(self._refresh_visible_reviews)
        self.notes.failed.connect(lambda *_: report('review'))
        self._build_ui()
        self._build_tray()
        self.editing = TaskEditing(self)
        self.review_controller = ReviewController(db, self.service, self.notes)
        self.preferences = Preferences(db, self.settings)
        self.backups = BackupJobs(db.db_path, self)
        self.backups.finished.connect(self._backup_finished)
        self.backups.failed.connect(self._backup_failed)
        self._screen_timer = self._timer(self._refit_windows)
        app = QApplication.instance()
        app.screenRemoved.connect(self._screen_changed)
        app.screenAdded.connect(self._screen_changed)
        self._apply_initial_geometry()
        self._apply_visual_theme()
        self.service.failed.connect(self._show_task_error)
        self.service.auto_archive(self.settings.auto_archive_days)
        self.service.changed.connect(self._task_changed)
        self.refresh_all()
        self.geometry_finished.connect(self._on_geometry_finished)
        self._check_date()
        QApplication.instance().applicationStateChanged.connect(self._app_state_changed)

    def _timer(self, callback, repeat=False):
        timer = QTimer(self)
        timer.setSingleShot(not repeat)
        timer.timeout.connect(callback)
        return timer

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(SPACE.lg, SPACE.md, SPACE.lg, SPACE.md)
        root.setSpacing(SPACE.md)

        # 顶栏：只放"我在哪"和一个入口。层级、置顶这些状态收进更多菜单，
        # 不再在顶栏和底栏各出现一次。
        bar = QHBoxLayout()
        bar.setSpacing(SPACE.xs)
        self.title_lbl = QLabel('待办')
        self.title_lbl.setFont(display_font(TYPO.large_title, 700, -0.5))
        self.date_lbl = QLabel(self._today_label())
        self.date_lbl.setObjectName('HeaderDate')
        bar.addWidget(self.title_lbl)
        bar.addWidget(self.date_lbl, 0, Qt.AlignmentFlag.AlignBottom)
        bar.addStretch()
        self.more_btn = DotsButton(self._palette, self)
        self.more_btn.setToolTip('更多：层级、透明度、复盘与设置')
        self.more_btn.clicked.connect(self._show_more_menu)
        bar.addWidget(self.more_btn)
        self.win_controls = WindowsWindowControls(show_collapse=True, parent=self)
        self.win_controls.minimize_clicked.connect(self._hide_to_tray)
        self.win_controls.collapse_clicked.connect(self._toggle_collapse)
        self.win_controls.close_clicked.connect(self._quit_app)
        bar.addWidget(self.win_controls)
        root.addLayout(bar)

        self.body_widget = QWidget()
        body = QVBoxLayout(self.body_widget)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(SPACE.md)
        # 一级只放日常高频的两个视图；偏好设置是低频入口，收进「⋯」菜单（托盘菜单同样保留）。
        self.tab_seg = AppleSegmentedControl(['待办', '归档复盘'])
        self.tab_seg.current_changed.connect(self._on_tab_changed)
        body.addWidget(self.tab_seg)
        self.pages = AnimatedStackedWidget()
        self.pages.addWidget(self._build_todo_page())
        self.pages.addWidget(QWidget())
        body.addWidget(self.pages, 1)
        find = QShortcut(QKeySequence.StandardKey.Find, self)
        find.activated.connect(self._show_board_filters)

        footer = QHBoxLayout()
        footer.setSpacing(SPACE.xs)
        # 右下角留出缩放提示线的位置，底栏文字不要在圆角上被裁掉或与它重叠。
        footer.setContentsMargins(0, 0, SPACE.sm, 0)
        # 底栏只放"现在处在哪一层"这一个状态；透明度百分比是低频参数，留在设置里。
        self.status_badge = QLabel('')
        self.status_badge.setObjectName('FooterBadge')
        self.status_badge.setMinimumHeight(16)
        self.status_badge.setToolTip('当前窗口层级，可在「⋯」菜单或偏好设置中调整')
        footer.addWidget(self.status_badge)
        footer.addStretch()
        body.addLayout(footer)
        root.addWidget(self.body_widget, 1)

    def _show_more_menu(self):
        menu = glass_menu(QMenu(self), self._palette)
        menu.addAction('窗口置顶' if not self.settings.always_on_top else '取消窗口置顶',
                       self._toggle_topmost_quick)
        menu.addSeparator()
        layer_menu = menu.addMenu('桌面层级')
        for idx, action in enumerate(self._modes):
            layer_menu.addAction(action)
        menu.addSeparator()
        menu.addAction('打开归档与复盘…', self.open_review_window)
        menu.addAction('打开偏好设置…', self.open_settings_window)
        menu.addAction('回收站', lambda: self._maintenance('trash'))
        menu.exec(self.more_btn.mapToGlobal(self.more_btn.rect().bottomLeft()))
        menu.deleteLater()

    @staticmethod
    def _button(text, slot, style='IconBtn'):
        button = QPushButton(text)
        button.setObjectName(style)
        button.clicked.connect(slot)
        return button

    def _build_todo_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SPACE.sm)

        self.input_shell = InputShell(self._palette, '输入待办，按 Enter 记录…', parent=page)
        self.todo_input = self.input_shell.field
        self.add_btn = self.input_shell.send_btn
        self.input_shell.submitted.connect(self._on_add_todo)
        lay.addWidget(self.input_shell)

        # 分类 / 优先级是"常用但不是每次都要改"的选项，用 chip 常驻显示当前值，
        # 选完就留在原地——不需要先点开一层才知道现在选的是什么。
        meta = QHBoxLayout()
        meta.setSpacing(SPACE.xs)
        self.new_cat_drop = AppleDropdownButton(self)
        self.new_prio_drop = AppleDropdownButton(self)
        for category in CATEGORIES:
            self.new_cat_drop.add_item(category, category)
        for k, label in PRIORITY_LABELS.items():
            self.new_prio_drop.add_item(label, k, dot_color=PRIORITY_DOTS[k])
        self.archive_done_btn = self._button('归档已完成', self._archive_all_completed, 'SoftBtn')
        meta.addWidget(self.new_cat_drop)
        meta.addWidget(self.new_prio_drop)
        self.find_btn = self._button('查找', self._show_board_filters, 'SoftBtn')
        self.find_btn.setToolTip('查找和筛选当前清单（Ctrl+F）')
        meta.addStretch()
        meta.addWidget(self.find_btn)
        lay.addLayout(meta)

        actions = QHBoxLayout()
        actions.setSpacing(SPACE.xs)
        actions.addWidget(self.archive_done_btn)
        self.undo_btn = self._button('撤销删除', self._undo_delete, 'AccentPillBtn')
        self.undo_btn.hide()
        actions.addWidget(self.undo_btn)
        actions.addStretch()
        lay.addLayout(actions)

        self.board_filter = BoardFilterBar(self._palette, page)
        self.board_filter.changed.connect(self._set_board_filters)
        self.board_filter.closed.connect(self.todo_input.setFocus)
        lay.addWidget(self.board_filter)

        feedback = QHBoxLayout()
        feedback.setSpacing(SPACE.xs)
        self.board_feedback = QLabel()
        self.board_feedback.setWordWrap(True)
        self.board_feedback.setObjectName('SubSubtitle')
        self.board_feedback.hide()
        self.board_feedback_btn = self._button('', self._run_board_feedback_action, 'SoftBtn')
        self.board_feedback_btn.hide()
        self._board_feedback_action = None
        feedback.addWidget(self.board_feedback, 1)
        feedback.addWidget(self.board_feedback_btn)
        lay.addLayout(feedback)

        self.todo_scroll = QScrollArea()
        self.todo_scroll.setWidgetResizable(True)
        self.todo_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.todo_list_container = TodoListSurface(self._palette)
        self.todo_list_layout = self.todo_list_container.rows_layout()
        self.todo_scroll.setWidget(self.todo_list_container)
        self.divider = QLabel()
        self.divider.setStyleSheet(
            f"color: {self._palette.text_tertiary}; font-size: {px(TYPO.caption)}; "
            f"padding: {SPACE.md}px {SPACE.xs}px {SPACE.xs}px {SPACE.xs}px; background: transparent;"
        )
        self.empty_label = QLabel('此刻清净无事\n\n在上方输入待办，按 Enter 保存')
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.board_empty_actions = QWidget()
        empty_actions = QHBoxLayout(self.board_empty_actions)
        empty_actions.setContentsMargins(0, 0, 0, 0)
        empty_actions.addStretch()
        self.empty_data_btn = self._button('打开数据目录', self._open_data_dir, 'SoftBtn')
        self.empty_reset_btn = self._button('清除筛选', self.board_filter.clear, 'SoftBtn')
        empty_actions.addWidget(self.empty_data_btn)
        empty_actions.addWidget(self.empty_reset_btn)
        empty_actions.addStretch()
        self.board_empty_actions.hide()
        self.todo_list_layout.addWidget(self.divider)
        self.todo_list_layout.addWidget(self.empty_label)
        self.todo_list_layout.addWidget(self.board_empty_actions)
        self.todo_list_layout.addStretch()
        lay.addWidget(self.todo_scroll, 1)
        return page

    def _build_tray(self):
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip('桌面待办浮窗 · Ctrl+Alt+T 呼出')
        self.tray.activated.connect(self._on_tray_activated)
        self._menu = menu = QMenu()
        menu.addAction('显示 / 隐藏浮窗', self._toggle_show_hide)
        menu.addAction('切回顶层快速编辑 (Ctrl+Alt+T)', self._bring_forward_to_edit)
        menu.addSeparator()
        self._modes = []
        for idx, label in enumerate(('窗口置顶', '非置顶 · 浮于桌面图标上方', '非置顶 · 浮于桌面图标下方')):
            action = menu.addAction(label)
            action.setCheckable(True)
            action.triggered.connect(lambda checked=False, i=idx: self._set_layer_preset(i == 0, 'below_icons' if i == 2 else 'above_icons'))
            self._modes.append(action)
        menu.addSeparator()
        menu.addAction('打开归档与复盘中心…', self.open_review_window)
        menu.addAction('打开偏好设置…', self.open_settings_window)
        menu.addAction('一键归档已完成事项', self._archive_all_completed)
        menu.addAction('回收站', lambda: self._maintenance('trash'))
        menu.addSeparator()
        menu.addAction('退出程序', self._quit_app)
        glass_menu(menu, self._palette)
        self.tray.setContextMenu(menu)
        if QApplication.platformName() == 'windows':
            self.tray.show()

    # 只在首次访问时替换占位页，保持分页控件索引不变。
    def _install_page(self, index, page):
        old = self.pages.widget(index)
        self.pages.removeWidget(old)
        old.deleteLater()
        self.pages.insertWidget(index, page)

    def _wire_settings(self, content):
        content.settings_changed.connect(self._on_settings_updated)
        content.size_preset_requested.connect(self._apply_window_size)
        content.archive_now_requested.connect(self._archive_all_completed)
        content.maintenance_requested.connect(self._maintenance)

    def _on_tab_changed(self, idx, *, animate=True):
        if idx == 1:
            self._ensure_inline_review().refresh()
        if self.pages.currentIndex() == 1 and idx != 1:
            self.notes.flush()
        self.pages.set_current_index_animated(idx, animate=animate)

    def _ensure_inline_review(self):
        if self.inline_review is None:
            self.inline_review = ReviewContentWidget(self.review_controller, self._palette, compact=True, parent=self)
            self.inline_review.popout_requested.connect(lambda: self.open_review_window(from_inline=True))
            self.inline_review.edit_todo_requested.connect(self._open_edit_dialog)
            self._install_page(1, self.inline_review)
        return self.inline_review

    def _show_archived(self):
        page = self._ensure_inline_review()
        page.open_archived()
        page.ensure_rows()
        self.tab_seg.set_current_index(1, animate=True)
        self.pages.set_current_index_animated(1, animate=True)

    def open_review_window(self, *, from_inline=False):
        if self.review_win is None:
            self.review_win = ReviewWindow(self.review_controller, self._palette, self.settings.corner_radius)
            self.review_win.content.edit_todo_requested.connect(self._open_edit_dialog)
        if from_inline and self.inline_review is not None:
            self.review_win.content.apply_context(self.inline_review.capture_context())
        else:
            self.review_win.content.refresh()
        self._show_window(self.review_win)

    def open_settings_window(self):
        if self.settings_win is None:
            self.settings_win = SettingsWindow(self.settings, self.db.db_path, self._palette)
            self._wire_settings(self.settings_win.content)
        self.settings_win.content.sync_from_settings(self.settings)
        self._show_window(self.settings_win)

    def _show_window(self, win):
        if self._closing:
            return
        if not win.isVisible():
            rect = win.geometry()
            if win is not self and not win.property('positioned'):
                anchor = QApplication.activeWindow() or self
                rect.moveCenter(anchor.frameGeometry().center())
                win.setProperty('positioned', True)
                rect = fit_window(win, rect, anchor=anchor)
            win.setGeometry(fit_window(win, rect))
            win.fade_show(duration=motion.STANDARD)
        win.raise_()
        win.activateWindow()

    def _show_board_filters(self):
        if self._collapsed:
            self._toggle_collapse(False)
        if self.pages.currentIndex() != 0:
            self.tab_seg.set_current_index(0, animate=False)
            self._on_tab_changed(0, animate=False)
        self.board_filter.reveal()

    def _set_board_filters(self, filters):
        if self.board.set_filters(**filters):
            self._show_board_feedback('')
            self.refresh_all()

    def _show_board_feedback(self, text, button='', action=None):
        self.board_feedback.setText(text)
        self.board_feedback.setVisible(bool(text))
        self._board_feedback_action = action
        self.board_feedback_btn.setText(button)
        self.board_feedback_btn.setVisible(bool(button and action))

    def _run_board_feedback_action(self):
        if self._board_feedback_action:
            self._board_feedback_action()

    def _open_data_dir(self):
        path = self.db.db_path
        try:
            if path == Path(':memory:'):
                raise OSError('内存数据库没有数据目录')
            os.startfile(str(path.parent.resolve()))
        except OSError as exc:
            report('open_directory', exc)
            self._show_error('无法打开当前数据目录，请在偏好设置里核对位置。')

    def _maintenance(self, operation):
        if operation == 'open_data':
            self._open_data_dir()
        else:
            self.maintenance.run(operation)

    def _stop_background_timers(self):
        """恢复备份前停下所有周期任务，避免用到已被替换的数据库。"""
        for timer in (self._day_timer, self._screen_timer, self._watchdog_timer, self._mirror_timer,
                      self._save_timer, self._backup_timer, self._review_timer):
            timer.stop()

    def _show_error(self, text):
        sheets.alert(QApplication.activeWindow() or self, '桌面待办', text, palette=self._palette)

    def _show_task_error(self, text):
        if self.isActiveWindow() and self.pages.currentIndex() == 0 and not self._collapsed:
            self._show_board_feedback(text)
        else:
            self._show_error(text)

    # 增量维护主列表：只替换变更行，不重新创建无关控件。
    def _insert_row(self, item):
        if not self.board.visible_on_main(item, self.settings.show_completed_in_main):
            return
        row = TodoRowWidget(item, self._palette, parent=self.todo_list_container)
        self.service.bind_row(row)
        row.toggle_requested.connect(self.board.toggle)
        row.inline_renamed.connect(self._on_inline_rename)
        row.edit_requested.connect(self._open_edit_dialog)
        row.archive_requested.connect(self.board.archive)
        row.restore_requested.connect(self.board.restore)
        row.delete_requested.connect(self.board.delete)
        row.priority_changed.connect(lambda key, v: self.board.update(key, priority=v))
        row.category_changed.connect(lambda key, v: self.board.update(key, category=v))
        layout = self.todo_list_layout
        pivot = layout.indexOf(self.divider)
        left, right = (pivot + 1, layout.indexOf(self.empty_label)) if item.is_completed else (0, pivot)
        rank = (item.priority, item.created_at, item.id)
        while left < right:
            mid = (left + right) // 2
            other = layout.itemAt(mid).widget().item
            if (other.priority, other.created_at, other.id) > rank:
                left = mid + 1
            else:
                right = mid
        layout.insertWidget(left, row)
        self._rows[item.id] = row
        if not self._refreshing_board:
            self.todo_list_container.refresh_chrome()

    def _remove_row(self, task_id):
        old = self._rows.pop(task_id, None)
        if old:
            self.todo_list_layout.removeWidget(old)
            old.hide()
            old.deleteLater()
            if not self._refreshing_board:
                self.todo_list_container.refresh_chrome()

    def _update_counts(self):
        c = self.board.counts()
        self.tab_seg.set_labels([f"待办 ({c['active']})", f"归档复盘 ({c['archived']})"])
        prefix = '归档全部已完成' if self.board.filtered else '归档已完成'
        self.archive_done_btn.setText(f"{prefix} ({c['completed']})")
        self.archive_done_btn.setVisible(c['completed'] > 0)
        visible_done = sum(row.item.is_completed for row in self._rows.values()) if self.board.filtered else (
            c['completed'] if self.settings.show_completed_in_main else 0)
        self.divider.setText(f"已完成 · {visible_done} 项")
        self.divider.setVisible(bool(visible_done))
        self.board_filter.set_count(len(self._rows))
        empty = not self._rows
        empty_db = c['total'] == 0 and not self.board.filtered
        if self.board.filtered:
            self.empty_label.setText('没有匹配的待办。试试清除筛选，或换个关键词。')
        elif empty_db:
            self.empty_label.setText('当前数据里还没有待办。换包后看不到旧记录？请先核对数据目录。')
        elif c['archived']:
            self.empty_label.setText('当前清单为空。已归档任务可在「归档复盘」中查看。')
        else:
            self.empty_label.setText('当前没有显示的待办。按 Enter 添加一条。')
        self.empty_label.setVisible(empty)
        self.empty_data_btn.setVisible(empty_db)
        self.empty_reset_btn.setVisible(self.board.filtered)
        self.board_empty_actions.setVisible(empty and (empty_db or self.board.filtered))

    def refresh_all(self):
        bar = self.todo_scroll.verticalScrollBar()
        position = bar.value()
        self._refreshing_board = True
        try:
            for key in list(self._rows):
                self._remove_row(key)
            for item in self.board.items():
                self._insert_row(item)
        finally:
            self._refreshing_board = False
            self.todo_list_container.refresh_chrome()
        self._update_counts()
        self.todo_list_layout.activate()
        bar.setValue(position)
        self._refresh_visible_reviews()
        self._queue_mirror()

    def _task_changed(self, action, key):
        was_undo = self.board.undo_id is not None
        self.board.note_change(action, key)
        if action == 'delete':
            self.undo_btn.show()
        elif action == 'undelete' and was_undo and self.board.undo_id is None:
            self.undo_btn.hide()
        row = None
        actual = None
        if key:
            old = self._rows.get(key)
            focus = QApplication.focusWidget()
            had_focus = old is not None and (focus is old or (focus is not None and old.isAncestorOf(focus)))
            siblings = self.todo_list_container.row_widgets() if had_focus else []
            index = siblings.index(old) if had_focus else 0
            self._remove_row(key)
            matching = self.board.matching_item(key)
            actual = matching or (self.board.item(key) if self.board.filtered else None)
            self._insert_row(matching)
            row = self._rows.get(key)
            if row is not None and action in ('add', 'toggle', 'edit'):
                row.flash_change()
                if action == 'add':
                    self._scroll_row_into_view(row)
            if had_focus:
                siblings = self.todo_list_container.row_widgets()
                target = row or (siblings[min(index, len(siblings) - 1)] if siblings else None)
                (target.check_btn if target else self.todo_input).setFocus()
        else:
            still_completed = self.board.completed_ids()
            for task_id, old in list(self._rows.items()):
                if old.item.is_completed and task_id not in still_completed:
                    self._remove_row(task_id)
        if action != 'edit' or self.board.filtered:
            self._update_counts()
        if action == 'add':
            if row is not None:
                self._show_board_feedback('已添加。')
            elif self.board.filtered:
                self._show_board_feedback('已添加，但不符合当前筛选。', '清除筛选', self.board_filter.clear)
        elif action == 'archive':
            self._show_board_feedback('已归档。', '查看归档', self._show_archived)
        elif action == 'delete':
            self._show_board_feedback('已移至回收站。')
        elif action == 'toggle' and actual is not None:
            text = '已完成。' if actual.is_completed else '已恢复进行中。'
            if row is None and self.board.filtered:
                self._show_board_feedback(text + '不符合当前筛选。', '清除筛选', self.board_filter.clear)
            elif row is None and actual.is_completed and not self.settings.show_completed_in_main:
                self._show_board_feedback(text + '清单已隐藏完成项。', '偏好设置', self.open_settings_window)
            else:
                self._show_board_feedback(text)
        elif action == 'edit':
            self._show_board_feedback('已保存。')
        elif action in ('restore', 'undelete'):
            self._show_board_feedback('已找回任务。')
        self._review_timer.start(0)
        self._queue_mirror()
        if not self._backup_timer.isActive():
            self._backup_timer.start(2000)

    def _refresh_visible_reviews(self):
        if self._closing:
            return
        if self.inline_review and self.pages.currentIndex() == 1 and (self.inline_review.isVisible() or self._want_mirror()):
            self.inline_review.refresh()
        if self.review_win and self.review_win.isVisible():
            self.review_win.content.refresh()

    def _scroll_row_into_view(self, row):
        """新增项直接滚进视野，不用用户自己找刚才加的那条去哪了。"""
        self.todo_list_container.layout().activate()
        area = self.todo_scroll
        top = row.mapTo(self.todo_list_container, row.rect().topLeft()).y()
        bar = area.verticalScrollBar()
        if top < bar.value():
            bar.setValue(top)
        elif top + row.height() > bar.value() + area.viewport().height():
            bar.setValue(max(bar.minimum(), top + row.height() - area.viewport().height()))

    def _undo_delete(self):
        self.board.undo_delete()

    def _on_add_todo(self):
        self.editing.add()

    def _on_inline_rename(self, task_id, text):
        self.board.update(task_id, title=text)

    def _archive_all_completed(self):
        if self.board.filtered:
            count = self.board.counts()['completed']
            if not count or not sheets.ask(self, '归档全部已完成',
                    f'这会归档全清单的 {count} 条已完成任务，包括当前筛选未显示的任务。',
                    ok='归档全部', palette=self._palette):
                return
        n = self.board.archive_completed()
        if n:
            self._show_board_feedback(f'已归档 {n} 项。', '查看归档', self._show_archived)
            if not self.isVisible() or self.pages.currentIndex() != 0:
                self._notify(f'已归档 {n} 项，可在归档复盘中查看。')

    def _open_edit_dialog(self, task_id):
        self.editing.open(task_id)

    def review_panels(self):
        return tuple(p for p in (self.inline_review, self.review_win.content if self.review_win else None) if p)

    def _screen_changed(self, *_):
        if not self._closing:
            self._screen_timer.start(100)

    def _refit_windows(self):
        if self._closing:
            return
        for win in (self, self.settings_win, self.review_win, self._edit_dialog):
            if win:
                rect = fit_window(win, win.geometry())
                if rect != win.geometry():
                    win.setGeometry(rect)
        self._queue_mirror()

    def _apply_initial_geometry(self):
        s = self.settings
        self.resize(s.width, s.height)
        avail = QApplication.primaryScreen().availableGeometry()
        x = s.pos_x if s.pos_x is not None else avail.right() - s.width - 28
        y = s.pos_y if s.pos_y is not None else avail.top() + 36
        self.setGeometry(fit_window(self, QRect(x, y, s.width, s.height)))

    def _on_geometry_finished(self, x, y, w, h):
        rect = fit_window(self, QRect(x, y, w, h))
        self.setGeometry(rect)
        self.settings.pos_x, self.settings.pos_y, self.settings.width = rect.x(), rect.y(), rect.width()
        if not self._collapsed:
            self.settings.height = self._expanded_height = rect.height()
        self._save_timer.start(250)
        self._sync_settings_views()

    def _apply_window_size(self, w, h):
        if self._collapsed:
            self._toggle_collapse(False)
        target = fit_window(self, QRect(self.x(), self.y(), max(300, w), max(380, h)), anchor=self)
        self.setGeometry(target)
        actual = self.geometry()
        self._on_geometry_finished(actual.x(), actual.y(), actual.width(), actual.height())
        self._queue_mirror()

    def _sync_settings_views(self):
        if self.settings_win:
            self.settings_win.content.sync_from_settings(self.settings)

    def _apply_visual_theme(self):
        s = self.settings
        p = self._palette = get_palette(s.theme)
        self.set_glass_style(p, s.opacity, s.corner_radius)
        self.set_drag_locked(s.pinned_lock_pos)
        self.setStyleSheet(build_stylesheet(p))
        glass_menu(self._menu, p)
        for control in [self.tab_seg, self.win_controls, self.input_shell, self.more_btn,
                        self.new_cat_drop, self.new_prio_drop]:
            control.set_palette(p)
        self.board_filter.apply_theme(p)
        self.todo_list_container.set_palette(p)
        for content in (self.inline_review,):
            if content:
                content.apply_theme(p)
        for win in (self.review_win, self.settings_win):
            if win:
                win.apply_theme(p, s.corner_radius)
        self.title_lbl.setFont(display_font(TYPO.large_title, 700, -0.5))
        self.date_lbl.setStyleSheet(
            f'color:{p.text_tertiary};font-size:{px(TYPO.caption)};padding-bottom:3px;'
        )
        self.empty_label.setStyleSheet(
            f'color:{p.text_tertiary};font-size:{px(TYPO.callout)};padding:48px 0;line-height:1.6;'
        )
        self.divider.setStyleSheet(
            f"color: {p.text_tertiary}; font-size: {px(TYPO.caption)}; "
            f"padding: {SPACE.md}px {SPACE.xs}px {SPACE.xs}px {SPACE.xs}px; background: transparent;"
        )
        self._update_layer_indicators()

    def _update_layer_indicators(self):
        s = self.settings
        idx = 0 if s.always_on_top else (2 if s.desktop_layer == 'below_icons' else 1)
        for i, action in enumerate(self._modes):
            action.setChecked(i == idx)
        self.status_badge.setText(('置顶悬浮', '图标上方', '图标下方')[idx])
        p = self._palette
        self.status_badge.setStyleSheet(
            f'color:{(p.accent, p.green, p.orange)[idx]};'
            f'font-size:{px(TYPO.caption)};font-weight:600;background:transparent;'
        )

    def _set_startup(self, enabled):
        launcher = self.app_root / '启动待办浮窗.vbs'
        cmd = f'"{sys.executable}"'
        if not getattr(sys, 'frozen', False):
            cmd = f'wscript.exe "{launcher}"' if launcher.exists() else f'{cmd} "{self.app_root / "main.py"}"'
        return set_launch_at_startup(enabled, 'AppleGlassDesktopTodo', cmd)

    def _on_settings_updated(self, s):
        prev = self.settings
        if isinstance(s, dict):
            s = AppSettings(**{**vars(prev), **s})
        s.pos_x, s.pos_y = prev.pos_x, prev.pos_y
        s.width, s.height = max(300, s.width), max(380, s.height)
        self.settings = s
        # 有外部副作用的开关必须先提交成功，再触发归档或系统动作。
        immediate = (s.launch_at_startup != prev.launch_at_startup or s.auto_archive_days != prev.auto_archive_days)
        if immediate and not self._flush_settings():
            return
        self._sync_settings_views()
        if prev.theme != s.theme:
            self._apply_visual_theme()
            self.refresh_all()
        else:
            self.set_glass_style(self._palette, s.opacity, s.corner_radius)
            self.set_drag_locked(s.pinned_lock_pos)
            if prev.corner_radius != s.corner_radius:
                for win in (self.settings_win, self.review_win):
                    if win:
                        win.set_glass_style(self._palette, 0.95, s.corner_radius)
        if prev.auto_archive_days != s.auto_archive_days:
            self.service.auto_archive(s.auto_archive_days)
        if (prev.always_on_top, prev.desktop_layer) != (s.always_on_top, s.desktop_layer):
            self._tray_hidden = False
            self._apply_win32_layer_and_backdrop()
        elif self._want_mirror():
            self._queue_mirror()
        else:
            self._apply_backdrop_now()
        if not immediate:
            self._save_timer.start(300)

    def _flush_settings(self):
        self._save_timer.stop()
        if not self.preferences.delta(self.settings):
            return True
        ok, reason = self.preferences.commit(self.settings, self._set_startup)
        if ok:
            if not self._backup_timer.isActive():
                self._backup_timer.start(2000)
            return True
        prev = self.settings
        self.settings = AppSettings(**vars(self.preferences.saved))
        self._sync_settings_views()
        self._apply_visual_theme()
        if prev.theme != self.settings.theme:
            self.refresh_all()
        if not self._collapsed and (prev.width, prev.height, prev.pos_x, prev.pos_y) != (
                self.settings.width, self.settings.height, self.settings.pos_x, self.settings.pos_y):
            self._apply_initial_geometry()
        self._apply_win32_layer_and_backdrop()
        self._show_error(reason)
        return False

    def _auto_backup(self):
        if self._closing or self._last_auto_check == datetime.now().date() or not self.db.has_unbacked_changes:
            return
        if self.backups.busy():
            self._backup_timer.start(2500)
        else:
            self._backup_date = datetime.now().date()
            self.backups.start('auto')

    def _backup_finished(self, kind, path):
        if self._closing:
            return
        if kind == 'auto':
            self._last_auto_check = self._backup_date
        else:
            self._notify('本地备份已校验完成。可从设置打开数据目录，查看 backups。')

    def _backup_failed(self, kind, reason):
        report('backup')
        if not self._closing:
            self._notify(f'备份失败：{reason}。请在设置中重新备份。')

    def _set_layer_preset(self, always_on_top, desktop_layer):
        updated = AppSettings(**vars(self.settings))
        updated.always_on_top, updated.desktop_layer = always_on_top, desktop_layer
        self._on_settings_updated(updated)
        if self._tray_hidden:
            self._toggle_show_hide()

    def _toggle_topmost_quick(self):
        self._set_layer_preset(not self.settings.always_on_top, 'above_icons')

    def _toggle_collapse(self, animate=True):
        if self._collapse_anim:
            self._collapse_anim.stop()
        g = self.geometry()
        if not self._collapsed:
            self._expanded_height = max(380, g.height())
            self.setMinimumHeight(46)
        else:
            # 展开时立刻露出内容，让它随窗口一起长出来；否则会先长出一条空白壳再突然跳出内容。
            self.body_widget.show()
        self._collapsed = not self._collapsed
        self.win_controls.set_collapsed(self._collapsed)
        target = fit_window(self, QRect(g.x(), g.y(), g.width(), 46 if self._collapsed else self._expanded_height), anchor=self)
        def finish():
            if not self._collapsed:
                self.setMinimumHeight(380)
                self.body_widget.show()
                self._refresh_visible_reviews()
            else:
                # 内容在收起过程中一直可见，缩到位后再隐藏，避免先消失再缩壳的空闪。
                self.body_widget.hide()
            self._apply_backdrop_now()
        if not animate or not self.isVisible():
            self.setGeometry(target)
            finish()
            return
        anim = self._collapse_anim = QPropertyAnimation(self, b'geometry', self)
        anim.setDuration(motion.ms(motion.MOVE))
        anim.setStartValue(g)
        anim.setEndValue(target)
        anim.setEasingCurve(motion.CURVE)
        anim.finished.connect(finish)
        anim.start()

    # 跨日和桌面壳层。用户主动隐藏与镜像意外失效是两个状态。
    @staticmethod
    def _today_label():
        now = datetime.now()
        return f'{now.month}/{now.day} {WEEKDAY_CN[now.weekday()]}'

    def _app_state_changed(self, state):
        if not self._closing and state == Qt.ApplicationState.ApplicationActive and datetime.now().date() != self._today:
            self._check_date()

    def _check_date(self):
        now = datetime.now()
        if now.date() != self._today:
            self._today = now.date()
            self.date_lbl.setText(self._today_label())
            self.notes.flush()
            self.service.auto_archive(self.settings.auto_archive_days)
            self._review_timer.stop()
            self.refresh_all()
            self._auto_backup()
        tomorrow = datetime.combine(now.date() + timedelta(days=1), datetime.min.time())
        self._day_timer.start(max(500, int((tomorrow.timestamp()-now.timestamp())*1000)+250))

    def showEvent(self, event):
        super().showEvent(event)
        if not self._win32_initialized:
            self._win32_initialized = True
            QTimer.singleShot(60, self._init_win32_hooks)

    def _init_win32_hooks(self):
        if self._closing or QApplication.platformName() != 'windows':
            return
        if IS_WINDOWS and self._hotkey_filter is None:
            if not register_global_hotkey(int(self.winId()), HOTKEY_ID, self.settings.hotkey):
                report('hotkey')
                self._notify('快捷键已被占用或不可用，仍可点击托盘图标呼出。')
            self._hotkey_filter = GlobalHotkeyFilter(self)
            QApplication.instance().installNativeEventFilter(self._hotkey_filter)
        self._apply_win32_layer_and_backdrop()

    def _want_mirror(self):
        return (not self._closing and not self._tray_hidden and not self.settings.always_on_top
                and self.settings.desktop_layer == 'below_icons')

    def _hide_desktop_mirror(self):
        self._watchdog_timer.stop()
        self._mirror_timer.stop()
        if self._desktop_mirror and self._desktop_mirror.isVisible():
            detach_lwa_child(int(self._desktop_mirror.winId()))
            self._desktop_mirror.hide()
            self._desktop_mirror.set_snapshot(QPixmap())

    def _queue_mirror(self):
        if self._want_mirror() and self._win32_initialized:
            self._mirror_timer.start(45)

    def _update_mirror(self):
        if self._want_mirror():
            self._apply_win32_layer_and_backdrop()

    def _sync_desktop_mirror(self):
        if not self._want_mirror():
            return False
        if not self._desktop_mirror:
            self._desktop_mirror = DesktopLayerMirror()
        mirror = self._desktop_mirror
        if self.inline_review and self.pages.currentIndex() == 1:
            self.inline_review.ensure_rows()
        mirror.resize(self.size())
        mirror.set_snapshot(self.render_opaque_snapshot())
        mirror.show()
        x, y, width, height = mirror_rect(self)
        return self._layer_ctrl.apply_below_icons(int(mirror.winId()),
            x_px=x, y_px=y, w_px=width, h_px=height,
            corner_radius_px=round(self.settings.corner_radius*self.devicePixelRatioF()), opacity=self.settings.opacity)

    def _apply_win32_layer_and_backdrop(self):
        if not self._win32_initialized or self._tray_hidden or self._closing:
            return
        if self._want_mirror():
            if self._sync_desktop_mirror():
                self.hide()
                self._watchdog_timer.start(5000)
                self._update_layer_indicators()
                return
            self.settings.desktop_layer = 'above_icons'
            self._sync_settings_views()
            self._save_timer.start(300)
            report('layer')
            self._notify('桌面挂载失败，已切回图标上方。')
        self._hide_desktop_mirror()
        if not self.isVisible():
            self.fade_show(duration=motion.STANDARD)
        if QApplication.platformName() == 'windows':
            self._layer_ctrl.apply_top_level(int(self.winId()), always_on_top=self.settings.always_on_top)
        self._apply_backdrop_now()
        self._update_layer_indicators()

    def _on_periodic_check(self):
        if self._want_mirror() and self._desktop_mirror and not self._layer_ctrl.is_mirror_alive(int(self._desktop_mirror.winId())):
            self._update_mirror()

    def _apply_backdrop_now(self):
        if not self._win32_initialized or self._layer_ctrl.is_below_icons or QApplication.platformName() != 'windows':
            return
        dpr = self.devicePixelRatioF()
        set_acrylic_backdrop(int(self.winId()), enabled=self.settings.acrylic_blur, dark=self._palette.is_dark,
            alpha=self.settings.opacity, corner_radius_px=round(self.settings.corner_radius*dpr),
            width_px=round(self.width()*dpr), height_px=round(self.height()*dpr))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.settings.acrylic_blur:
            self._apply_backdrop_now()

    def _notify(self, text):
        if not self._closing and self.tray.isVisible():
            self.tray.showMessage('桌面待办', text, QSystemTrayIcon.MessageIcon.Information, 3500)

    def _hide_to_tray(self):
        self._tray_hidden = True
        self._hide_desktop_mirror()
        self.hide()
        if self.inline_review:
            self.inline_review.release_rows()
        self.editing.flush()
        self.notes.flush()

    def _toggle_show_hide(self):
        if self.isVisible() or (self._desktop_mirror and self._desktop_mirror.isVisible()):
            self._hide_to_tray()
        else:
            self._tray_hidden = False
            self._apply_win32_layer_and_backdrop()
            self._refresh_visible_reviews()
            self._queue_mirror()

    def _bring_forward_to_edit(self):
        self._tray_hidden = False
        if self._layer_ctrl.is_below_icons:
            self._set_layer_preset(False, 'above_icons')
        if self._collapsed:
            self._toggle_collapse()
        self._show_window(self)
        self.tab_seg.set_current_index(0, animate=True, emit_signal=True)
        self.todo_input.setFocus()

    def _on_global_hotkey(self):
        if self.isVisible() and self.isActiveWindow():
            self._hide_to_tray()
        else:
            self._bring_forward_to_edit()

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._bring_forward_to_edit()

    def closeEvent(self, event):
        if not self._closing:
            event.ignore()
            self._hide_to_tray()
        else:
            event.accept()

    def _quit_app(self, *, restored=False):
        if self._closing:
            return
        if not restored:
            if not self.editing.flush() or not self.notes.flush():
                self._show_error('仍有草稿没有写入磁盘。请检查权限和空间后重试，程序暂不退出。')
                return
            if self._save_timer.isActive() and not self._flush_settings():
                return
            self._auto_backup()
        self._closing = True
        for timer in (self._day_timer, self._save_timer, self._backup_timer, self._review_timer, self._screen_timer):
            timer.stop()
        for panel in self.review_panels():
            panel.cancel_export()
        self.backups.finish()
        if self._hotkey_filter:
            QApplication.instance().removeNativeEventFilter(self._hotkey_filter)
            unregister_global_hotkey(int(self.winId()), HOTKEY_ID)
        self._hide_desktop_mirror()
        self.tray.hide()
        for win in (self.settings_win, self.review_win, self._desktop_mirror, self._edit_dialog):
            if win:
                win.hide()
        self.hide()
        self.db.close()
        QApplication.quit()
