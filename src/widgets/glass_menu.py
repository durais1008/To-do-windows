"""圆角玻璃浮层菜单。

QMenu 默认是一个不透明的直角系统窗口，QSS 里的 border-radius 只会画在方框里面。
加上无边框 + 透明背景后才真正按圆角裁切，和下拉浮层、卡片保持同一套外观。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QMenu

from ..theme import ThemePalette, build_menu_stylesheet


def glass_menu(menu: QMenu, palette: ThemePalette) -> QMenu:
    """就地改造一个 QMenu 并返回它，方便链式使用。"""
    flags = menu.windowFlags()
    menu.setWindowFlags(flags | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    menu.setStyleSheet(build_menu_stylesheet(palette))
    return menu


__all__ = ["glass_menu"]
