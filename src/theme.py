"""Apple macOS / iOS design tokens and stylesheets (Light & Dark Glass).

颜色令牌集中在这里；字号、圆角、间距、行高来自 :mod:`ui.tokens`。
样式表只负责"形状 + 颜色 + 状态"，度量一律引用令牌，不再写魔法数字。
"""

from __future__ import annotations

from dataclasses import dataclass

from .ui.tokens import METRIC, RADIUS, SPACE, TYPO, px


@dataclass(frozen=True)
class ThemePalette:
    name: str
    is_dark: bool
    # Window glass base RGB (alpha controlled dynamically by opacity slider)
    bg_rgb: tuple[int, int, int]
    bg_top_highlight_rgba: tuple[int, int, int, int]
    border_outer_rgba: tuple[int, int, int, int]
    border_inner_rgba: tuple[int, int, int, int]
    # Surfaces
    surface: str
    surface_hover: str
    surface_strong: str
    input_bg: str
    input_border: str
    input_focus_border: str
    pill_bg: str
    pill_active_bg: str
    separator: str
    # iOS inset-grouped extras
    group_bg: str
    row_separator: str
    # Text
    text_primary: str
    text_secondary: str
    text_tertiary: str
    text_completed: str
    # Accents (Apple System Colors)
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str
    green: str
    orange: str
    red: str
    purple: str
    # Scrollbar
    scroll_thumb: str
    scroll_thumb_hover: str


LIGHT_PALETTE = ThemePalette(
    name="light",
    is_dark=False,
    bg_rgb=(247, 248, 251),
    bg_top_highlight_rgba=(255, 255, 255, 95),
    border_outer_rgba=(0, 0, 0, 26),
    border_inner_rgba=(255, 255, 255, 190),
    surface="rgba(255, 255, 255, 0.66)",
    surface_hover="rgba(255, 255, 255, 0.90)",
    surface_strong="rgba(255, 255, 255, 0.86)",
    input_bg="rgba(255, 255, 255, 0.78)",
    input_border="rgba(0, 0, 0, 0.09)",
    input_focus_border="#007AFF",
    pill_bg="rgba(118, 118, 128, 0.12)",
    pill_active_bg="rgba(255, 255, 255, 0.95)",
    separator="rgba(60, 60, 67, 0.10)",
    group_bg="rgba(255, 255, 255, 0.90)",
    row_separator="rgba(60, 60, 67, 0.14)",
    text_primary="#1D1D1F",
    text_secondary="#636366",
    text_tertiary="#8E8E93",
    text_completed="#AEAEB2",
    accent="#007AFF",
    accent_hover="#0066D6",
    accent_pressed="#0057BF",
    accent_soft="rgba(0, 122, 255, 0.13)",
    green="#34C759",
    orange="#FF9500",
    red="#FF3B30",
    purple="#AF52DE",
    scroll_thumb="rgba(0, 0, 0, 0.16)",
    scroll_thumb_hover="rgba(0, 0, 0, 0.30)",
)

DARK_PALETTE = ThemePalette(
    name="dark",
    is_dark=True,
    bg_rgb=(28, 28, 30),
    bg_top_highlight_rgba=(255, 255, 255, 24),
    border_outer_rgba=(0, 0, 0, 110),
    border_inner_rgba=(255, 255, 255, 38),
    surface="rgba(44, 44, 46, 0.68)",
    surface_hover="rgba(58, 58, 60, 0.86)",
    surface_strong="rgba(44, 44, 46, 0.90)",
    input_bg="rgba(44, 44, 46, 0.82)",
    input_border="rgba(255, 255, 255, 0.12)",
    input_focus_border="#0A84FF",
    pill_bg="rgba(118, 118, 128, 0.26)",
    pill_active_bg="rgba(99, 99, 102, 0.72)",
    separator="rgba(255, 255, 255, 0.09)",
    group_bg="rgba(58, 58, 60, 0.62)",
    row_separator="rgba(255, 255, 255, 0.11)",
    text_primary="#F5F5F7",
    text_secondary="#AEAEB2",
    text_tertiary="#8E8E93",
    text_completed="#636366",
    accent="#0A84FF",
    accent_hover="#409CFF",
    accent_pressed="#0063D1",
    accent_soft="rgba(10, 132, 255, 0.22)",
    green="#30D158",
    orange="#FF9F0A",
    red="#FF453A",
    purple="#BF5AF2",
    scroll_thumb="rgba(255, 255, 255, 0.20)",
    scroll_thumb_hover="rgba(255, 255, 255, 0.36)",
)


