"""Entry point for the Apple-style Windows Desktop Floating Todo Widget."""

from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtCore import QSharedMemory
from PyQt6.QtWidgets import QApplication, QMessageBox

from src.database import TodoDatabase
from src import diagnostics, __version__
from src.main_window import FloatingTodoWindow
from src.win32_layer import enable_dpi_awareness


def get_app_root() -> Path:
    """Resolve persistent app directory (next to .exe when frozen, project root in dev)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def main() -> int:
    enable_dpi_awareness()

    app_root = get_app_root()
    # 离屏自检使用临时目录，不注册正式实例锁或全局热键。
    if sys.argv[1:] == ['--offline-self-test']:
        import os
        import tempfile
        os.environ['QT_QPA_PLATFORM'] = 'offscreen'
        app = QApplication([])
        app.setQuitOnLastWindowClosed(False)
        if app.platformName() != 'offscreen':
            return 3
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'smoke.db'
            db = TodoDatabase(path)
            win = FloatingTodoWindow(db, Path(temp))
            win.todo_input.setText('offline-test')
            win._on_add_todo()
            win._on_inline_rename(1, 'offline-ok')
            win.todo_input.setText('draft')
            win._quit_app()
            check = TodoDatabase(path)
            try:
                good = check.get_todo(1).title == 'offline-ok' and check.get_draft('new')['title'] == 'draft'
                return 0 if good else 4
            finally:
                check.close()
    db_path = app_root / "data" / "todo_archive.db"

    app = QApplication(sys.argv)
    app.setApplicationName("Apple Glass Todo")
    app.setQuitOnLastWindowClosed(False)

    # Single-instance guard so double-clicking launcher won't spawn duplicates
    single_lock = QSharedMemory("AppleGlassDesktopTodo_SingleInstance_v1")
    if not single_lock.create(1):
        # Already running; attach & detach cleanly just in case of stale segment
        if single_lock.attach():
            single_lock.detach()
            if not single_lock.create(1):
                return 0

        if not single_lock.isAttached() and not single_lock.create(1):
            QMessageBox.warning(None, '无法启动', '无法获取单实例锁。请先从托盘检查是否已运行。')
            return 1

    app.setApplicationVersion(__version__)
    diagnostics.setup(db_path.parent / 'logs')
    try:
        db = TodoDatabase(db_path)
    except Exception as exc:
        diagnostics.report('startup', exc)
        QMessageBox.critical(None, '未打开待办数据', f'请先保留原数据，再检查版本、磁盘空间和目录写入权限。\n{db_path}\n{exc}')
        return 1
    window = FloatingTodoWindow(db, app_root)
    window.show()

    app.aboutToQuit.connect(diagnostics.stop)
    exit_code = app.exec()
    single_lock.detach()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
