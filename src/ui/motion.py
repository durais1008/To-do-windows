"""统一动效规范：一条曲线、三档时长、系统减弱动画兜底。

参考 ``截图工具/docs/UI设计与动效规范.md``：全项目只有一条减速曲线
``cubic-bezier(.22, 1, .36, 1)``，Qt 侧用 ``OutQuint`` 近似它。
时长按「变化的距离」分三档，不按控件类型随手写。

控件里不要直接写数字，一律引用 ``INSTANT`` / ``STANDARD`` / ``MOVE``，
再用 ``ms()`` 取实际时长——系统关闭动画时会自动退化为 0（瞬时生效）。
"""

from __future__ import annotations

import sys

from PyQt6.QtCore import QAbstractAnimation, QEasingCurve, QObject, QPropertyAnimation
from PyQt6.QtGui import QColor

# ---- 三档时长 ---------------------------------------------------------------
INSTANT = 120    # 只有颜色 / 底色变化，元素不动
STANDARD = 180   # 绝大多数交互：颜色 + 轻微位移
MOVE = 260       # 元素真的在屏幕上移动（滑块、展开、收起）

# ---- 唯一曲线 ---------------------------------------------------------------
CURVE = QEasingCurve.Type.OutQuint

_SPI_GETCLIENTAREAANIMATION = 0x1042
_reduced: bool | None = None


def motion_enabled(force: bool | None = None) -> bool:
    """系统是否允许播放动画。

    Windows 上读「显示动画」开关（无障碍设置），尊重用户偏好；
    结果缓存一次，避免每次交互都进一次系统调用。
    """
    global _reduced
    if force is not None:
        _reduced = not force
    if _reduced is None:
        _reduced = not _query_system()
    return not _reduced


def _query_system() -> bool:
    if sys.platform != 'win32':
        return True
    try:
        import ctypes

        enabled = ctypes.c_int(1)
        ok = ctypes.windll.user32.SystemParametersInfoW(
            _SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0
        )
        return bool(enabled.value) if ok else True
    except Exception:
        return True


def ms(duration: int) -> int:
    """按系统设置折算实际动画时长；关闭动画时返回 0（Qt 会直接跳到终值）。"""
    return duration if motion_enabled() else 0


def duration_for(has_movement: bool) -> int:
    """按「是否真的发生位移」选档位，拿不准时用 STANDARD。"""
    return ms(MOVE if has_movement else STANDARD)


def mix(start: QColor, end: QColor, t: float) -> QColor:
    """颜色线性插值，t 会被裁剪到 [0, 1]。用于渐变而非分档跳变。"""
    k = max(0.0, min(1.0, float(t)))
    return QColor(
        int(round(start.red() + (end.red() - start.red()) * k)),
        int(round(start.green() + (end.green() - start.green()) * k)),
        int(round(start.blue() + (end.blue() - start.blue()) * k)),
        int(round(start.alpha() + (end.alpha() - start.alpha()) * k)),
    )


def with_alpha(color: QColor, alpha: int) -> QColor:
    return QColor(color.red(), color.green(), color.blue(), max(0, min(255, int(alpha))))


def lerp(start: float, end: float, t: float) -> float:
    return start + (end - start) * max(0.0, min(1.0, t))


class PropertyAnimator(QObject):
    """复用同一 QPropertyAnimation 的轻量包装。

    同一个属性反复触发时（hover 进出、滑块连续移动）只重置起点和终点，
    不会为每次交互新建动画对象——这是「轻量化」的关键，
    也避免上一段动画没停就被覆盖导致回跳。
    """

    def __init__(self, target: QObject, prop: bytes, parent: QObject | None = None):
        super().__init__(parent or target)
        self._anim = QPropertyAnimation(target, prop, self)

    def animate_to(self, end, begin=None, duration: int = STANDARD) -> None:
        """从当前值（或指定起点）过渡到 end。duration 为 0 时直接落值。"""
        span = ms(duration)
        self._anim.stop()
        if begin is not None:
            self._anim.setStartValue(begin)
        self._anim.setDuration(span)
        self._anim.setEndValue(end)
        self._anim.setEasingCurve(CURVE)
        self._anim.start()

    def stop(self) -> None:
        self._anim.stop()

    def is_running(self) -> bool:
        return self._anim.state() == QAbstractAnimation.State.Running

    def finished(self):
        return self._anim.finished


__all__ = [
    "INSTANT",
    "STANDARD",
    "MOVE",
    "CURVE",
    "motion_enabled",
    "ms",
    "duration_for",
    "mix",
    "with_alpha",
    "lerp",
    "PropertyAnimator",
]
