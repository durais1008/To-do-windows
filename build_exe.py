"""Build script: generates multi-resolution app_icon.ico and packages a standalone Windows .exe."""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from PyQt6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPixmap

ROOT = Path(__file__).resolve().parent
ASSETS_DIR = ROOT / "assets"
ICO_PATH = ASSETS_DIR / "app_icon.ico"
EXE_NAME = "桌面待办浮窗"


def generate_multi_res_ico(out_path: Path) -> None:
    """Render crisp Apple-style rounded blue checkmark icon at standard Windows ICO sizes (PNG-in-ICO)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    app = QGuiApplication.instance() or QGuiApplication([])
    sizes = [16, 24, 32, 48, 64, 128, 256]
    png_blobs: list[tuple[int, bytes]] = []

    for sz in sizes:
        pix = QPixmap(sz, sz)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        margin = sz * 0.06
        radius = sz * 0.25
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#007AFF"))
        p.drawRoundedRect(QRectF(margin, margin, sz - margin * 2, sz - margin * 2), radius, radius)

        stroke = max(1.6, sz * 0.092)
        pen = QPen(
            QColor("#FFFFFF"),
            stroke,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        p.setPen(pen)
        p.drawLine(
            int(round(sz * 0.29)),
            int(round(sz * 0.52)),
            int(round(sz * 0.44)),
            int(round(sz * 0.66)),
        )
        p.drawLine(
            int(round(sz * 0.44)),
            int(round(sz * 0.66)),
            int(round(sz * 0.72)),
            int(round(sz * 0.34)),
        )
        p.end()

        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pix.save(buf, "PNG")
        png_blobs.append((sz, bytes(buf.data())))

    # Write valid Windows ICO container with embedded PNG frames
    header = struct.pack("<HHH", 0, 1, len(png_blobs))
    dir_entries = bytearray()
    offset = 6 + 16 * len(png_blobs)
    image_data = bytearray()

    for sz, blob in png_blobs:
        w_byte = 0 if sz >= 256 else sz
        h_byte = 0 if sz >= 256 else sz
        dir_entries.extend(
            struct.pack("<BBBBHHII", w_byte, h_byte, 0, 0, 1, 32, len(blob), offset)
        )
        offset += len(blob)
        image_data.extend(blob)

    out_path.write_bytes(header + bytes(dir_entries) + bytes(image_data))
    print(f"[build] Generated icon: {out_path} ({out_path.stat().st_size} bytes)")


def build_exe() -> Path:
    if not ICO_PATH.exists():
        generate_multi_res_ico(ICO_PATH)

    import runpy
    import hashlib
    import tempfile
    version = runpy.run_path(str(ROOT / 'src' / '__init__.py'))['__version__']
    destination = ROOT / 'dist' / ('v' + version)
    if destination.exists():
        raise FileExistsError(f'该版本目录已存在，请保留原包并更换版本号：{destination}')
    python_exe = Path(sys.executable)
    env = {**os.environ, 'QT_QPA_PLATFORM': 'offscreen', 'TODO_LIVE_DESKTOP': '0', 'PYTHONDONTWRITEBYTECODE': '1'}
    subprocess.run([str(python_exe), '-B', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py'],
                   cwd=ROOT, env=env, check=True)

    excludes = [
        "PyQt6.QtWebEngineCore",
        "PyQt6.QtWebEngineWidgets",
        "PyQt6.QtMultimedia",
        "PyQt6.QtMultimediaWidgets",
        "PyQt6.QtQuick",
        "PyQt6.QtQml",
        "PyQt6.Qt3DCore",
        "PyQt6.QtCharts",
        "PyQt6.QtBluetooth",
        "PyQt6.QtNetwork",
        "PyQt6.QtSql",
        "PyQt6.QtXml",
        "PyQt6.QtOpenGL",
        "PyQt6.QtOpenGLWidgets",
        "PyQt6.QtSvg",
        "PyQt6.QtSvgWidgets",
        "PyQt6.QtPdf",
        "PyQt6.QtPrintSupport",
        "PyQt6.QtDBus",
        "PyQt6.QtDesigner",
        "PyQt6.QtHelp",
        "PyQt6.QtTest",
        "tkinter",
        "unittest",
        "psutil",
        "pydoc",
    ]

    cmd = [
        str(python_exe),
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        f"--name={EXE_NAME}",
        f"--icon={ICO_PATH}",
    ]
    temp_dir = Path(os.environ['TODO_BUILD_TEMP']) if 'TODO_BUILD_TEMP' in os.environ else None
    # 构建与离屏自检在临时目录进行，检查成功才把同卷目录发布为该版本。
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=temp_dir or destination.parent) as work:
        stage = Path(work) / 'output'
        cmd += ['--distpath', str(stage), '--workpath', str(Path(work) / 'build'),
                '--specpath', work, '--log-level', 'WARN']
        for mod in excludes:
            cmd.append(f'--exclude-module={mod}')
        cmd.append(str(ROOT / 'main.py'))
        subprocess.run(cmd, cwd=str(ROOT), check=True, env=env)
        binary = stage / f'{EXE_NAME}.exe'
        # Windows 可能在试运行退出后短暂占用 EXE。运行等字节副本，正式文件不执行。
        with tempfile.TemporaryDirectory(dir=temp_dir or destination.parent, ignore_cleanup_errors=True) as check_dir:
            check_binary = Path(check_dir) / binary.name
            shutil.copyfile(binary, check_binary)
            subprocess.run([str(check_binary), '--offline-self-test'], cwd=check_dir,
                           check=True, env=env, timeout=90)
        with binary.open('rb') as src:
            digest = hashlib.file_digest(src, 'sha256').hexdigest()
        (stage / 'SHA256.txt').write_text(f'{digest}  {binary.name}\n', encoding='utf-8')
        stage.rename(destination)
    dist_exe = destination / binary.name
    with dist_exe.open('rb') as src:
        if hashlib.file_digest(src, 'sha256').hexdigest() != digest:
            raise RuntimeError('构建产物校验失败')
    print(f'Windows {version}: {dist_exe.stat().st_size / (1024 * 1024):.1f} MiB, SHA256={digest}')
    return dist_exe


if __name__ == "__main__":
    build_exe()
