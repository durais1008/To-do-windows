"""主线程管理备份请求；每次受理只启动一个执行快照的短期线程。"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from PyQt6.QtCore import QObject, QThread, Qt, pyqtSignal, pyqtSlot

from . import storage_maintenance as storage


class _Snapshot(QThread):
    def __init__(self, path: Path, kind: str, parent: QObject):
        super().__init__(parent)
        self.path = path
        self.kind = kind
        self.result: Path | None = None
        self.error: str | None = None

    def run(self) -> None:
        try:
            # 与恢复源共用 mode=ro 的打开方式，读取已提交的 WAL，不创建缺失的库。
            with closing(storage._open_source(self.path)) as source:
                backup = storage.backup if self.kind == "manual" else storage.auto_backup
                self.result = backup(source, self.path)
        # 原始异常可能包含路径、库中对象名或用户内容，不跨线程传递。
        except OSError:
            self.error = "无法访问数据库或备份文件，请检查文件权限和可用空间。"
        except sqlite3.Error:
            self.error = "数据库读写失败，请检查文件是否被占用或磁盘空间是否充足。"
        except ValueError:
            self.error = "数据库结构或完整性校验未通过。"
        except Exception:
            self.error = "备份未完成，请稍后重试。"


class BackupJobs(QObject):
    """在主线程调用。恢复前检查 busy()；退出前调用 finish() 等待落盘。"""

    finished = pyqtSignal(str, object)  # kind, Path 或 None（当天已有自动备份）
    failed = pyqtSignal(str, str)       # kind, 不含原始异常的原因

    def __init__(self, path: Path, parent: QObject):
        super().__init__(parent)
        self._path = Path(path)
        self._job: _Snapshot | None = None
        self._closed = False
        if parent is not None:
            parent.destroyed.connect(self.finish)

    def start(self, kind: str) -> bool:
        """只受理 manual / auto，不排队；拒绝的请求不发信号。"""
        if self._closed or self.busy() or self._path.name == ":memory:":
            return False
        if kind not in ("manual", "auto"):
            return False
        job = _Snapshot(self._path, kind, self)
        job.finished.connect(self._complete, Qt.ConnectionType.QueuedConnection)
        self._job = job
        job.start()
        return True

    def busy(self) -> bool:
        # 包括工作器已退出但主线程还没处理结果的间隙。
        return self._job is not None

    @pyqtSlot()
    def _complete(self) -> None:
        job = self._job
        if job is None:  # finish() 已收尾，忽略排队中的 finished。
            return
        job.wait()
        self._job = None
        job.deleteLater()
        if self._closed:
            return
        if job.error is not None:
            self.failed.emit(job.kind, job.error)
        else:
            self.finished.emit(job.kind, job.result)

    @pyqtSlot()
    def finish(self) -> None:
        """永久停止接单，等待在途快照；不依赖事件循环，也不再通知界面。"""
        self._closed = True
        self._complete()
