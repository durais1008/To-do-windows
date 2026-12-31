"""将当前源码打成独立的本地体验包，复用正式构建的测试和自检。"""
from __future__ import annotations

import hashlib
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent


def file_digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def copy_build_inputs(project: Path) -> None:
    inputs = [ROOT / name for name in ('main.py', 'build_exe.py', 'assets/app_icon.ico')]
    for directory in ('src', 'tests'):
        inputs.extend((ROOT / directory).rglob('*.py'))
    for source in inputs:
        target = project / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def build_preview() -> Path:
    output = ROOT / 'dist' / 'preview'
    output.mkdir(parents=True, exist_ok=True)
    scratch = ROOT.parent / '.tmpfiles'
    with tempfile.TemporaryDirectory(dir=scratch if scratch.is_dir() else output) as tmp:
        work = Path(tmp)
        project = work / 'source'
        copy_build_inputs(project)
        version = runpy.run_path(str(project / 'src' / '__init__.py'))['__version__']
        if not re.fullmatch(r'\d+\.\d+\.\d+', version):
            raise ValueError(f'无法识别版本号：{version}')
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')[:19]
        name = f'桌面待办浮窗-v{version}-体验包-{stamp}'
        destination = output / name
        if destination.exists():
            raise FileExistsError(f'体验包已存在，不覆盖：{destination}')

        print('正在打包当前源码（含尚未提交的改动）。请等待测试、构建和自检完成。', flush=True)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', TODO_LIVE_DESKTOP='0',
                   PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', TEMP=tmp, TMP=tmp,
                   PYINSTALLER_CONFIG_DIR=tmp, TODO_BUILD_TEMP=tmp)
        subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(project / 'build_exe.py')],
                       cwd=project, env=env, check=True)

        staged = project / 'dist' / f'v{version}'
        exe = staged / '桌面待办浮窗.exe'
        checksum = staged / 'SHA256.txt'
        expected = checksum.read_text(encoding='utf-8').split()[0]
        if file_digest(exe) != expected:
            raise ValueError('EXE 校验失败，未输出体验包。')
        guide = staged / '使用说明.md'
        shutil.copyfile(ROOT / 'README.md', guide)
        archive = staged / f'{name}.zip'
        contents = (exe, checksum, guide)
        with ZipFile(archive, 'x', ZIP_DEFLATED, compresslevel=3) as package:
            for path in contents:
                package.write(path, path.name)
        with ZipFile(archive) as package:
            if package.namelist() != [path.name for path in contents] or package.testzip() is not None:
                raise ValueError('ZIP 文件清单或完整性校验失败，未输出体验包。')
            with package.open(exe.name) as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                    raise ValueError('ZIP 内程序校验失败，未输出体验包。')
        # 平台为 Windows：移动目录时若目标已存在会报错，不会替换旧包。
        staged.rename(destination)
    print(f'\n打包成功：{destination}', flush=True)
    print(f'自己试用：双击 {exe.name}\n发给别人：发送 {archive.name}', flush=True)
    return destination


if __name__ == '__main__':
    try:
        build_preview()
    except subprocess.CalledProcessError as exc:
        print(f'\n打包未完成（退出码 {exc.returncode}）。请查看上方报错；未输出新体验包。', file=sys.stderr)
        raise SystemExit(1) from None
    except (OSError, ValueError) as exc:
        print(f'\n打包失败：{exc}', file=sys.stderr)
        raise SystemExit(1) from None
