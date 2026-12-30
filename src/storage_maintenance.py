"""待办库的建表、升级和在线快照。调用方持有仓库锁，在业务事务之外调用。"""

from __future__ import annotations

import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4


# 旧版没有设置 user_version；版本号和实际结构必须同时匹配。
SCHEMA_VERSION = 2
_UID = "uid TEXT NOT NULL DEFAULT ''"
_REVISION = 'revision INTEGER NOT NULL DEFAULT 1 CHECK(revision >= 1)'
_DRAFTS = 'CREATE TABLE drafts (key TEXT PRIMARY KEY, payload TEXT NOT NULL)'
_UID_INDEX = 'CREATE UNIQUE INDEX idx_todos_uid ON todos(uid)'
_TODO_COLUMNS = """
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '默认',
    priority INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    archived_at TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0"""
_DELETED = "deleted_at TEXT"
_LEGACY = {
    "todos": f"CREATE TABLE todos ({_TODO_COLUMNS})",
    "review_notes": """CREATE TABLE review_notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        period_type TEXT NOT NULL,
        period_key TEXT NOT NULL,
        reflection TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL,
        UNIQUE(period_type, period_key)
    )""",
    "settings": "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
}
_TABLES = {
    **_LEGACY,
    "todos": f"CREATE TABLE todos ({_TODO_COLUMNS}, {_DELETED})",
    "task_events": """CREATE TABLE task_events (
        id INTEGER PRIMARY KEY,
        todo_id INTEGER NOT NULL REFERENCES todos(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        at TEXT NOT NULL
    )""",
}
_OLD_INDEXES = {
    "idx_todos_status": "todos(status)",
    "idx_todos_created_at": "todos(created_at)",
    "idx_todos_archived_at": "todos(archived_at)",
}
_INDEXES = {
    **_OLD_INDEXES,
    "idx_todos_deleted_at": "todos(deleted_at)",
    "idx_task_events_todo_at": "task_events(todo_id, at)",
    "idx_task_events_kind_at": "task_events(kind, at)",
}


def _idle(conn: sqlite3.Connection) -> None:
    # 对正在写的同一个连接调用 backup 会一直重试，且不能替调用方提交。
    if conn.in_transaction:
        raise sqlite3.ProgrammingError("请先结束当前事务，再维护数据库")


def _ddl(sql: str) -> list[str]:
    # 对照已发布的建表语句，忽略排版和关键字大小写，但保留默认值及约束。
    return [token if token.startswith("'") else token.lower()
            for token in re.findall(r"'(?:''|[^'])*'|\w+|[^\s]", sql)]


def _schema(conn: sqlite3.Connection, *, allow_empty: bool = False) -> int | None:
    version = conn.execute("PRAGMA main.user_version").fetchone()[0]
    if version not in (0, 1, SCHEMA_VERSION):
        raise ValueError(f"不支持的待办数据库版本：{version}")
    if conn.execute("PRAGMA main.application_id").fetchone()[0]:
        raise ValueError("不是已知的待办数据库")
    objects = conn.execute(
        "SELECT type, name, sql FROM main.sqlite_schema WHERE name NOT GLOB 'sqlite_*'"
    ).fetchall()
    # 系统表可能是被误删业务表后唯一的残留，不能把这种旧库当成新库。
    if not objects and version == 0 and allow_empty:
        if conn.execute("SELECT 1 FROM main.sqlite_schema LIMIT 1").fetchone() is None:
            return None
    tables = _TABLES if version else _LEGACY
    indexes = _INDEXES if version else _OLD_INDEXES
    expected = {("table", name): sql for name, sql in tables.items()}
    expected.update({("index", name): f"CREATE INDEX {name} ON {expr}"
                     for name, expr in indexes.items()})
    if version == 2:
        expected['table', 'todos'] = f'CREATE TABLE todos ({_TODO_COLUMNS}, {_DELETED}, {_UID}, {_REVISION})'
        expected['table', 'drafts'] = _DRAFTS
        expected['index', 'idx_todos_uid'] = _UID_INDEX
    for kind, name, sql in objects:
        definition = expected.pop((kind, name), None)
        if not definition or not sql or _ddl(sql) != _ddl(definition):
            raise ValueError(f"不支持的待办数据库结构：{name}")
    # 旧版的普通查询索引可以在升级时补建，不放宽表和唯一约束的检查。
    if any(kind == "table" or version for kind, _ in expected):
        raise ValueError("待办数据库缺少必要的表或索引")
    return version


