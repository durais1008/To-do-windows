"""本地限量诊断：只允许已知阶段、异常类别、数字错误码，不记录异常正文。"""
from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import __version__

_STAGES = frozenset(('startup', 'task', 'conflict', 'draft', 'settings', 'backup', 'restore',
                     'review', 'export', 'hotkey', 'layer', 'startup_setting', 'open_directory'))
_logger = logging.getLogger('todo.local')
_logger.propagate = False
_logger.addHandler(logging.NullHandler())


class _QuietHandler(RotatingFileHandler):
    def handleError(self, record):
        # 磁盘满或目录只读时，日志不能妨碍原有错误提示和重试。
        return


def setup(directory: Path):
    stop()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        handler = _QuietHandler(directory / 'diagnostics.log', maxBytes=128 * 1024,
                                backupCount=2, encoding='utf-8', delay=True)
        handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
        _logger.addHandler(handler)
    except OSError:
        pass


def stop():
    for handler in list(_logger.handlers):
        if isinstance(handler, _QuietHandler):
            _logger.removeHandler(handler)
            handler.close()


def report(stage: str, exc=None):
    stage = stage if stage in _STAGES else 'other'
    category = 'failure'
    code = 0
    if isinstance(exc, BaseException):
        name = type(exc).__name__
        if type(exc).__module__ in ('builtins', 'sqlite3') and name.isidentifier():
            category = name
        value = getattr(exc, 'sqlite_errorcode', None) or getattr(exc, 'winerror', None) or getattr(exc, 'errno', None)
        if isinstance(value, int):
            code = value
    _logger.error('v%s stage=%s type=%s code=%d', __version__, stage, category, code)
