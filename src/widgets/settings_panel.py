"""Apple System Settings inspired configuration panel and standalone pop-out dialog."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..models import AppSettings
from ..theme import ThemePalette, build_stylesheet, display_font, get_palette
from ..ui.tokens import RADIUS, SPACE, TYPO, px
from .custom_controls import (
    AppleDropdownButton,
    AppleSegmentedControl,
    AppleSwitch,
    FramelessGlassWindow,
    WindowsCaptionButton,
)


class SettingsContentWidget(QWidget):
    """Reusable Apple-style Settings form usable both inline and inside a top-level window."""

    settings_changed = pyqtSignal(dict)
    size_preset_requested = pyqtSignal(int, int)
    archive_now_requested = pyqtSignal()
    maintenance_requested = pyqtSignal(str)

    def __init__(
        self,
        settings: AppSettings,
        db_path: Path,
        palette: ThemePalette,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._settings = AppSettings(**settings.__dict__)
        self._db_path = db_path
        self._palette = palette
        self._syncing = False
        self._size_dirty = False
        self._build_ui()
        self.apply_theme(palette)
        self.sync_from_settings(settings)

    def _make_card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        section = QWidget()
        sec_lay = QVBoxLayout(section)
        sec_lay.setContentsMargins(0, 0, 0, 0)
        sec_lay.setSpacing(6)

        lbl = QLabel(title)
        lbl.setObjectName("SectionHeader")
        sec_lay.addWidget(lbl)

        card = QFrame()
        card.setObjectName("GlassCard")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(13, 11, 13, 11)
        card_lay.setSpacing(10)
        sec_lay.addWidget(card)
        return section, card_lay

    def _make_row(self, title: str, subtitle: str, right_widget: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACE.md)
        # iOS 设置行靠"上下留白 + 内嵌分割线"分隔，不用给每行画卡片。
        row.setContentsMargins(0, SPACE.xs, 0, SPACE.xs)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(1)
        t_lbl = QLabel(title)
        t_lbl.setStyleSheet(
            f"font-size: {px(TYPO.headline)}; font-weight: 600; background: transparent;"
        )
        left.addWidget(t_lbl)
        if subtitle:
            s_lbl = QLabel(subtitle)
            s_lbl.setWordWrap(True)
            s_lbl.setObjectName("SubHint")
            left.addWidget(s_lbl)
        row.addLayout(left, 1)
        row.addWidget(right_widget, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

        body = QWidget()
        body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(2, 2, 10, 12)
        lay.setSpacing(12)
        scroll.setWidget(body)

        # ---- 1. 窗口层级与置顶 ----
        sec_layer, card_layer = self._make_card("窗口层级与桌面显示")

        self.topmost_switch = AppleSwitch(self._settings.always_on_top)
        self.topmost_switch.toggled.connect(self._on_topmost_toggled)
        card_layer.addLayout(
            self._make_row(
                "窗口置顶",
                "始终悬浮在所有应用上方；关闭后按桌面层级显示",
                self.topmost_switch,
            )
        )

        layer_lbl = QLabel("非置顶时的桌面图标层级")
        layer_lbl.setStyleSheet(f"font-size: {px(TYPO.headline)}; font-weight: 600; background: transparent;")
        card_layer.addWidget(layer_lbl)

        self.layer_seg = AppleSegmentedControl(["浮于图标上方", "浮于图标下方"])
        self.layer_seg.current_changed.connect(self._on_layer_changed)
        card_layer.addWidget(self.layer_seg)

        self.layer_status_hint = QLabel("")
        self.layer_status_hint.setWordWrap(True)
        self.layer_status_hint.setObjectName("LayerHint")
        card_layer.addWidget(self.layer_status_hint)

        self.lock_pos_switch = AppleSwitch(self._settings.pinned_lock_pos)
        self.lock_pos_switch.toggled.connect(self._on_lock_toggled)
        card_layer.addLayout(
            self._make_row("锁定窗口位置", "防止误拖动浮窗标题栏", self.lock_pos_switch)
        )
        lay.addWidget(sec_layer)

        # ---- 2. 外观与苹果玻璃质感 ----
        sec_look, card_look = self._make_card("外观与磨砂玻璃")

        self.theme_seg = AppleSegmentedControl(["浅色毛玻璃", "深色暗夜"])
        self.theme_seg.current_changed.connect(self._on_theme_changed)
        card_look.addWidget(self.theme_seg)

        # Opacity slider
        op_header = QHBoxLayout()
        op_title = QLabel("背景透明度")
        op_title.setStyleSheet(f"font-size: {px(TYPO.headline)}; font-weight: 600; background: transparent;")
        self.opacity_val_lbl = QLabel("88%")
        self.opacity_val_lbl.setObjectName("ValuePill")
        op_header.addWidget(op_title)
        op_header.addStretch()
        op_header.addWidget(self.opacity_val_lbl)
        card_look.addLayout(op_header)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(25, 100)
        self.opacity_slider.valueChanged.connect(self._on_opacity_changed)
        card_look.addWidget(self.opacity_slider)

        # Corner radius slider
        rad_header = QHBoxLayout()
        rad_title = QLabel("圆角弧度")
        rad_title.setStyleSheet(f"font-size: {px(TYPO.headline)}; font-weight: 600; background: transparent;")
        self.radius_val_lbl = QLabel("20 px")
        self.radius_val_lbl.setObjectName("ValuePill")
        rad_header.addWidget(rad_title)
        rad_header.addStretch()
        rad_header.addWidget(self.radius_val_lbl)
        card_look.addLayout(rad_header)

        self.radius_slider = QSlider(Qt.Orientation.Horizontal)
        self.radius_slider.setRange(8, 32)
        self.radius_slider.valueChanged.connect(self._on_radius_changed)
        card_look.addWidget(self.radius_slider)

        self.acrylic_switch = AppleSwitch(self._settings.acrylic_blur)
        self.acrylic_switch.toggled.connect(self._on_acrylic_toggled)
        card_look.addLayout(
            self._make_row(
                "Windows 11 背景模糊",
                "顶层模式启用系统磨砂模糊（位于图标下方时自动切换为纯透玻璃）",
                self.acrylic_switch,
            )
        )
        lay.addWidget(sec_look)

        # ---- 3. 尺寸调节 ----
        sec_size, card_size = self._make_card("窗口尺寸（也支持直接拖拉四边与四角）")

        spin_row = QHBoxLayout()
        spin_row.setSpacing(6)
        w_lbl = QLabel("宽")
        w_lbl.setObjectName("SubHint")
        self.width_spin = QSpinBox()
        self.width_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.width_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.width_spin.setRange(300, 960)
        self.width_spin.setSingleStep(10)
        self.width_spin.setSuffix(" px")
        self.width_spin.setMinimumWidth(68)

        h_lbl = QLabel("高")
        h_lbl.setObjectName("SubHint")
        self.height_spin = QSpinBox()
        self.height_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.height_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.height_spin.setRange(380, 1080)
        self.height_spin.setSingleStep(10)
        self.height_spin.setSuffix(" px")
        self.height_spin.setMinimumWidth(68)
        self.width_spin.valueChanged.connect(self._mark_size_dirty)
        self.height_spin.valueChanged.connect(self._mark_size_dirty)
        self.size_hint = QLabel()
        self.size_hint.setObjectName('SubHint')
        self.size_hint.setWordWrap(True)

        apply_size_btn = QPushButton("应用")
        apply_size_btn.setObjectName("AccentPillBtn")
        apply_size_btn.clicked.connect(self._on_apply_size)

        spin_row.addWidget(w_lbl)
        spin_row.addWidget(self.width_spin, 1)
        spin_row.addWidget(h_lbl)
        spin_row.addWidget(self.height_spin, 1)
        spin_row.addWidget(apply_size_btn)
        card_size.addLayout(spin_row)
        card_size.addWidget(self.size_hint)

        preset_grid = QGridLayout()
        preset_grid.setSpacing(6)
        presets = [
            ("紧凑 330×460", 330, 460),
            ("标准 388×580", 388, 580),
            ("宽敞 460×660", 460, 660),
            ("大屏 560×720", 560, 720),
        ]
        for idx, (label, pw, ph) in enumerate(presets):
            btn = QPushButton(label)
            btn.setObjectName("SoftBtn")
            btn.clicked.connect(lambda checked=False, w=pw, h=ph: self._apply_preset(w, h))
            preset_grid.addWidget(btn, idx // 2, idx % 2)
        card_size.addLayout(preset_grid)
        lay.addWidget(sec_size)

        # ---- 4. 数据库归档与系统 ----
        sec_sys, card_sys = self._make_card("数据库归档与系统集成")

        self.auto_archive_drop = AppleDropdownButton(self, align_right=True)
        self.auto_archive_drop.add_item("仅手动归档", 0)
        self.auto_archive_drop.add_item("次日自动归档", 1)
        self.auto_archive_drop.add_item("3天后自动归档", 3)
        self.auto_archive_drop.add_item("7天后自动归档", 7)
        self.auto_archive_drop.current_changed.connect(self._on_auto_archive_changed)
        card_sys.addLayout(
            self._make_row("自动归档", "自动将已完成事项转入 SQLite 归档", self.auto_archive_drop)
        )

        self.startup_switch = AppleSwitch(self._settings.launch_at_startup)
        self.startup_switch.toggled.connect(self._on_startup_toggled)
        card_sys.addLayout(
            self._make_row("开机自动启动", "登录 Windows 时静默启动待办浮窗", self.startup_switch)
        )

        hotkey_lbl = QLabel("全局快捷键: Ctrl + Alt + T（随时呼出或从桌面底层切回编辑）")
        hotkey_lbl.setWordWrap(True)
        hotkey_lbl.setObjectName("SubHint")
        card_sys.addWidget(hotkey_lbl)

        self.data_path_label = QLabel(f"当前数据文件：\n{self._db_path}")
        self.data_path_label.setObjectName("SubHint")
        self.data_path_label.setTextFormat(Qt.TextFormat.PlainText)
        self.data_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.data_path_label.setWordWrap(True)
        self.data_path_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        card_sys.addWidget(self.data_path_label)
        path_hint = QLabel('换了程序目录会打开另一份数据；看到空清单时，先核对路径，不要覆盖旧数据。')
        path_hint.setObjectName('SubHint')
        path_hint.setWordWrap(True)
        card_sys.addWidget(path_hint)

        db_row = QHBoxLayout()
        db_row.setSpacing(6)
        open_dir_btn = QPushButton("打开数据目录")
        open_dir_btn.setObjectName("SoftBtn")
        open_dir_btn.clicked.connect(self._open_data_dir)
        arch_btn = QPushButton("归档全部已完成")
        arch_btn.setObjectName("SoftBtn")
        arch_btn.clicked.connect(self.archive_now_requested.emit)
        db_row.addWidget(open_dir_btn, 1)
        db_row.addWidget(arch_btn, 1)
        card_sys.addLayout(db_row)
        safeguards = QHBoxLayout()
        for label, command in [('回收站', 'trash'), ('立即备份', 'backup'), ('恢复备份', 'restore')]:
            btn = QPushButton(label)
            btn.setObjectName('SoftBtn')
            btn.clicked.connect(lambda checked=False, op=command: self.maintenance_requested.emit(op))
            safeguards.addWidget(btn)
        card_sys.addLayout(safeguards)
        hint = QLabel('变更后每天最多自动备份一次，保留最近 7 份。恢复前会另外保存当前数据。')
        hint.setWordWrap(True)
        hint.setObjectName('SubHint')
        card_sys.addWidget(hint)

        lay.addWidget(sec_sys)
        lay.addStretch()

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.layer_seg.set_palette(palette)
        self.theme_seg.set_palette(palette)
        self.auto_archive_drop.set_palette(palette)
        self.topmost_switch.set_theme_colors(palette)
        self.lock_pos_switch.set_theme_colors(palette)
        self.acrylic_switch.set_theme_colors(palette)
        self.startup_switch.set_theme_colors(palette)

        for lbl in self.findChildren(QLabel, "SectionHeader"):
            lbl.setStyleSheet(
                f"color: {palette.text_secondary}; font-size: {px(TYPO.caption)}; font-weight: 600; "
                "padding-left: 4px; background: transparent;"
            )
        for lbl in self.findChildren(QLabel, "SubHint"):
            lbl.setStyleSheet(f"color: {palette.text_tertiary}; font-size: {px(TYPO.caption)}; background: transparent;")
        for lbl in self.findChildren(QLabel, "ValuePill"):
            lbl.setStyleSheet(
                f"color: {palette.accent}; background: {palette.accent_soft}; "
                f"border-radius: {px(RADIUS.badge)}; padding: 1px 7px; font-size: {px(TYPO.caption)}; font-weight: 700;"
            )
        self._refresh_layer_hint()

    def sync_from_settings(self, s: AppSettings) -> None:
        self._syncing = True
        self._settings = AppSettings(**s.__dict__)
        self.topmost_switch.setChecked(s.always_on_top, animate=False)
        self.layer_seg.set_current_index(1 if s.desktop_layer == "below_icons" else 0, animate=False)
        self.lock_pos_switch.setChecked(s.pinned_lock_pos, animate=False)
        self.theme_seg.set_current_index(1 if s.theme == "dark" else 0, animate=False)
        pct = int(round(s.opacity * 100))
        self.opacity_slider.setValue(pct)
        self.opacity_val_lbl.setText(f"{pct}%")
        self.radius_slider.setValue(s.corner_radius)
        self.radius_val_lbl.setText(f"{s.corner_radius} px")
        self.acrylic_switch.setChecked(s.acrylic_blur, animate=False)
        if not self._size_dirty:
            self.width_spin.setValue(s.width)
            self.height_spin.setValue(s.height)
        self._update_size_hint()
        idx = self.auto_archive_drop.find_data(s.auto_archive_days)
        if idx >= 0:
            self.auto_archive_drop.set_current_index(idx)
        self.startup_switch.setChecked(s.launch_at_startup, animate=False)
        self._refresh_layer_hint()
        self._baseline = vars(s).copy()
        self._syncing = False

    def _refresh_layer_hint(self) -> None:
        p = self._palette
        if self._settings.always_on_top:
            txt = "当前模式：置顶悬浮（始终位于所有应用与桌面图标上方）"
            color = p.accent
        elif self._settings.desktop_layer == "below_icons":
            txt = "当前模式：位于桌面图标下方（桌面图标会显示在浮窗上方；按 Ctrl+Alt+T 或点击系统托盘可随时切回上方编辑）"
            color = p.orange
        else:
            txt = "当前模式：非置顶 · 浮于桌面图标上方（Win+D 显示桌面时保持可见，会被其他打开的应用覆盖）"
            color = p.green
        self.layer_status_hint.setText(txt)
        self.layer_status_hint.setStyleSheet(
            f"color: {color}; font-size: {px(TYPO.caption)}; font-weight: 500; background: transparent;"
        )

    def _emit_change(self) -> None:
        if not self._syncing:
            delta = {k: v for k, v in vars(self._settings).items() if v != self._baseline[k]}
            if delta:
                self.settings_changed.emit(delta)

    def _on_topmost_toggled(self, checked: bool) -> None:
        self._settings.always_on_top = checked
        self._refresh_layer_hint()
        self._emit_change()

    def _on_layer_changed(self, idx: int) -> None:
        self._settings.desktop_layer = "below_icons" if idx == 1 else "above_icons"
        if idx == 1 and self._settings.always_on_top:
            # Automatically switch off topmost so below_icons takes effect immediately
            self._settings.always_on_top = False
            self.topmost_switch.setChecked(False, animate=True)
        self._refresh_layer_hint()
        self._emit_change()

    def _on_lock_toggled(self, checked: bool) -> None:
        self._settings.pinned_lock_pos = checked
        self._emit_change()

    def _on_theme_changed(self, idx: int) -> None:
        self._settings.theme = "dark" if idx == 1 else "light"
        self._emit_change()

    def _on_opacity_changed(self, value: int) -> None:
        self.opacity_val_lbl.setText(f"{value}%")
        self._settings.opacity = round(value / 100.0, 2)
        self._emit_change()

    def _on_radius_changed(self, value: int) -> None:
        self.radius_val_lbl.setText(f"{value} px")
        self._settings.corner_radius = int(value)
        self._emit_change()

    def _on_acrylic_toggled(self, checked: bool) -> None:
        self._settings.acrylic_blur = checked
        self._emit_change()

    def _mark_size_dirty(self, *_):
        if not self._syncing:
            self._size_dirty = (self.width_spin.value(), self.height_spin.value()) != (
                self._settings.width, self._settings.height)
            self._update_size_hint()

    def _update_size_hint(self):
        suffix = ' · 输入尚未应用' if self._size_dirty else ''
        self.size_hint.setText(f'当前尺寸：{self._settings.width} × {self._settings.height}{suffix}')

    def _on_apply_size(self) -> None:
        self.width_spin.interpretText()
        self.height_spin.interpretText()
        w, h = self.width_spin.value(), self.height_spin.value()
        self._size_dirty = False
        self.size_preset_requested.emit(w, h)

    def _apply_preset(self, w: int, h: int) -> None:
        self.width_spin.setValue(w)
        self.height_spin.setValue(h)
        self._on_apply_size()

    def _on_auto_archive_changed(self, _idx: int = 0) -> None:
        self._settings.auto_archive_days = int(self.auto_archive_drop.current_data())
        self._emit_change()

    def _on_startup_toggled(self, checked: bool) -> None:
        self._settings.launch_at_startup = checked
        self._emit_change()

    def _open_data_dir(self) -> None:
        self.maintenance_requested.emit('open_data')


class SettingsWindow(FramelessGlassWindow):
    """Standalone always-accessible Apple Settings window (also opens from System Tray)."""

    def __init__(
        self,
        settings: AppSettings,
        db_path: Path,
        palette: ThemePalette,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("偏好设置 · 待办浮窗")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Window
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.resize(430, 620)
        self.setMinimumSize(360, 480)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("偏好设置")
        title.setFont(display_font(TYPO.title, 700, -0.3))
        title.setStyleSheet("background: transparent;")
        self.close_btn = WindowsCaptionButton("close", self)
        self.close_btn.setToolTip("关闭设置")
        self.close_btn.clicked.connect(self.hide)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(self.close_btn)
        root.addLayout(header)

        self.content = SettingsContentWidget(settings, db_path, palette, self)
        root.addWidget(self.content, 1)

        self.apply_theme(palette, settings.corner_radius)

    def apply_theme(self, palette: ThemePalette, corner_radius: int = 20) -> None:
        self.set_glass_style(palette, 0.95, corner_radius)
        self.setStyleSheet(build_stylesheet(palette))
        self.close_btn.set_palette(palette)
        self.content.apply_theme(palette)
