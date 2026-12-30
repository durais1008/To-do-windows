"""可重复的离屏基准，不接触用户数据、热键和桌面层。"""
import ctypes
import os
import statistics
import sys
import time
from pathlib import Path

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import QEventLoop, QTimer, QCoreApplication, QEvent
from PyQt6.QtWidgets import QApplication
from src.database import TodoDatabase
from src.main_window import FloatingTodoWindow
from src.widgets.todo_row import TodoRowWidget


def memory():
    class Info(ctypes.Structure):
        _fields_ = [('cb', ctypes.c_ulong), ('faults', ctypes.c_ulong),
                    ('peak', ctypes.c_size_t), ('rss', ctypes.c_size_t), ('rest', ctypes.c_size_t * 7)]
    info = Info()
    info.cb = ctypes.sizeof(info)
    assert ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(info), info.cb)
    return round(info.rss / 1048576, 1)


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def measure():
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    db = TodoDatabase(':memory:')
    with db._conn:
        db._conn.executemany('INSERT INTO todos (uid,title,status,created_at,updated_at,completed_at,archived_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
            [(f'{i+1:032x}', f'History {i}', 'archived', '2025-01-01 08:00:00', '2025-01-01 09:00:00',
              '2025-01-01 09:00:00', '2025-01-02 11:00:00') for i in range(5000)])
    for i in range(30):
        db.add_todo(f'Item {i}')
    calls = []
    db._conn.set_trace_callback(calls.append)
    FloatingTodoWindow._init_win32_hooks = lambda self: None
    t = time.perf_counter()
    w = FloatingTodoWindow(db, Path.cwd())
    w.show()
    app.processEvents()
    print('first frame ms', round((time.perf_counter() - t) * 1000, 1), 'queries', len(calls), flush=True)
    wait(500)
    calls.clear()
    cpu = time.process_time()
    wait(5500)
    print('idle cpu ms', round(1000*(time.process_time()-cpu),1), 'idle sql', len(calls), 'RSS MiB', memory(), flush=True)
    db._conn.set_trace_callback(None)
    timings = []
    for j in range(7):
        t = time.perf_counter()
        w._on_inline_rename(5001, f'Renamed {j}')
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        timings.append(1000 * (time.perf_counter() - t))
    print('rename median ms', round(statistics.median(timings),2), flush=True)
    w._on_tab_changed(1)
    wait(300)
    p = w.inline_review
    t = time.perf_counter()
    p._on_range_changed(3)
    app.processEvents()
    print('open history ms', round(1000*(time.perf_counter()-t),1), 'rows', len(p.findChildren(TodoRowWidget)), 'RSS MiB', memory(), flush=True)
    w.tray.hide()
    w.hide()
    db.close()


if __name__ == '__main__':
    measure()
