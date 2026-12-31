"""颜色工具：把令牌字符串安全地转成 QColor。

调色板里的颜色是给 QSS 用的字符串（``rgba(r, g, b, a)`` / ``#RRGGBB``），
自绘控件要拿来画，就必须先解析。集中在���里，避免各处各写一遍、也避免
``QColor('rgba(...)')`` 在中文/不同 Qt 版本下解析不一致。
"""

from __future__ import annotations

import re

from PyQt6.QtGui import QColor

_RGBA = re.compile(
    r"rgba?\(\s*([\d.]+)\s*[, ]\s*([\d.]+)\s*[, ]\s*([\d.]+)\s*(?:[,/]\s*([\d.]+)\s*)?\)",
    re.IGNORECASE,
)


def parse(value, fallback=(0, 0, 0, 255)) -> QColor:
    """解析颜色令牌；无法解析时回落到 fallback，不抛异常。"""
    if isinstance(value, QColor):
        return QColor(value)
    if isinstance(value, (tuple, list)) and len(value) == 4:
        return QColor(int(value[0]), int(value[1]), int(value[2]), int(value[3]))
    text = str(value).strip()
    match = _RGBA.match(text)
    if match:
        r, g, b = (int(round(float(match.group(i)))) for i in (1, 2, 3))
        raw_alpha = match.group(4)
        alpha = int(round(float(raw_alpha) * 255)) if raw_alpha is not None else 255
        return QColor(max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)),
                      max(0, min(255, alpha)))
    color = QColor(text)
    return color if color.isValid() else QColor(*fallback)


__all__ = ["parse"]