def _validate(conn: sqlite3.Connection) -> int:
    version = _schema(conn)
    result = conn.execute("PRAGMA main.integrity_check").fetchone()
    if not result or result[0] != "ok":
        raise ValueError("待办数据库完整性检查失败")
    if conn.execute("PRAGMA main.foreign_key_check").fetchone():
        raise ValueError("待办数据库包含无效的任务关联")
    if conn.execute("SELECT 1 FROM main.todos WHERE status NOT IN "
                    "('active', 'completed', 'archived') LIMIT 1").fetchone():
        raise ValueError("待办数据库包含未知任务状态")
    if version == 2 and conn.execute("SELECT 1 FROM todos WHERE length(uid)<>32 OR uid GLOB '*[^0-9a-f]*' LIMIT 1").fetchone():
        raise ValueError('任务身份异常，请保留原始数据。')
    return version


def _progress(status: int, remaining: int, total: int) -> None:
    if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        raise sqlite3.OperationalError("数据库正被占用，无法完成在线快照")


def _snapshot(conn: sqlite3.Connection, target: Path) -> Path:
    # 只在同卷临时目录写入。关闭并验证成功后才发布，文件不依赖 -wal/-shm。
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as folder:
        staged = Path(folder) / "snapshot.db"
        with closing(sqlite3.connect(staged)) as dest:
            conn.backup(dest, progress=_progress)
            dest.execute("PRAGMA journal_mode=DELETE").fetchone()
            _validate(dest)
        # 不覆盖另一进程刚发布的同日快照。
        if os.name == "nt":
            staged.rename(target)
        else:
            os.link(staged, target)
    return target


def _target(path: Path, kind: str) -> Path:
    if path.name == ":memory:":
        raise ValueError("内存库没有备份目录")
    stamp = datetime.now().strftime("%Y-%m-%d" if kind == "auto" else "%Y-%m-%d_%H%M%S_%f")
    if kind != "auto":
        # 同一时刻的两份手工或保护快照也应分别保留。
        stamp += "-" + uuid4().hex[:8]
    return path.parent / "backups" / f"{kind}-{stamp}-{path.name}"


def backup(conn: sqlite3.Connection, path: Path, kind: str = "manual") -> Path:
    """生成经过校验的独立快照，不提交调用方的事务。"""
    _idle(conn)
    if kind not in ("manual", "pre_upgrade", "pre_restore", "auto"):
        raise ValueError("未知备份类型")
    return _snapshot(conn, _target(path, kind))


def auto_backup(conn: sqlite3.Connection, path: Path) -> Path | None:
    """变更提交后由调用方触发；按本地自然日、数据库名分别保留最近七份。"""
    if path.name == ":memory:":
        return None
    _idle(conn)
    target = _target(path, "auto")
    if target.is_file():
        return None
    try:
        _snapshot(conn, target)
    except FileExistsError:
        if target.is_file():
            return None
        raise
    pattern = re.compile(r"auto-\d{4}-\d{2}-\d{2}-" + re.escape(path.name))
    snapshots = sorted(p for p in target.parent.iterdir() if pattern.fullmatch(p.name))
    for old in snapshots[:-7]:
        old.unlink(missing_ok=True)
    return target


