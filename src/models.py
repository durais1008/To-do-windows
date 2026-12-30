"""Core data models for the Apple-style Desktop Floating Todo Widget."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

TIME_FMT = "%Y-%m-%d %H:%M:%S"

CATEGORIES = ["默认", "工作", "学习", "生活", "灵感"]
PRIORITY_LABELS = {
    0: "普通",
    1: "重要",
    2: "紧急",
}


def now_str() -> str:
    return datetime.now().strftime(TIME_FMT)


def parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.strptime(value, TIME_FMT)
    except ValueError:
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None


def format_duration(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return ""
    total = int(seconds)
    if total < 60:
        return f"{total}秒"
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}分钟"
    hours, rem_min = divmod(minutes, 60)
    if hours < 24:
        return f"{hours}小时{rem_min}分" if rem_min else f"{hours}小时"
    days, rem_hours = divmod(hours, 24)
    return f"{days}天{rem_hours}小时" if rem_hours else f"{days}天"


def format_short_time(value: Optional[str]) -> str:
    dt = parse_dt(value)
    if not dt:
        return ""
    today = datetime.now().date()
    if dt.date() == today:
        return dt.strftime("%H:%M")
    if dt.year == today.year:
        return dt.strftime("%m-%d %H:%M")
    return dt.strftime("%Y-%m-%d %H:%M")


@dataclass
class TodoItem:
    id: Optional[int]
    title: str
    note: str = ""
    category: str = "默认"
    priority: int = 0
    status: str = "active"  # active | completed | archived
    created_at: str = ""
    updated_at: str = ""
    completed_at: Optional[str] = None
    archived_at: Optional[str] = None
    sort_order: int = 0
    deleted_at: Optional[str] = None
    uid: str = ''
    revision: int = 1

    @property
    def is_completed(self) -> bool:
        return self.completed_at is not None or self.status == 'completed'

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None or self.status == 'archived'

    def duration_seconds(self) -> Optional[float]:
        start = parse_dt(self.created_at)
        end = parse_dt(self.completed_at)
        if not start or not end:
            return None
        diff = (end - start).total_seconds()
        return max(0.0, diff)

    def duration_text(self) -> str:
        return format_duration(self.duration_seconds())

    def created_short(self) -> str:
        return format_short_time(self.created_at)

    def completed_short(self) -> str:
        return format_short_time(self.completed_at)

    def archived_short(self) -> str:
        return format_short_time(self.archived_at)

    def created_date(self) -> str:
        dt = parse_dt(self.created_at)
        return dt.strftime("%Y-%m-%d") if dt else ""


@dataclass
class ReviewNote:
    id: Optional[int]
    period_type: str  # day | week | month
    period_key: str   # e.g. 2026-12-29
    reflection: str = ""
    updated_at: str = ""


@dataclass
class AppSettings:
    opacity: float = 0.88               # 0.25 - 1.00
    corner_radius: int = 20             # 8 - 32
    theme: str = "light"                # light | dark
    acrylic_blur: bool = True           # Windows 11 frosted glass backdrop when top-level
    always_on_top: bool = True          # True = 置顶, False = 非置顶
    desktop_layer: str = "above_icons"  # above_icons | below_icons (when non-topmost)
    width: int = 388
    height: int = 580
    pos_x: Optional[int] = None
    pos_y: Optional[int] = None
    auto_archive_days: int = 0          # 0 = manual, 1/3/7 = auto archive completed older than N days
    show_completed_in_main: bool = True
    hotkey: str = "Ctrl+Alt+T"
    launch_at_startup: bool = False
    pinned_lock_pos: bool = False
