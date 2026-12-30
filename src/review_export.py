"""复盘文件导出：后台只写同目录临时文件，最终替换必须由仍有效的面板在主线程授权。"""

from __future__ import annotations

import os
import sqlite3
import tempfile
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path
from threading import Event, Thread

from .review import iter_review_markdown
from .diagnostics import report


def _check_target(target: Path, database: Path):
    if (target.suffix.lower() != ".md" or target.is_symlink() or target.is_reserved()
            or any(":" in part for part in target.parts if part != target.anchor)
            or target.resolve().suffix.lower() != ".md"):
        raise ValueError("请使用 .md 扩展名，并选择普通文件。")
    if not target.exists():
        return None
    if not target.is_file() or (database.is_file() and target.samefile(database)):
        raise ValueError("不能覆盖当前数据库或非普通文件。")
    info = target.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


class ReviewExport:
    """单次导出。线程不接触 QWidget、主连接或目标文件；取消也能拦住已完成但未发布的任务。"""

    def __init__(self, database: Path, target: Path):
        self.database = database
        self.target = target.absolute()
        self._original = _check_target(self.target, database)
        self._cancel = Event()
        self._thread: Thread | None = None
        self._temp: Path | None = None
        self._error = ""

    def start(self, options: dict) -> None:
        thread = Thread(target=self._run, args=(options,), name="review-export")
        thread.start()
        self._thread = thread

    def _run(self, options: dict) -> None:
        try:
            uri = self.database.resolve(strict=True).as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=0.5)) as conn:
                conn.row_factory = sqlite3.Row
                conn.set_progress_handler(self._cancel.is_set, 2000)
                # 一个只读事务覆盖统计、心得和时间线，包括尚未 checkpoint 的 WAL。
                conn.execute("BEGIN")
                self.stage(iter_review_markdown(conn, **options))
        except Exception as exc:
            if not self._cancel.is_set():
                report('export', exc)
                self._error = '写入未完成，请检查保存位置、目录权限和可用空间后重试。'

    def stage(self, chunks: Iterable[str]) -> None:
        """小型内存库可在调用线程传入已生成的文本块，走相同的写盘路径。"""
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", delete=False,
                                         dir=self.target.parent, prefix=".review-", suffix=".tmp") as output:
            self._temp = Path(output.name)
            for chunk in chunks:
                if self._cancel.is_set():
                    return
                if output.write(chunk) != len(chunk):
                    raise OSError("复盘报告未能完整写入。")
            output.flush()
            os.fsync(output.fileno())

    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def cancel(self) -> None:
        self._cancel.set()

    def discard(self, *_args) -> None:
        self.cancel()
        if self._thread is not None:
            self._thread.join()
        if self._temp is not None:
            self._temp.unlink(missing_ok=True)
            self._temp = None

    def publish(self) -> bool:
        """仅在主线程且后台已结束后调用。发布与面板关闭不会交错。"""
        if self.running():
            raise RuntimeError("报告尚未准备完成。")
        if self._cancel.is_set():
            return False
        if self._error:
            raise OSError(self._error)
        if self._temp is None:
            raise RuntimeError("报告未写入。")
        if _check_target(self.target, self.database) != self._original:
            raise OSError("导出期间目标文件有变更，请重新确认保存位置。")
        os.replace(self._temp, self.target)
        self._temp = None
        return True