def get_palette(theme_name: str) -> ThemePalette:
    return DARK_PALETTE if theme_name == "dark" else LIGHT_PALETTE


# Windows 上没有 SF Pro / PingFang，实际落地是 Segoe UI Variable + 微软雅黑；
# 顺序按"先在就用得上"排列，避免留给系统猜。
FONT_FAMILY = ("'Segoe UI Variable Text', 'Segoe UI', 'Microsoft YaHei UI', "
               "'Microsoft YaHei', 'SF Pro Text', 'PingFang SC', sans-serif")
FONT_DISPLAY = ("'Segoe UI Variable Display', 'Segoe UI', 'Microsoft YaHei UI', "
                "'Microsoft YaHei', 'SF Pro Display', 'PingFang SC', sans-serif")


def display_font(size: float, weight: int = 700, tracking: float = -0.4):
    """返回带负字距的标题字体。

    中文大标题在 Windows 上会显得松散，收紧字距比换字体有效得多，
    这是 iOS 大标题质感的关键一步。返回的 QFont 由调用方 setFont。
    """
    from PyQt6.QtGui import QFont

    font = QFont()
    font.setFamilies([f.strip().strip("'") for f in FONT_DISPLAY.split(',')[:4]])
    font.setPixelSize(max(1, int(round(size))))
    font.setWeight(QFont.Weight(weight))
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, tracking)
    return font


def _menu_rules(p: ThemePalette) -> str:
    """圆角半透明菜单。弹出窗必须是无边框 + 透明底，圆角才会真正裁切。"""
    t = TYPO
    return f"""
    QMenu {{
        background: {'rgba(38, 38, 40, 0.97)' if p.is_dark else 'rgba(252, 252, 254, 0.98)'};
        border: 1px solid {p.input_border};
        border-radius: {px(RADIUS.row)};
        padding: 5px;
        color: {p.text_primary};
        font-size: {px(t.callout)};
    }}
    QMenu::item {{
        padding: 6px 20px 6px 12px;
        border-radius: {px(RADIUS.chip)};
        color: {p.text_primary};
    }}
    QMenu::item:selected {{
        background: {p.pill_bg};
        color: {p.text_primary};
    }}
    QMenu::item:disabled {{
        color: {p.text_tertiary};
    }}
    QMenu::separator {{
        height: 1px;
        background: {p.separator};
        margin: 4px 8px;
    }}
    QMenu::indicator {{
        width: 12px;
        height: 12px;
    }}
    """


def build_menu_stylesheet(p: ThemePalette) -> str:
    """脱离主窗口样式表的独立菜单（如托盘菜单）也要有同样的圆角外观。"""
    return _menu_rules(p)


