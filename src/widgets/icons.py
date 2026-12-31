"""行内操作图标：统一用 24×24 线性 SVG 绘制，按设备像素比渲染成清晰的小位图。

图标路径取自 Lucide（ISC 许可）的常用形状，按项目配色重新着色。
"""
from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QPainter, QPixmap

try:  # QtSvg 随 PyQt6 一起安装；缺失时调用方自行回退到手绘
    from PyQt6.QtSvg import QSvgRenderer
except Exception:  # pragma: no cover - 仅在裁剪版 Qt 环境触发
    QSvgRenderer = None

_SVG = {
    "edit": (
        '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83'
        'l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/>'
        '<path d="m15 5 4 4"/>'
    ),
    "archive": (
        '<rect width="20" height="5" x="2" y="3" rx="1"/>'
        '<path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8"/>'
        '<path d="M10 12h4"/>'
    ),
    "restore": (
        '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/>'
        '<path d="M3 3v5h5"/>'
    ),
    "delete": (
        '<path d="M3 6h18"/>'
        '<path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/>'
        '<path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>'
        '<path d="M10 11v6"/><path d="M14 11v6"/>'
    ),
}

_CACHE: dict[tuple[str, str, int, int], QPixmap] = {}


def icon_svg(kind: str, color: str, stroke: float = 2.0) -> str:
    body = _SVG.get(kind)
    if body is None:
        return ""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="{stroke:g}" stroke-linecap="round" '
        f'stroke-linejoin="round">{body}</svg>'
    )


def render_icon(kind: str, color: str, size: int, dpr: float = 1.0) -> QPixmap | None:
    """把 SVG 渲染成 ``size`` 逻辑像素、带设备像素比的透明位图。"""
    if QSvgRenderer is None or kind not in _SVG:
        return None
    dpr = max(1.0, float(dpr))
    key = (kind, color, int(size), int(round(dpr * 100)))
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    renderer = QSvgRenderer(icon_svg(kind, color).encode("utf-8"))
    if not renderer.isValid():
        return None
    pix = QPixmap(int(round(size * dpr)), int(round(size * dpr)))
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, pix.width(), pix.height()))
    painter.end()
    pix.setDevicePixelRatio(dpr)
    _CACHE[key] = pix
    return pix


__all__ = ["icon_svg", "render_icon"]
