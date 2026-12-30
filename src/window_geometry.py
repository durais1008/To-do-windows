"""顶层窗口布局使用 Qt 全局逻辑坐标；仅镜像边界转换为 Windows 屏幕像素。"""
from __future__ import annotations

from PyQt6.QtCore import QPoint, QRect, QSize, Qt
from PyQt6.QtGui import QGuiApplication, QScreen
from PyQt6.QtWidgets import QWidget

from .win32_layer import get_window_screen_rect


def _screen_for(rect: QRect, preferred: QScreen | None) -> QScreen | None:
    """按实际覆盖面积选屏。只从本轮仍连接的屏幕选择，不缓存 QScreen。"""
    def rank(screen: QScreen) -> tuple[int, bool, bool]:
        bounds = screen.geometry()
        overlap = bounds.intersected(rect)
        return overlap.width() * overlap.height(), bounds.contains(rect.center()), screen is preferred

    # 混合缩放可能在 Qt 桌面留下空隙；完全离屏时用当前屏，失效则用首屏（主屏）。
    return max(QGuiApplication.screens(), key=rank, default=None)


def _fit_rect(desired: QRect, work: QRect, minimum: QSize, maximum: QSize) -> QRect:
    """每个轴独立收缩和夹取；硬性最小尺寸超出时，保留左上角和标题栏。"""
    size = desired.size().boundedTo(work.size()).boundedTo(maximum)
    size = size.expandedTo(minimum).expandedTo(QSize(1, 1))
    x = max(work.x(), min(desired.x(), work.x() + work.width() - size.width()))
    y = max(work.y(), min(desired.y(), work.y() + work.height() - size.height()))
    return QRect(QPoint(x, y), size)


def fit_window(widget: QWidget, desired: QRect, *, anchor: QWidget | None = None) -> QRect:
    """返回供 setGeometry 使用的逻辑矩形，不移动窗口或修改 desired。

    弹窗可传入触发控件（包括子控件）以锁定所在屏，不负责居中。
    主窗恢复或显示器断开后不传 anchor，优先保留仍有效的目标位置。
    """
    if anchor is None:
        screen = _screen_for(desired, widget.screen())
    else:
        bounds = QRect(anchor.mapToGlobal(QPoint()), anchor.size())
        screen = _screen_for(bounds, anchor.screen())
    if screen is None:
        return QRect(desired)

    work = screen.availableGeometry()
    if work.isEmpty():
        work = screen.geometry()
    # setGeometry 指定客户区；已有系统边框的窗口还需为标题栏和边框留位。
    handle = widget.windowHandle()
    if handle is not None:
        work = work.marginsRemoved(handle.frameMargins())
    return _fit_rect(desired, work, widget.minimumSize(), widget.maximumSize())


def _screen_pixels(rect: QRect, origin: QPoint, scale: float) -> tuple[int, int, int, int]:
    # Qt/Windows 保留各显示器的原生原点，只缩放相对该原点的偏移与尺寸。
    # 用 QPoint/QSize 的乘法保持与 Qt 相同的半像素舍入规则。
    pos = origin + (rect.topLeft() - origin) * scale
    size = (rect.size() * scale).expandedTo(QSize(1, 1))
    return QRect(pos, size).getRect()


def mirror_rect(widget: QWidget) -> tuple[int, int, int, int]:
    """返回主窗镜像所需的屏幕像素 (x, y, width, height)，不创建原生句柄。"""
    minimized = widget.isMinimized()
    if QGuiApplication.platformName() == 'windows' and not minimized:
        # 隐藏主窗在重新布局后可能尚未把移动/缩放同步到 HWND。
        pending = not widget.isVisible() and (
            widget.testAttribute(Qt.WidgetAttribute.WA_PendingMoveEvent)
            or widget.testAttribute(Qt.WidgetAttribute.WA_PendingResizeEvent)
        )
        hwnd = 0 if pending else int(widget.effectiveWinId() or 0)
        if hwnd:
            native = get_window_screen_rect(hwnd)
            if native and native[2] > 0 and native[3] > 0:
                return native

    rect = widget.normalGeometry() if minimized else widget.frameGeometry()
    screen = _screen_for(rect, widget.screen())
    if screen is None:
        return _screen_pixels(rect, rect.topLeft(), widget.devicePixelRatioF())
    return _screen_pixels(rect, screen.geometry().topLeft(), screen.devicePixelRatio())
