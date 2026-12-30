"""Apple macOS Sonoma / Sequoia design tokens and stylesheets (Light & Dark Glass)."""

from __future__ import annotations

from dataclasses import dataclass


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
    # Text
    text_primary: str
    text_secondary: str
    text_tertiary: str
    text_completed: str
    # Accents (Apple System Colors)
    accent: str
    accent_hover: str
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
    text_primary="#1D1D1F",
    text_secondary="#636366",
    text_tertiary="#8E8E93",
    text_completed="#AEAEB2",
    accent="#007AFF",
    accent_hover="#0066D6",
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
    text_primary="#F5F5F7",
    text_secondary="#AEAEB2",
    text_tertiary="#8E8E93",
    text_completed="#636366",
    accent="#0A84FF",
    accent_hover="#409CFF",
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


FONT_FAMILY = "'SF Pro Text', 'SF Pro Display', 'PingFang SC', 'Segoe UI Variable Text', 'Microsoft YaHei UI', sans-serif"


def build_stylesheet(p: ThemePalette) -> str:
    """Generate clean Apple HIG inspired QSS for the application."""
    return f"""
    QWidget {{
        font-family: {FONT_FAMILY};
        color: {p.text_primary};
        selection-background-color: {p.accent};
        selection-color: #FFFFFF;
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
        width: 6px;
        margin: 4px 1px 4px 1px;
    }}
    QScrollBar::handle:vertical {{
        background: {p.scroll_thumb};
        min-height: 28px;
        border-radius: 3px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {p.scroll_thumb_hover};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
        height: 0px;
    }}

    QLineEdit {{
        background: {p.input_bg};
        border: 1px solid {p.input_border};
        border-radius: 12px;
        padding: 8px 12px;
        font-size: 13px;
        color: {p.text_primary};
    }}
    QLineEdit:focus {{
        border: 1.5px solid {p.input_focus_border};
    }}

    QTextEdit, QPlainTextEdit {{
        background: {p.input_bg};
        border: 1px solid {p.input_border};
        border-radius: 12px;
        padding: 8px 10px;
        font-size: 12.5px;
        color: {p.text_primary};
    }}
    QTextEdit:focus, QPlainTextEdit:focus {{
        border: 1.5px solid {p.input_focus_border};
    }}

    QComboBox {{
        background: {p.input_bg};
        border: 1px solid {p.input_border};
        border-radius: 9px;
        padding: 4px 12px 4px 10px;
        font-size: 12px;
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
        border-radius: 10px;
        padding: 4px;
        color: {p.text_primary};
        selection-background-color: {p.accent};
        selection-color: #FFFFFF;
        outline: none;
    }}

    QSpinBox {{
        background: {p.input_bg};
        border: 1px solid {p.input_border};
        border-radius: 9px;
        padding: 4px 8px;
        font-size: 12.5px;
        color: {p.text_primary};
    }}
    QSpinBox:focus {{
        border: 1.5px solid {p.input_focus_border};
    }}

    QSlider::groove:horizontal {{
        height: 5px;
        background: {p.pill_bg};
        border-radius: 2.5px;
    }}
    QSlider::sub-page:horizontal {{
        background: {p.accent};
        border-radius: 2.5px;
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

    QPushButton#PrimaryBtn {{
        background: {p.accent};
        color: #FFFFFF;
        border: none;
        border-radius: 10px;
        padding: 6px 14px;
        font-size: 12.5px;
        font-weight: 600;
    }}
    QPushButton#PrimaryBtn:hover {{
        background: {p.accent_hover};
    }}

    QPushButton#SoftBtn {{
        background: {p.pill_bg};
        color: {p.text_primary};
        border: none;
        border-radius: 9px;
        padding: 5px 11px;
        font-size: 12px;
        font-weight: 500;
    }}
    QPushButton#SoftBtn:hover {{
        background: {p.accent_soft};
        color: {p.accent};
    }}

    QPushButton#AccentPillBtn {{
        background: {p.accent_soft};
        color: {p.accent};
        border: none;
        border-radius: 9px;
        padding: 5px 11px;
        font-size: 12px;
        font-weight: 600;
    }}
    QPushButton#AccentPillBtn:hover {{
        background: {p.accent};
        color: #FFFFFF;
    }}

    QPushButton#IconBtn {{
        background: transparent;
        color: {p.text_secondary};
        border: none;
        border-radius: 8px;
        padding: 4px 6px;
        font-size: 13px;
        font-weight: 600;
    }}
    QPushButton#IconBtn:hover {{
        background: {p.pill_bg};
        color: {p.text_primary};
    }}
    QPushButton#IconBtn[active="true"] {{
        background: {p.accent_soft};
        color: {p.accent};
    }}

    QFrame#GlassCard {{
        background: {p.surface};
        border: 1px solid {p.separator};
        border-radius: 14px;
    }}

    QFrame#TodoCard {{
        background: {p.surface};
        border: 1px solid {p.separator};
        border-radius: 13px;
    }}
    QFrame#TodoCard:hover {{
        background: {p.surface_hover};
    }}

    QFrame#StatCard {{
        background: {p.surface};
        border: 1px solid {p.separator};
        border-radius: 13px;
    }}

    QMenu {{
        background: {'rgba(38, 38, 40, 0.96)' if p.is_dark else 'rgba(252, 252, 254, 0.97)'};
        border: 1px solid {p.input_border};
        border-radius: 12px;
        padding: 5px;
        color: {p.text_primary};
        font-size: 12.5px;
    }}
    QMenu::item {{
        padding: 6px 20px 6px 12px;
        border-radius: 7px;
    }}
    QMenu::item:selected {{
        background: {p.accent};
        color: #FFFFFF;
    }}
    QMenu::separator {{
        height: 1px;
        background: {p.separator};
        margin: 4px 8px;
    }}

    QCalendarWidget QWidget {{
        alternate-background-color: {p.surface};
    }}
    QCalendarWidget QToolButton {{
        color: {p.text_primary};
        background: transparent;
        border-radius: 6px;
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
        border-radius: 10px;
        outline: none;
    }}
    """
