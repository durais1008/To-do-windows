"""iOS / macOS 设计令牌：字号、间距、圆角、行高。

控件和样式表只从这里取值，不再各自写魔法数字。
颜色令牌由 ``theme.ThemePalette`` 提供（明暗两套调色板），此处只管度量。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TypeScale:
    """字号阶梯（逻辑像素），对齐 iOS HIG 的 Text Styles。"""

    large_title: float = 21.0   # 窗口主标题
    title: float = 17.0         # 页面标题 / 统计大数字
    headline: float = 14.0      # 卡片标题、行主文字
    body: float = 13.0          # 正文、输入框
    callout: float = 12.0       # 次级正文
    subhead: float = 11.5       # 说明文字
    caption: float = 11.0       # 辅助说明
    micro: float = 10.0         # 时间戳等元信息


@dataclass(frozen=True)
class Spacing:
    """间距阶梯。4 的倍数为基准，允许 6/9 这类半档用于紧凑行。"""

    xxs: int = 2
    xs: int = 4
    sm: int = 6
    md: int = 9
    lg: int = 12
    xl: int = 16
    xxl: int = 22


@dataclass(frozen=True)
class Radii:
    """圆角阶梯。窗口 > 卡片 > 控件 > chip，形成稳定的层级递减。"""

    window: int = 20
    card: int = 16
    row: int = 10
    control: int = 9
    chip: int = 7
    badge: int = 5


@dataclass(frozen=True)
class Metrics:
    """固定尺寸。行高与控件高统一，保证「标签左、控件右」能对齐。"""

    row_height: int = 52
    row_height_compact: int = 46
    control_height: int = 30
    control_height_small: int = 26
    input_height: int = 38
    caption_height: int = 32
    header_drag_height: int = 48
    scrollbar_thumb: int = 6

    # 组内内嵌分隔线：左右各留出的缩进，让分隔线从内容起始处开始。
    separator_inset: int = 14


TYPO = TypeScale()
SPACE = Spacing()
RADIUS = Radii()
METRIC = Metrics()


def px(value: float) -> str:
    """把令牌数值写成 QSS 可用的像素串，整数值不带小数点。"""
    return f"{int(value)}px" if float(value).is_integer() else f"{value:g}px"


def resize_grip_offset(width: int) -> int:
    """右下角缩放手势的基准偏移，随窗口宽度收敛，避免小窗时贴边。"""
    return max(6, min(10, width // 60))


__all__ = [
    "TYPO",
    "SPACE",
    "RADIUS",
    "METRIC",
    "TypeScale",
    "Spacing",
    "Radii",
    "Metrics",
    "px",
    "resize_grip_offset",
]