def _migrate(conn: sqlite3.Connection, path: Path | None) -> None:
    # 使用延迟事务，先固定读视图并备份，再在同一事务内写表和版本号。
    # 不用 executescript，避免其隐式提交导致只完成一半升级。
    conn.execute("BEGIN")
    try:
        version = _schema(conn, allow_empty=path is not None)
        if version in (0, 1):
            if path is not None and path.name != ":memory:":
                _snapshot(conn, _target(path, "pre_upgrade"))
            elif path is not None:
                with closing(sqlite3.connect(":memory:")) as snapshot:
                    conn.backup(snapshot, progress=_progress)
                    _validate(snapshot)
        if version == 0:
            conn.execute(f"ALTER TABLE main.todos ADD COLUMN {_DELETED}")
            conn.execute(_TABLES["task_events"])
            conn.execute("""INSERT INTO task_events(todo_id, kind, at)
                            SELECT id, 'completed', completed_at FROM todos
                            WHERE completed_at IS NOT NULL AND completed_at <> ''""")
        elif version is None:
            for sql in _TABLES.values():
                conn.execute(sql)
        if version != SCHEMA_VERSION:
            conn.execute(f'ALTER TABLE main.todos ADD COLUMN {_UID}')
            conn.execute(f'ALTER TABLE main.todos ADD COLUMN {_REVISION}')
            # 每个已有任务只初始化一次身份，保留原 id 和所有历史事件。
            conn.create_function('new_task_uid', 0, lambda: uuid4().hex)
            try:
                conn.execute('UPDATE todos SET uid=new_task_uid()')
            finally:
                conn.create_function('new_task_uid', 0, None)
            conn.execute(_UID_INDEX)
            conn.execute(_DRAFTS)
            for name, expr in _INDEXES.items():
                conn.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {expr}")
            conn.execute(f"PRAGMA main.user_version={SCHEMA_VERSION}")
            # 现版本日常启动只核对结构；全库检查留给升级、备份和恢复。
            _validate(conn)
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def _enable_wal(conn: sqlite3.Connection) -> None:
    mode = conn.execute("PRAGMA main.journal_mode=WAL").fetchone()[0]
    if mode not in ("wal", "memory"):
        raise sqlite3.OperationalError("无法开启数据库 WAL 日志")


def initialize(conn: sqlite3.Connection, path: Path) -> None:
    """初始化空库或升级已知旧库；未知结构不改动日志模式。"""
    _idle(conn)
    conn.execute("PRAGMA foreign_keys=ON")
    _migrate(conn, path)
    _enable_wal(conn)


def _open_source(source: Path) -> sqlite3.Connection:
    # 只读且不创建缺失文件；不能用 immutable 忽略尚未合并的 WAL。
    return sqlite3.connect(source.resolve(strict=True).as_uri() + "?mode=ro", uri=True)


def _prepare(source: Path, staged: sqlite3.Connection, page_size: int) -> None:
    with closing(_open_source(source)) as original:
        original.backup(staged, progress=_progress)
    staged.execute("PRAGMA journal_mode=DELETE").fetchone()
    staged.execute("PRAGMA foreign_keys=ON")
    version = _validate(staged)
    if version in (0, 1):
        # 只升级这份已验证的副本；原始旧库本身就是升级前的快照。
        _migrate(staged, None)
    if staged.execute("PRAGMA page_size").fetchone()[0] != page_size:
        # SQLite 禁止直接向 WAL 库写入不同页大小的快照。
        staged.execute(f"PRAGMA page_size={page_size}")
        staged.execute("VACUUM")
        _validate(staged)


def _check_restored(conn: sqlite3.Connection) -> None:
    if _validate(conn) != SCHEMA_VERSION:
        raise ValueError("恢复后的数据库版本不匹配")
    conn.execute("PRAGMA foreign_keys=ON")
    _enable_wal(conn)
    conn.execute("PRAGMA main.wal_checkpoint(TRUNCATE)").fetchone()


def restore(conn: sqlite3.Connection, path: Path, source: Path) -> Path:
    """先验证源快照，再保护现库并原地恢复；返回恢复前的快照路径。"""
    _idle(conn)
    if path.name == ":memory:" or source.samefile(path):
        raise ValueError("请选择不同于当前数据库的备份文件")
    page_size = conn.execute("PRAGMA main.page_size").fetchone()[0]
    with TemporaryDirectory() as folder, closing(sqlite3.connect(Path(folder) / "restore.db")) as staged:
        _prepare(source, staged, page_size)
        previous = backup(conn, path, "pre_restore")
        # backup 自带目标端事务：写入失败由 SQLite 回滚；不关闭或替换业务连接。
        staged.backup(conn, progress=_progress)
        try:
            _check_restored(conn)
        except BaseException:
            # 写入已提交但复核失败时，用同一套在线 API 回退，不替换文件或删除活动日志。
            with closing(_open_source(previous)) as original:
                original.backup(conn, progress=_progress)
            raise
    return previous
