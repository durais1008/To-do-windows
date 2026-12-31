@echo off
setlocal
chcp 65001 >nul
title Desktop Todo - Build Preview
set "build_exit=1"
pushd "%~dp0"
if errorlevel 1 goto :bad_directory

call :probe "%~dp0.venv\Scripts\python.exe"
if not errorlevel 1 goto :build
call :probe "%~dp0..\.tmpfiles\todo-env\Scripts\python.exe"
if not errorlevel 1 goto :build

echo [ERROR] No prepared Python build environment found.
echo See README.md - Local preview build.
goto :finish

:build
"%build_python%" -I -B -X utf8 "%~dp0build_preview.py"
set "build_exit=%ERRORLEVEL%"
goto :finish

:probe
if not exist "%~1" exit /b 1
"%~1" -I -B -c "import sys,PyInstaller; from PyQt6 import QtCore; sys.exit(sys.version_info < (3, 12))" >nul 2>&1
if errorlevel 1 exit /b 1
set "build_python=%~1"
exit /b 0

:bad_directory
echo [ERROR] Could not open the project directory.
goto :wait

:finish
popd

:wait
if /i "%~1"=="--no-pause" exit /b %build_exit%
echo.
pause
exit /b %build_exit%
