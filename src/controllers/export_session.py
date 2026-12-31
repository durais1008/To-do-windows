"""复盘导出会话：跨窗口互斥、后台任务、取消与迟到回调丢弃。

界面只负责选路径、确认覆盖和展示结果；"能不能开始、什么时候算完成、
取消后哪些回调必须作废"都在这里。
"""
from __future__ import annotations

from pathlib import Path
from weakref import WeakValueDictionary

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from ..review_export import ReviewExport

# 同一数据库同一时间只允许一个导出（内嵌页与独立窗口共用一份）。
_OWNERS: "WeakValueDictionary[int, ExportSession]" = WeakValueDictionary()


class ExportSession(QObject):
    started = pyqtSignal()         # 后台任务已启动
    cancelling = pyqtSignal()      # 非阻塞取消，任务仍在收尾
    succeeded = pyqtSignal()       # 报告已落盘
    failed = pyqtSignal(str)       # 失败原因（已脱敏，可直接展示）
    finished = pyqtSignal()        # 会话回到空闲

    def __init__(self, db, parent: QObject | None = None):
        super().__init__(parent)
        self._db = db
        self._job: ReviewExport | None = None
        self._token = None
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._poll)

    # ---- 状态 ------------------------------------------------------------
    @property
    def in_progress(self) -> bool:
        return self._token is not None

    @property
    def has_job(self) -> bool:
        return self._job is not None

    def busy_elsewhere(self) -> bool:
        owner = _OWNERS.get(id(self._db))
        return owner is not None and owner is not self

    # ---- 生命周期 --------------------------------------------------------
    def reserve(self) -> bool:
        """占位。另一个窗口正在导出同一数据库时返回 False。"""
        if self.in_progress or self.busy_elsewhere():
            return False
        self._token = object()
        _OWNERS[id(self._db)] = self
        return True

    def token(self):
        return self._token

    def is_current(self, token) -> bool:
        return token is not None and token is self._token

    def launch(self, token, options: dict, target: Path) -> str:
        """启动导出。返回 ``'async'`` / ``'sync'`` / ``'stale'``。"""
        if token is not self._token:
            return 'stale'
        database = Path(self._db.db_path)
        job = self._job = ReviewExport(database, target)
        self.destroyed.connect(job.discard)
        if database == Path(':memory:'):
            job.stage((self._db.export_review_markdown(**options),))
            return 'sync'
        job.start(options)
        self._timer.start()
        self.started.emit()
        return 'async'

    def _poll(self) -> None:
        job = self._job
        if job is None or job.running():
            return
        self.finish()

    def finish(self) -> None:
        """任务已结束：发布结果并收尾。仍运行中则什么也不做。"""
        job = self._job
        if job is None or job.running():
            return
        error = None
        published = False
        try:
            try:
                published = bool(job.publish())
            finally:
                self.reset()
        except Exception as exc:
            from ..diagnostics import report
            report('export', exc)
            error = str(exc) or type(exc).__name__
            self.reset()
        if error is not None:
            self.failed.emit(error)
        elif published:
            self.succeeded.emit()

    def reset(self) -> None:
        self._timer.stop()
        job = self._job
        self._job = None
        self._token = None
        if _OWNERS.get(id(self._db)) is self:
            _OWNERS.pop(id(self._db), None)
        if job is not None:
            try:
                self.destroyed.disconnect(job.discard)
            except (TypeError, RuntimeError):
                pass
            job.discard()
        self.finished.emit()

    def cancel(self, *, wait: bool = True) -> str:
        """取消导出。``wait=False`` 时后台仍在收尾，返回 ``'cancelling'``。"""
        job = self._job
        if job is not None:
            job.cancel()
            if not wait and job.running():
                self.cancelling.emit()
                return 'cancelling'
        if self.in_progress:
            self.reset()
        return 'idle'

    def discard(self) -> None:
        """窗口销毁时静默清理，不再发信号。"""
        self._timer.stop()
        job = self._job
        self._job = None
        self._token = None
        if _OWNERS.get(id(self._db)) is self:
            _OWNERS.pop(id(self._db), None)
        if job is not None:
            try:
                self.destroyed.disconnect(job.discard)
            except (TypeError, RuntimeError):
                pass
            job.discard()