def build_stylesheet(p: ThemePalette) -> str:
    """Generate clean Apple HIG inspired QSS for the application."""
    t = TYPO
    return f"""
    QWidget {{
        font-family: {FONT_FAMILY};
        color: {p.text_primary};
        selection-background-color: {p.accent};
        selection-color: #FFFFFF;
    }}

    QToolTip {{
        background: {'#2C2C2E' if p.is_dark else '#2C2C2E'};
        color: #FFFFFF;
        border: none;
        border-radius: {px(RADIUS.chip)};
        padding: 6px 9px;
        font-size: {px(t.caption)};
    }}

    QScrollArea {{
        background: transparent;
        border: none;
    }}
    QScrollArea > QWidget > QWidget {{
        background: transparent;
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 4px 1px 4px 1px;
    }}
    QScrollBar::handle:vertical {{
        background: {p.scroll_thumb};
        min-height: 28px;
        border-radius: {px(METRIC.scrollbar_thumb / 2)};
    }}
    QScrollBar::handle:vertical:hover {{
        background: {p.scroll_thumb_hover};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
        height: 0px;
    }}

    QScrollBar:horizontal {{
        background: transparent;
        height: 8px;
        margin: 1px 4px 1px 4px;
    }}
    QScrollBar::handle:horizontal {{
        background: {p.scroll_thumb};
        min-width: 28px;
        border-radius: {px(METRIC.scrollbar_thumb / 2)};
    }}
    QScrollBar::handle:horizontal:hover {{
        background: {p.scroll_thumb_hover};
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
        background: transparent;
        width: 0px;
    }}
    QScrollBar::corner {{
        background: transparent;
        border: none;
        width: 0px;
        height: 0px;
    }}

    QLineEdit {{
        background: {p.input_bg};
        border: 1px solid {p.input_border};
        border-radius: {px(RADIUS.control)};
        padding: 7px 11px;
        font-size: {px(t.body)};
        color: {p.text_primary};
    }}
    QLineEdit:hover {{
        border: 1px solid {p.separator};
    }}
    QLineEdit:focus {{
        border: 1.5px solid {p.input_focus_border};
        background: {p.surface_strong};
    }}
    QLineEdit:disabled {{
        color: {p.text_tertiary};
    }}

    QTextEdit, QPlainTextEdit {{
        background: {p.input_bg};
        border: 1px solid {p.input_border};
        border-radius: {px(RADIUS.control)};
        padding: 8px 10px;
        font-size: {px(t.callout)};
        color: {p.text_primary};
    }}
    QTextEdit:focus, QPlainTextEdit:focus {{
        border: 1.5px solid {p.input_focus_border};
    }}

    /* 输入胶囊：容器自己画圆角与描边，里面的输入框必须完全透明。 */
    QLineEdit#ShellField {{
        background: transparent;
        border: none;
        padding: 0px;
        font-size: {px(t.body)};
        color: {p.text_primary};
    }}
    QLineEdit#ShellField:focus {{
        background: transparent;
        border: none;
    }}
    QPushButton#ShellSend {{
        background: {p.accent};
        color: #FFFFFF;
        border: none;
        border-radius: 15px;
        font-size: {px(t.title)};
        font-weight: 500;
        padding-bottom: 2px;
    }}
    QPushButton#ShellSend:hover {{
        background: {p.accent_hover};
    }}
    QPushButton#ShellSend:pressed {{
        background: {p.accent_pressed};
        padding-top: 2px;
    }}

    QComboBox {{
        background: {p.input_bg};
        border: 1px solid {p.input_border};
        border-radius: {px(RADIUS.control)};
        padding: 4px 11px 4px 10px;
        font-size: {px(t.callout)};
        color: {p.text_primary};
    }}
    QComboBox:hover {{
        border: 1px solid {p.input_focus_border};
    }}
    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: top right;
        width: 16px;
        border: none;
    }}
    QComboBox::down-arrow {{
        width: 0px;
        height: 0px;
        border: none;
    }}
    QComboBox QAbstractItemView {{
        background: {'#2C2C2E' if p.is_dark else '#FFFFFF'};
        border: 1px solid {p.input_border};
        border-radius: {px(RADIUS.row)};
        padding: 4px;
        color: {p.text_primary};
        selection-background-color: {p.accent};
        selection-color: #FFFFFF;
        outline: none;
    }}

    QSpinBox {{
        background: {p.input_bg};
        border: 1px solid {p.input_border};
        border-radius: {px(RADIUS.control)};
        padding: 4px 8px;
        font-size: {px(t.callout)};
        color: {p.text_primary};
    }}
    QSpinBox:focus {{
        border: 1.5px solid {p.input_focus_border};
    }}

    QSlider::groove:horizontal {{
        height: 5px;
        background: {p.pill_bg};
        border-radius: 2px;
    }}
    QSlider::sub-page:horizontal {{
        background: {p.accent};
        border-radius: 2px;
    }}
    QSlider::handle:horizontal {{
        background: #FFFFFF;
        border: 1px solid rgba(0, 0, 0, 0.16);
        width: 16px;
        height: 16px;
        margin: -6px 0;
        border-radius: 8px;
    }}
    QSlider::handle:horizontal:hover {{
        border: 1.5px solid {p.accent};
    }}

    QCheckBox {{
        font-size: {px(t.callout)};
        color: {p.text_secondary};
        spacing: 7px;
    }}
    QCheckBox::indicator {{
        width: 16px;
        height: 16px;
        border-radius: {px(RADIUS.badge)};
        border: 1.4px solid {p.text_tertiary};
        background: transparent;
    }}
    QCheckBox::indicator:checked {{
        background: {p.accent};
        border-color: {p.accent};
    }}

    /* ---- 按钮：三种，全部带按下反馈 ------------------------------------ */
    QPushButton#PrimaryBtn {{
        background: {p.accent};
        color: #FFFFFF;
        border: none;
        border-radius: {px(RADIUS.row)};
        padding: 6px 14px;
        font-size: {px(t.callout)};
        font-weight: 600;
    }}
    QPushButton#PrimaryBtn:hover {{
        background: {p.accent_hover};
    }}
    QPushButton#PrimaryBtn:pressed {{
        background: {p.accent_pressed};
        padding-top: 7px;
        padding-bottom: 5px;
    }}
    QPushButton#PrimaryBtn:disabled {{
        background: {p.pill_bg};
        color: {p.text_tertiary};
    }}

    QPushButton#DangerBtn {{
        background: rgba(255, 59, 48, 0.12);
        color: {p.red};
        border: none;
        border-radius: {px(RADIUS.row)};
        padding: 6px 14px;
        font-size: {px(t.callout)};
        font-weight: 600;
    }}
    QPushButton#DangerBtn:hover {{
        background: {p.red};
        color: #FFFFFF;
    }}
    QPushButton#DangerBtn:pressed {{
        background: {p.red};
        color: #FFFFFF;
        padding-top: 7px;
        padding-bottom: 5px;
    }}

    QPushButton#SoftBtn {{
        background: {p.pill_bg};
        color: {p.text_primary};
        border: none;
        border-radius: {px(RADIUS.control)};
        padding: 5px 11px;
        font-size: {px(t.callout)};
        font-weight: 500;
    }}
    QPushButton#SoftBtn:hover {{
        background: {p.accent_soft};
        color: {p.accent};
    }}
    QPushButton#SoftBtn:pressed {{
        background: {p.accent_soft};
        color: {p.accent_pressed};
        padding-top: 6px;
        padding-bottom: 4px;
    }}
    QPushButton#SoftBtn:disabled {{
        color: {p.text_tertiary};
    }}

    QPushButton#AccentPillBtn {{
        background: {p.accent_soft};
        color: {p.accent};
        border: none;
        border-radius: {px(RADIUS.control)};
        padding: 5px 11px;
        font-size: {px(t.callout)};
        font-weight: 600;
    }}
    QPushButton#AccentPillBtn:hover {{
        background: {p.accent};
        color: #FFFFFF;
    }}
    QPushButton#AccentPillBtn:pressed {{
        background: {p.accent_pressed};
        color: #FFFFFF;
        padding-top: 6px;
        padding-bottom: 4px;
    }}

    QPushButton#IconBtn {{
        background: transparent;
        color: {p.text_secondary};
        border: none;
        border-radius: {px(RADIUS.chip)};
        padding: 4px 6px;
        font-size: {px(t.body)};
        font-weight: 600;
    }}
    QPushButton#IconBtn:hover {{
        background: {p.pill_bg};
        color: {p.text_primary};
    }}
    QPushButton#IconBtn:pressed {{
        background: {p.separator};
        color: {p.text_primary};
    }}
    QPushButton#IconBtn[active="true"] {{
        background: {p.accent_soft};
        color: {p.accent};
    }}

    /* 行内淡入的操作按钮：无边框、无底色，只靠图标本身 */
    QPushButton#RowAction {{
        background: transparent;
        color: {p.text_tertiary};
        border: none;
        border-radius: {px(RADIUS.chip)};
        padding: 0px;
        font-size: {px(t.body)};
    }}
    QPushButton#RowAction:hover {{
        background: {p.pill_bg};
        color: {p.text_primary};
    }}
    QPushButton#RowAction:pressed {{
        background: {p.separator};
        color: {p.accent};
    }}
    QPushButton#RowAction[danger="true"]:hover {{
        background: rgba(255, 59, 48, 0.14);
        color: {p.red};
    }}

    /* ---- 卡片与分组 ---------------------------------------------------- */
    QFrame#GlassCard {{
        background: {p.surface};
        border: 1px solid {p.separator};
        border-radius: {px(RADIUS.card)};
    }}

    QFrame#GroupCard {{
        background: {p.group_bg};
        border: 1px solid {p.separator};
        border-radius: {px(RADIUS.card)};
    }}

    QFrame#TodoCard {{
        background: transparent;
        border: none;
        border-radius: {px(RADIUS.row)};
    }}
    QFrame#TodoCard:hover {{
        background: {p.surface_hover};
    }}

    QFrame#StatCard {{
        background: {p.surface};
        border: 1px solid {p.separator};
        border-radius: {px(RADIUS.card)};
    }}

    /* ---- 内嵌分隔线：只在相邻行之间，节区首尾不画 ---------------------- */
    QFrame#RowSeparator {{
        background: {p.row_separator};
        border: none;
        max-height: 1px;
        min-height: 1px;
    }}

    {_menu_rules(p)}

    /* 圆角列表（回收站、旧版复盘等弹层内部） */
    QListWidget {{
        background: transparent;
        border: none;
        outline: none;
        font-size: {px(t.callout)};
        color: {p.text_primary};
    }}
    QListWidget::item {{
        padding: 8px 10px;
        border-radius: {px(RADIUS.chip)};
        color: {p.text_primary};
    }}
    QListWidget::item:hover {{
        background: {p.pill_bg};
    }}
    QListWidget::item:selected {{
        background: {p.accent_soft};
        color: {p.accent};
    }}
    QWidget#SheetBody {{
        background: transparent;
    }}

    QCalendarWidget QWidget {{
        alternate-background-color: {p.surface};
    }}
    QCalendarWidget QToolButton {{
        color: {p.text_primary};
        background: transparent;
        border-radius: {px(RADIUS.chip)};
        padding: 4px 8px;
        font-weight: 600;
    }}
    QCalendarWidget QToolButton:hover {{
        background: {p.pill_bg};
    }}
    QCalendarWidget QAbstractItemView {{
        background: {p.surface_strong};
        color: {p.text_primary};
        selection-background-color: {p.accent};
        selection-color: #FFFFFF;
        border-radius: {px(RADIUS.row)};
        outline: none;
    }}

    QProgressBar {{
        background: {p.pill_bg};
        border: none;
        border-radius: 3px;
        height: 6px;
        text-align: center;
    }}
    QProgressBar::chunk {{
        background: {p.accent};
        border-radius: 3px;
    }}
    """


__all__ = [
    "ThemePalette",
    "LIGHT_PALETTE",
    "DARK_PALETTE",
    "get_palette",
    "FONT_FAMILY",
    "FONT_DISPLAY",
    "display_font",
    "build_stylesheet",
    "build_menu_stylesheet",
    "SPACE",
    "RADIUS",
    "TYPO",
    "METRIC",
    "px",
]
