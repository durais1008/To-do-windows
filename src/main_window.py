"""Main Apple-style floating desktop todo widget with Win11 24H2/25H2 mirror fix, smooth animations, and tray."""

from __future__ import annotations

import sys
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import (
    QAbstractNativeEventFilter,
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    Qt,
    QTimer,
)
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .database import TodoDatabase
from .models import CATEGORIES, PRIORITY_LABELS, AppSettings
from .theme import ThemePalette, build_stylesheet, get_palette
from .widgets.custom_controls import (
    AnimatedStackedWidget,
    AppleDropdownButton,
    AppleSegmentedControl,
    DesktopLayerMirror,
    FramelessGlassWindow,
    WindowsWindowControls,
)
from .widgets.review_panel import ReviewContentWidget, ReviewWindow
from .widgets.settings_panel import SettingsContentWidget, SettingsWindow
from .widgets.todo_row import PRIORITY_DOTS, EditTodoDialog, TodoRowWidget
from .win32_layer import (
    IS_WINDOWS,
    WM_HOTKEY,
    DesktopLayerController,
    detach_lwa_child,
    register_global_hotkey,
    set_acrylic_backdrop,
    set_launch_at_startup,
    unregister_global_hotkey,
)

HOTKEY_ID = 0x544F
WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def create_app_icon() -> QIcon:
    """Paint a crisp macOS Reminders-inspired rounded blue checkmark icon."""
    size = 64
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#007AFF"))
    p.drawRoundedRect(QRectF(4, 4, 56, 56), 16, 16)

    pen = QPen(
        QColor("#FFFFFF"),
        5.5,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    p.setPen(pen)
    p.drawLine(19, 33, 28, 42)
    p.drawLine(28, 42, 46, 22)
    p.end()
    return QIcon(pix)


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    """Listen for Win32 WM_HOTKEY events cleanly inside Qt's event loop."""

    def __init__(self, hotkey_id: int, callback):
        super().__init__()
        self._hotkey_id = hotkey_id
        self._callback = callback

    def nativeEventFilter(self, eventType, message):
        if IS_WINDOWS and eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == self._hotkey_id:
                    QTimer.singleShot(0, self._callback)
                    return True, 0
            except Exception:
                pass
        return False, 0


class FloatingTodoWindow(FramelessGlassWindow):
    """Frameless Apple-style desktop floating todo widget with Windows 11 controls & fluid animations."""

    def __init__(self, db: TodoDatabase, app_root: Path):
        super().__init__()
        self.db = db
        self.app_root = app_root
        self.settings: AppSettings = db.load_settings()
        self._palette: ThemePalette = get_palette(self.settings.theme)
        self._layer_ctrl = DesktopLayerController()
        self._desktop_mirror = DesktopLayerMirror()
        self._win32_initialized = False
        self._collapsed = False
        self._expanded_height = self.settings.height
        self._collapse_anim: Optional[QPropertyAnimation] = None
        self._hotkey_filter: Optional[GlobalHotkeyFilter] = None
        self._edit_dialog: Optional[EditTodoDialog] = None

        self.setWindowTitle("桌面待办 · Apple Glass Todo")
        self.setWindowIcon(create_app_icon())
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
        )
        self.setMinimumSize(300, 380)
        self._drag_header_height = 48

        if self.settings.auto_archive_days > 0:
            self.db.run_auto_archive(self.settings.auto_archive_days)

        self._build_ui()
        self._build_popout_windows()
        self._build_tray()
        self._apply_initial_geometry()
        self._apply_visual_theme()
        self.refresh_all()

        self.geometry_finished.connect(self._on_geometry_finished)

        self._watchdog_timer = QTimer(self)
        self._watchdog_timer.setInterval(5000)
        self._watchdog_timer.timeout.connect(self._on_periodic_check)
        self._watchdog_timer.start()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.root_layout = QVBoxLayout(self)
        self.root_layout.setContentsMargins(14, 12, 14, 11)
        self.root_layout.setSpacing(9)

        # ---- Header Bar (Draggable) ----
        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 0, 0)
        header.setSpacing(5)

        self.title_lbl = QLabel("待办清单")
        self.title_lbl.setStyleSheet("font-size: 14.5px; font-weight: 700; background: transparent;")
        self.date_lbl = QLabel(self._today_label())
        self.date_lbl.setObjectName("HeaderDate")
        header.addWidget(self.title_lbl)
        header.addWidget(self.date_lbl)
        header.addStretch(1)

        # Quick pin toggle button
        self.pin_btn = QPushButton("置顶")
        self.pin_btn.setObjectName("IconBtn")
        self.pin_btn.setStyleSheet("font-size: 11.5px; padding: 3px 7px;")
        self.pin_btn.setToolTip("一键切换 置顶 / 非置顶")
        self.pin_btn.clicked.connect(self._toggle_topmost_quick)
        header.addWidget(self.pin_btn)

        # Smooth animated Apple dropdown for layer selection
        self.layer_drop = AppleDropdownButton(self, fixed_prefix="层级", borderless=True, align_right=True)
        self.layer_drop.setToolTip("选择窗口置顶、浮于桌面图标上方或下方")
        self.layer_drop.add_item("窗口置顶（浮于所有应用上方）", "topmost", dot_color="#007AFF")
        self.layer_drop.add_item("非置顶 · 浮于桌面图标上方", "above_icons", dot_color="#34C759")
        self.layer_drop.add_item("非置顶 · 浮于桌面图标下方", "below_icons", dot_color="#FF9500")
        self.layer_drop.current_changed.connect(self._on_layer_drop_selected)
        header.addWidget(self.layer_drop)

        # Standard Windows 11 caption buttons (top-right: minimize to tray / collapse / close)
        self.win_controls = WindowsWindowControls(show_collapse=True, parent=self)
        self.win_controls.minimize_clicked.connect(self._hide_to_tray)
        self.win_controls.collapse_clicked.connect(self._toggle_collapse)
        self.win_controls.close_clicked.connect(self._quit_app)
        header.addWidget(self.win_controls)

        self.root_layout.addLayout(header)

        # ---- Collapsible Body Container ----
        self.body_widget = QWidget()
        self.body_layout = QVBoxLayout(self.body_widget)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(9)

        # Apple Segmented Tabs
        self.tab_seg = AppleSegmentedControl(["待办", "归档复盘", "设置"])
        self.tab_seg.current_changed.connect(self._on_tab_changed)
        self.body_layout.addWidget(self.tab_seg)

        # Smoothly animated slide + crossfade stacked pages
        self.pages = AnimatedStackedWidget()
        self.pages.addWidget(self._build_todo_page())

        self.inline_review = ReviewContentWidget(self.db, self._palette, compact=True, parent=self)
        self.inline_review.data_mutated.connect(self.refresh_all)
        self.inline_review.popout_requested.connect(self.open_review_window)
        self.inline_review.edit_todo_requested.connect(self._open_edit_dialog)
        self.pages.addWidget(self.inline_review)

        self.inline_settings = SettingsContentWidget(self.settings, self.db.db_path, self._palette, parent=self)
        self.inline_settings.settings_changed.connect(self._on_settings_updated)
        self.inline_settings.size_preset_requested.connect(self._apply_window_size)
        self.inline_settings.archive_now_requested.connect(self._archive_all_completed)
        self.pages.addWidget(self.inline_settings)

        self.body_layout.addWidget(self.pages, 1)

        # ---- Slim Footer Status Bar ----
        footer = QHBoxLayout()
        footer.setContentsMargins(2, 0, 2, 0)
        footer.setSpacing(6)

        self.status_badge = QPushButton("")
        self.status_badge.setObjectName("FooterBadge")
        self.status_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_badge.setToolTip("点击切换置顶 / 桌面图标层级")
        self.status_badge.clicked.connect(self.layer_drop._toggle_popup)
        footer.addWidget(self.status_badge)
        footer.addStretch()

        self.op_minus_btn = QPushButton("−")
        self.op_minus_btn.setObjectName("IconBtn")
        self.op_minus_btn.setFixedSize(22, 22)
        self.op_minus_btn.setToolTip("降低不透明度")
        self.op_minus_btn.clicked.connect(lambda: self._nudge_opacity(-0.08))

        self.op_label = QLabel("88%")
        self.op_label.setObjectName("FooterHint")
        self.op_label.setToolTip("当前透明度")

        self.op_plus_btn = QPushButton("+")
        self.op_plus_btn.setObjectName("IconBtn")
        self.op_plus_btn.setFixedSize(22, 22)
        self.op_plus_btn.setToolTip("提高不透明度")
        self.op_plus_btn.clicked.connect(lambda: self._nudge_opacity(0.08))

        self.quick_review_btn = QPushButton("复盘 ↗")
        self.quick_review_btn.setObjectName("IconBtn")
        self.quick_review_btn.setToolTip("打开独立归档与复盘窗口")
        self.quick_review_btn.clicked.connect(self.open_review_window)

        footer.addWidget(self.op_minus_btn)
        footer.addWidget(self.op_label)
        footer.addWidget(self.op_plus_btn)
        footer.addWidget(self.quick_review_btn)

        self.body_layout.addLayout(footer)
        self.root_layout.addWidget(self.body_widget, 1)

    def _build_todo_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        input_row = QHBoxLayout()
        input_row.setSpacing(6)
        self.todo_input = QLineEdit()
        self.todo_input.setPlaceholderText("输入待办事项，按 Enter 自动记录时间...")
        self.todo_input.returnPressed.connect(self._on_add_todo)
        input_row.addWidget(self.todo_input, 1)

        self.add_btn = QPushButton("＋")
        self.add_btn.setObjectName("PrimaryBtn")
        self.add_btn.setFixedSize(36, 36)
        self.add_btn.setToolTip("添加待办 (Enter)")
        self.add_btn.clicked.connect(self._on_add_todo)
        input_row.addWidget(self.add_btn)
        lay.addLayout(input_row)

        meta_bar = QHBoxLayout()
        meta_bar.setSpacing(6)

        self.new_cat_drop = AppleDropdownButton(self)
        for c in CATEGORIES:
            self.new_cat_drop.add_item(c, c)
        self.new_cat_drop.setToolTip("新待办分类")

        self.new_prio_drop = AppleDropdownButton(self)
        for k, v in PRIORITY_LABELS.items():
            self.new_prio_drop.add_item(v, k, dot_color=PRIORITY_DOTS[k])
        self.new_prio_drop.setToolTip("新待办优先级")

        self.archive_done_btn = QPushButton("归档已完成")
        self.archive_done_btn.setObjectName("AccentPillBtn")
        self.archive_done_btn.setFixedHeight(28)
        self.archive_done_btn.setToolTip("将所有已完成事项归档存入 SQLite 数据库以便复盘")
        self.archive_done_btn.clicked.connect(self._archive_all_completed)

        meta_bar.addWidget(self.new_cat_drop)
        meta_bar.addWidget(self.new_prio_drop)
        meta_bar.addStretch()
        meta_bar.addWidget(self.archive_done_btn)
        lay.addLayout(meta_bar)

        self.todo_scroll = QScrollArea()
        self.todo_scroll.setWidgetResizable(True)
        self.todo_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.todo_list_container = QWidget()
        self.todo_list_container.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self.todo_list_layout = QVBoxLayout(self.todo_list_container)
        self.todo_list_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.todo_list_layout.setContentsMargins(0, 2, 6, 6)
        self.todo_list_layout.setSpacing(6)
        self.todo_scroll.setWidget(self.todo_list_container)
        lay.addWidget(self.todo_scroll, 1)

        return page

    def _build_popout_windows(self) -> None:
        self.settings_win = SettingsWindow(self.settings, self.db.db_path, self._palette)
        self.settings_win.content.settings_changed.connect(self._on_settings_updated)
        self.settings_win.content.size_preset_requested.connect(self._apply_window_size)
        self.settings_win.content.archive_now_requested.connect(self._archive_all_completed)

        self.review_win = ReviewWindow(self.db, self._palette, self.settings.corner_radius)
        self.review_win.content.data_mutated.connect(self.refresh_all)
        self.review_win.content.edit_todo_requested.connect(self._open_edit_dialog)

    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(create_app_icon(), self)
        self.tray.setToolTip("桌面待办浮窗 (Ctrl+Alt+T 呼出)")
        self.tray.activated.connect(self._on_tray_activated)

        menu = QMenu()
        self.act_show_hide = menu.addAction("显示 / 隐藏浮窗")
        self.act_show_hide.triggered.connect(self._toggle_show_hide)

        self.act_quick_edit = menu.addAction("切回顶层快速编辑 (Ctrl+Alt+T)")
        self.act_quick_edit.triggered.connect(self._bring_forward_to_edit)

        menu.addSeparator()

        self.act_mode_topmost = QAction("窗口置顶", self, checkable=True)
        self.act_mode_topmost.triggered.connect(lambda: self._set_layer_preset(True, "above_icons"))
        menu.addAction(self.act_mode_topmost)

        self.act_mode_above = QAction("非置顶 · 浮于桌面图标上方", self, checkable=True)
        self.act_mode_above.triggered.connect(lambda: self._set_layer_preset(False, "above_icons"))
        menu.addAction(self.act_mode_above)

        self.act_mode_below = QAction("非置顶 · 浮于桌面图标下方", self, checkable=True)
        self.act_mode_below.triggered.connect(lambda: self._set_layer_preset(False, "below_icons"))
        menu.addAction(self.act_mode_below)

        menu.addSeparator()

        act_review = menu.addAction("打开归档与复盘中心...")
        act_review.triggered.connect(self.open_review_window)

        act_settings = menu.addAction("打开偏好设置...")
        act_settings.triggered.connect(self.open_settings_window)

        act_archive = menu.addAction("一键归档已完成事项")
        act_archive.triggered.connect(self._archive_all_completed)

        menu.addSeparator()

        act_quit = menu.addAction("退出程序")
        act_quit.triggered.connect(self._quit_app)

        self.tray.setContextMenu(menu)
        self.tray.show()

    # ------------------------------------------------------------------
    # Geometry, Lifecycle & Win32 Layering (Mirror Architecture)
    # ------------------------------------------------------------------
    def _apply_initial_geometry(self) -> None:
        w = max(300, self.settings.width)
        h = max(380, self.settings.height)
        self._expanded_height = h
        self.resize(w, h)

        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        if self.settings.pos_x is not None and self.settings.pos_y is not None:
            x = max(avail.left() - w + 80, min(avail.right() - 80, self.settings.pos_x))
            y = max(avail.top(), min(avail.bottom() - 80, self.settings.pos_y))
        else:
            x = avail.right() - w - 28
            y = avail.top() + 36
        self.move(x, y)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._win32_initialized:
            self._win32_initialized = True
            QTimer.singleShot(60, self._init_win32_hooks)

    def _init_win32_hooks(self) -> None:
        hwnd = int(self.winId())
        if IS_WINDOWS:
            register_global_hotkey(hwnd, HOTKEY_ID, self.settings.hotkey)
            if self._hotkey_filter is None:
                self._hotkey_filter = GlobalHotkeyFilter(HOTKEY_ID, self._on_global_hotkey)
                app = QApplication.instance()
                if app:
                    app.installNativeEventFilter(self._hotkey_filter)
        self._apply_win32_layer_and_backdrop()

    def _hide_desktop_mirror(self) -> None:
        if self._desktop_mirror.isVisible():
            detach_lwa_child(int(self._desktop_mirror.winId()))
            self._desktop_mirror.hide()

    def _sync_desktop_mirror(self) -> bool:
        """Render an opaque glass snapshot onto the dedicated LWA_ALPHA mirror below desktop icons."""
        self.update()
        pix = self.render_opaque_snapshot()
        self._desktop_mirror.resize(self.size())
        self._desktop_mirror.set_snapshot(pix)
        if not self._desktop_mirror.isVisible():
            self._desktop_mirror.show()

        dpr = self.devicePixelRatioF()
        g = self.geometry()
        ok = self._layer_ctrl.apply_below_icons(
            int(self._desktop_mirror.winId()),
            x_px=int(round(g.x() * dpr)),
            y_px=int(round(g.y() * dpr)),
            w_px=int(round(g.width() * dpr)),
            h_px=int(round(g.height() * dpr)),
            corner_radius_px=int(round(self.settings.corner_radius * dpr)),
            opacity=self.settings.opacity,
        )
        return ok

    def _apply_win32_layer_and_backdrop(self) -> None:
        if not self._win32_initialized:
            return
        main_hwnd = int(self.winId())
        want_below = (not self.settings.always_on_top) and (self.settings.desktop_layer == "below_icons")

        if want_below:
            ok = self._sync_desktop_mirror()
            if ok:
                # Hide the interactive top-level window cleanly WITHOUT touching its HWND/parent!
                if self.isVisible():
                    self.hide()
                self._update_layer_indicators()
                return

        # Top-level interactive mode (`topmost` or `above_icons`)
        self._hide_desktop_mirror()
        if not self.isVisible():
            self.fade_show(duration=165)
        self._layer_ctrl.apply_top_level(main_hwnd, always_on_top=self.settings.always_on_top)
        self._apply_backdrop_now()
        self.update()
        self._update_layer_indicators()

    def _apply_backdrop_now(self) -> None:
        if not IS_WINDOWS or not self._win32_initialized or self._layer_ctrl.is_below_icons:
            return
        hwnd = int(self.winId())
        dpr = self.devicePixelRatioF()
        set_acrylic_backdrop(
            hwnd,
            enabled=bool(self.settings.acrylic_blur),
            dark=self._palette.is_dark,
            alpha=self.settings.opacity,
            corner_radius_px=int(round(self.settings.corner_radius * dpr)),
            width_px=int(round(self.width() * dpr)),
            height_px=int(round(self.height() * dpr)),
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._win32_initialized and self.settings.acrylic_blur and not self._layer_ctrl.is_below_icons:
            self._apply_backdrop_now()

    def _on_geometry_finished(self, x: int, y: int, w: int, h: int) -> None:
        self.settings.pos_x = x
        self.settings.pos_y = y
        self.settings.width = w
        if not self._collapsed:
            self.settings.height = h
            self._expanded_height = h
        self.db.save_settings(self.settings)
        self._sync_settings_views()

    def _apply_window_size(self, w: int, h: int) -> None:
        self._collapsed = False
        self.body_widget.setVisible(True)
        self.win_controls.set_collapsed(False)
        self.setMinimumHeight(380)
        self._expanded_height = h
        self.resize(w, h)
        self.settings.width = w
        self.settings.height = h
        self.db.save_settings(self.settings)
        if self._layer_ctrl.is_below_icons:
            self._sync_desktop_mirror()
        else:
            self._apply_backdrop_now()

    def _on_periodic_check(self) -> None:
        self.date_lbl.setText(self._today_label())
        if IS_WINDOWS and self._win32_initialized and self._layer_ctrl.is_below_icons:
            if not self._layer_ctrl.is_mirror_alive(int(self._desktop_mirror.winId())):
                self._sync_desktop_mirror()

    # ------------------------------------------------------------------
    # Theme & Status Visuals
    # ------------------------------------------------------------------
    def _apply_visual_theme(self) -> None:
        self._palette = get_palette(self.settings.theme)
        p = self._palette

        self.set_glass_style(p, self.settings.opacity, self.settings.corner_radius)
        self.set_drag_locked(self.settings.pinned_lock_pos)
        self.setStyleSheet(build_stylesheet(p))

        self.tab_seg.set_palette(p)
        self.win_controls.set_palette(p)
        self.layer_drop.set_palette(p)
        self.new_cat_drop.set_palette(p)
        self.new_prio_drop.set_palette(p)
        self.date_lbl.setStyleSheet(f"color: {p.text_tertiary}; font-size: 11px; background: transparent;")
        self.op_label.setText(f"{int(round(self.settings.opacity * 100))}%")
        self.op_label.setStyleSheet(f"color: {p.text_tertiary}; font-size: 10.5px; background: transparent;")

        self.inline_review.apply_theme(p)
        self.inline_settings.apply_theme(p)
        self.settings_win.apply_theme(p, self.settings.corner_radius)
        self.review_win.apply_theme(p, self.settings.corner_radius)
        self._update_layer_indicators()
        self._apply_backdrop_now()

    def _update_layer_indicators(self) -> None:
        p = self._palette

        self.pin_btn.setProperty("active", self.settings.always_on_top)
        self.pin_btn.setText("已置顶" if self.settings.always_on_top else "未置顶")
        self.pin_btn.style().unpolish(self.pin_btn)
        self.pin_btn.style().polish(self.pin_btn)

        if self.settings.always_on_top:
            badge_text = "● 置顶悬浮"
            badge_color = p.accent
            self.layer_drop.set_current_index(0)
            self.act_mode_topmost.setChecked(True)
            self.act_mode_above.setChecked(False)
            self.act_mode_below.setChecked(False)
        elif self.settings.desktop_layer == "below_icons":
            badge_text = "● 图标下方（壁纸层）"
            badge_color = p.orange
            self.layer_drop.set_current_index(2)
            self.act_mode_topmost.setChecked(False)
            self.act_mode_above.setChecked(False)
            self.act_mode_below.setChecked(True)
        else:
            badge_text = "● 图标上方（非置顶）"
            badge_color = p.green
            self.layer_drop.set_current_index(1)
            self.act_mode_topmost.setChecked(False)
            self.act_mode_above.setChecked(True)
            self.act_mode_below.setChecked(False)

        self.status_badge.setText(badge_text)
        self.status_badge.setStyleSheet(
            f"color: {badge_color}; background: transparent; border: none; "
            "font-size: 11px; font-weight: 600; padding: 2px 4px;"
        )

    # ------------------------------------------------------------------
    # Data Refresh & Todo Operations
    # ------------------------------------------------------------------
    @staticmethod
    def _today_label() -> str:
        now = datetime.now()
        return f"{now.month}/{now.day} {WEEKDAY_CN[now.weekday()]}"

    def refresh_all(self) -> None:
        self._refresh_todo_list()
        counts = self.db.get_counts()
        self.tab_seg.set_labels([f"待办 ({counts['active']})", f"归档复盘 ({counts['archived']})", "设置"])

        if counts["completed"] > 0:
            self.archive_done_btn.setText(f"归档已完成 ({counts['completed']})")
            self.archive_done_btn.setVisible(True)
        else:
            self.archive_done_btn.setVisible(False)

        if self.pages.currentIndex() == 1:
            self.inline_review.refresh()
        if self.review_win.isVisible():
            self.review_win.content.refresh()
        if self._win32_initialized and self._layer_ctrl.is_below_icons:
            QTimer.singleShot(30, self._sync_desktop_mirror)

    def _refresh_todo_list(self) -> None:
        while self.todo_list_layout.count():
            child = self.todo_list_layout.takeAt(0)
            w = child.widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        p = self._palette
        active_items = self.db.list_todos(statuses=["active"])
        completed_items = self.db.list_todos(statuses=["completed"])

        if not active_items and not completed_items:
            empty = QLabel("✨ 此刻清净无事\n\n在上方输入文字按 Enter，自动记录时间\n完成后可一键归档入库，随时复盘")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(
                f"color: {p.text_tertiary}; font-size: 12.5px; line-height: 1.6; "
                "padding: 48px 16px; background: transparent;"
            )
            self.todo_list_layout.addWidget(empty)
            self.todo_list_layout.addStretch()
            return

        for item in active_items:
            self.todo_list_layout.addWidget(self._create_todo_row(item))

        if completed_items:
            divider = QLabel(f"已完成 · {len(completed_items)} 项（点击上方按钮可归档至数据库）")
            divider.setStyleSheet(
                f"color: {p.text_tertiary}; font-size: 10.5px; font-weight: 600; "
                "padding: 8px 4px 2px 4px; background: transparent;"
            )
            self.todo_list_layout.addWidget(divider)
            for item in completed_items:
                self.todo_list_layout.addWidget(self._create_todo_row(item))

        self.todo_list_layout.addStretch()

    def _create_todo_row(self, item) -> TodoRowWidget:
        row = TodoRowWidget(item, self._palette, compact=False, parent=self.todo_list_container)
        row.toggle_requested.connect(self._on_toggle_todo)
        row.inline_renamed.connect(self._on_inline_rename)
        row.edit_requested.connect(self._open_edit_dialog)
        row.archive_requested.connect(self._on_archive_todo)
        row.restore_requested.connect(self._on_restore_todo)
        row.delete_requested.connect(self._on_delete_todo)
        row.priority_changed.connect(self._on_priority_change)
        row.category_changed.connect(self._on_category_change)
        return row

    def _on_add_todo(self) -> None:
        text = self.todo_input.text().strip()
        if not text:
            return
        cat = self.new_cat_drop.current_text()
        prio = int(self.new_prio_drop.current_data())
        self.db.add_todo(text, category=cat, priority=prio)
        self.todo_input.clear()
        self.refresh_all()

    def _on_toggle_todo(self, todo_id: int) -> None:
        self.db.toggle_complete(todo_id)
        self.refresh_all()

    def _on_inline_rename(self, todo_id: int, new_title: str) -> None:
        self.db.update_todo(todo_id, title=new_title)
        self.refresh_all()

    def _on_archive_todo(self, todo_id: int) -> None:
        self.db.archive_todo(todo_id)
        self.refresh_all()

    def _on_restore_todo(self, todo_id: int) -> None:
        self.db.restore_todo(todo_id, to_status="active")
        self.refresh_all()

    def _on_delete_todo(self, todo_id: int) -> None:
        self.db.delete_todo(todo_id)
        self.refresh_all()

    def _on_priority_change(self, todo_id: int, prio: int) -> None:
        self.db.update_todo(todo_id, priority=prio)
        self.refresh_all()

    def _on_category_change(self, todo_id: int, cat: str) -> None:
        self.db.update_todo(todo_id, category=cat)
        self.refresh_all()

    def _archive_all_completed(self) -> None:
        count = self.db.archive_all_completed()
        self.refresh_all()
        if count > 0 and self.tray.isVisible():
            self.tray.showMessage(
                "已归档至数据库",
                f"已将 {count} 项已完成待办归档，可随时在「归档复盘」中回顾。",
                QSystemTrayIcon.MessageIcon.Information,
                2200,
            )

    def _open_edit_dialog(self, todo_id: int) -> None:
        item = self.db.get_todo(todo_id)
        if not item:
            return
        dlg = EditTodoDialog(item, self._palette)
        dlg.saved.connect(self._on_edit_dialog_saved)
        center = self.geometry().center()
        dlg.move(center.x() - dlg.width() // 2, max(40, center.y() - dlg.height() // 2))
        self._edit_dialog = dlg
        dlg.fade_show(duration=155)
        dlg.raise_()
        dlg.activateWindow()

    def _on_edit_dialog_saved(self, todo_id: int, title: str, note: str, category: str, priority: int) -> None:
        self.db.update_todo(todo_id, title=title, note=note, category=category, priority=priority)
        self.refresh_all()

    # ------------------------------------------------------------------
    # Settings, Layering & Animated Navigation
    # ------------------------------------------------------------------
    def _on_tab_changed(self, idx: int) -> None:
        if idx == 1:
            self.inline_review.refresh()
        elif idx == 2:
            self.inline_settings.sync_from_settings(self.settings)
        self.pages.set_current_index_animated(idx, animate=True)

    def _on_layer_drop_selected(self, idx: int) -> None:
        mode = self.layer_drop.current_data()
        if mode == "topmost":
            self._set_layer_preset(True, "above_icons")
        elif mode == "below_icons":
            self._set_layer_preset(False, "below_icons")
        else:
            self._set_layer_preset(False, "above_icons")

    def _sync_settings_views(self) -> None:
        self.inline_settings.sync_from_settings(self.settings)
        self.settings_win.content.sync_from_settings(self.settings)

    def _on_settings_updated(self, new_settings: AppSettings) -> None:
        prev_layer_sig = (self.settings.always_on_top, self.settings.desktop_layer)
        prev_startup = self.settings.launch_at_startup
        prev_theme = self.settings.theme

        new_settings.pos_x = self.settings.pos_x
        new_settings.pos_y = self.settings.pos_y
        self.settings = new_settings
        self.db.save_settings(self.settings)

        self._sync_settings_views()

        if prev_theme != self.settings.theme:
            self._apply_visual_theme()
            self.refresh_all()
        else:
            self.set_glass_style(self._palette, self.settings.opacity, self.settings.corner_radius)
            self.set_drag_locked(self.settings.pinned_lock_pos)
            self.op_label.setText(f"{int(round(self.settings.opacity * 100))}%")
            self.settings_win.apply_theme(self._palette, self.settings.corner_radius)
            self.review_win.apply_theme(self._palette, self.settings.corner_radius)

        if prev_layer_sig != (self.settings.always_on_top, self.settings.desktop_layer):
            self._apply_win32_layer_and_backdrop()
            if not self.settings.always_on_top and self.settings.desktop_layer == "below_icons":
                self.tray.showMessage(
                    "已嵌入桌面图标下方",
                    "浮窗现已显示在桌面图标下方。按 Ctrl+Alt+T 或点击系统托盘可随时切回上方编辑。",
                    QSystemTrayIcon.MessageIcon.Information,
                    3000,
                )
        else:
            if self._layer_ctrl.is_below_icons:
                self._sync_desktop_mirror()
            else:
                self._apply_backdrop_now()
            self._update_layer_indicators()

        if prev_startup != self.settings.launch_at_startup:
            if getattr(sys, "frozen", False):
                cmd = f'"{sys.executable}"'
            else:
                vbs_launcher = self.app_root / "启动待办浮窗.vbs"
                if vbs_launcher.exists():
                    cmd = f'wscript.exe "{vbs_launcher}"'
                else:
                    cmd = f'"{sys.executable}" "{self.app_root / "main.py"}"'
            set_launch_at_startup(self.settings.launch_at_startup, "AppleGlassDesktopTodo", cmd)

    def _set_layer_preset(self, always_on_top: bool, desktop_layer: str) -> None:
        updated = AppSettings(**self.settings.__dict__)
        updated.always_on_top = always_on_top
        updated.desktop_layer = desktop_layer
        self._on_settings_updated(updated)

    def _toggle_topmost_quick(self) -> None:
        self._set_layer_preset(not self.settings.always_on_top, "above_icons")

    def _nudge_opacity(self, delta: float) -> None:
        updated = AppSettings(**self.settings.__dict__)
        updated.opacity = round(max(0.25, min(1.0, self.settings.opacity + delta)), 2)
        self._on_settings_updated(updated)

    def _toggle_collapse(self, animate: bool = True) -> None:
        if self._collapse_anim:
            self._collapse_anim.stop()

        g = self.geometry()
        if not self._collapsed:
            self._expanded_height = max(380, g.height())
            self._collapsed = True
            self.win_controls.set_collapsed(True)
            self.body_widget.setVisible(False)
            self.setMinimumHeight(46)
            target_geo = QRect(g.x(), g.y(), g.width(), 46)
        else:
            self._collapsed = False
            self.win_controls.set_collapsed(False)
            target_h = max(380, self._expanded_height)
            target_geo = QRect(g.x(), g.y(), g.width(), target_h)

        if not animate or not self.isVisible():
            self.setGeometry(target_geo)
            if not self._collapsed:
                self.setMinimumHeight(380)
                self.body_widget.setVisible(True)
            self._apply_backdrop_now()
            return

        anim = QPropertyAnimation(self, b"geometry", self)
        anim.setDuration(220)
        anim.setStartValue(g)
        anim.setEndValue(target_geo)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _finish():
            if not self._collapsed:
                self.setMinimumHeight(380)
                self.body_widget.setVisible(True)
            self._apply_backdrop_now()

        anim.finished.connect(_finish)
        self._collapse_anim = anim
        anim.start()

    def _hide_to_tray(self) -> None:
        self._hide_desktop_mirror()
        self.hide()

    def _toggle_show_hide(self) -> None:
        if self.isVisible() or self._desktop_mirror.isVisible():
            self._hide_to_tray()
        else:
            self._apply_win32_layer_and_backdrop()
            if not self._layer_ctrl.is_below_icons:
                self.raise_()
                self.activateWindow()

    def _bring_forward_to_edit(self) -> None:
        if self._layer_ctrl.is_below_icons:
            self._set_layer_preset(False, "above_icons")
        if self._collapsed:
            self._toggle_collapse(animate=True)
        if not self.isVisible():
            self.fade_show(duration=165)
        self.raise_()
        self.activateWindow()
        self.tab_seg.set_current_index(0, animate=True, emit_signal=True)
        self.todo_input.setFocus()

    def _on_global_hotkey(self) -> None:
        if self._layer_ctrl.is_below_icons:
            self._bring_forward_to_edit()
        elif not self.isVisible():
            self._bring_forward_to_edit()
        elif self.isActiveWindow():
            self._hide_to_tray()
        else:
            self._bring_forward_to_edit()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._bring_forward_to_edit()

    def open_review_window(self) -> None:
        self.review_win.content.refresh()
        if not self.review_win.isVisible():
            self.review_win.fade_show(duration=165)
        self.review_win.raise_()
        self.review_win.activateWindow()

    def open_settings_window(self) -> None:
        self.settings_win.content.sync_from_settings(self.settings)
        if not self.settings_win.isVisible():
            self.settings_win.fade_show(duration=165)
        self.settings_win.raise_()
        self.settings_win.activateWindow()

    def _quit_app(self) -> None:
        if IS_WINDOWS and self._win32_initialized:
            unregister_global_hotkey(int(self.winId()), HOTKEY_ID)
        self._hide_desktop_mirror()
        self._desktop_mirror.close()
        self.tray.hide()
        self.settings_win.close()
        self.review_win.close()
        self.db.close()
        QApplication.quit()
