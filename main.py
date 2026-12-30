"""Entry point for the Apple-style Windows Desktop Floating Todo Widget."""

from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtCore import QSharedMemory
from PyQt6.QtWidgets import QApplication

from src.database import TodoDatabase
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

    db = TodoDatabase(db_path)
    window = FloatingTodoWindow(db, app_root)
    window.show()

    exit_code = app.exec()
    single_lock.detach()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
