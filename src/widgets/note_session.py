"""两个复盘面板共用的、按原始周期键保存的草稿会话。"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

if TYPE_CHECKING:
    from ..database import TodoDatabase


NoteKey = tuple[str, str]


@dataclass
class _Draft:
    text: str
    timer: QTimer
    error: str = ""


class NoteSession(QObject):
    """只持有未落库的内容；同一键的所有编辑器共用一个定时器。"""

    edited = pyqtSignal(object, str)
    saved = pyqtSignal(object, str)
    failed = pyqtSignal(object, str)

    def __init__(self, db: TodoDatabase):
        super().__init__()
        self._db = db
        self._drafts: dict[NoteKey, _Draft] = {}

    def read(self, key: NoteKey) -> str:
        draft = self._drafts.get(key)
        return draft.text if draft else self._db.get_review_note(*key)

    def pending(self, key: NoteKey) -> bool:
        return key in self._drafts

    def errors(self) -> dict[NoteKey, str]:
        return {key: d.error for key, d in self._drafts.items() if d.error}

    def edit(self, key: NoteKey, text: str) -> None:
        draft = self._drafts.get(key)
        if draft is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(partial(self.save, key))
            draft = self._drafts[key] = _Draft(text, timer)
        draft.text = text
        draft.timer.start(200)
        self.edited.emit(key, text)

    def save(self, key: NoteKey) -> bool:
        draft = self._drafts.get(key)
        if draft is None:
            return True
        draft.timer.stop()
        try:
            self._db.save_review_note(*key, draft.text)
        except Exception as exc:
            # 定时保存失败不能丢弃文本，也不能在事件循环中反复重试。
            draft.error = str(exc) or type(exc).__name__
            self.failed.emit(key, draft.error)
            return False
        del self._drafts[key]
        draft.timer.deleteLater()
        self.saved.emit(key, draft.text)
        return True

    def flush(self) -> bool:
        """退出或恢复备份前保存所有键；一个键失败也要尝试其余草稿。"""
        for key in list(self._drafts):
            self.save(key)
        return not self._drafts
