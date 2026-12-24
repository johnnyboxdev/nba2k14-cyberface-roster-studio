@echo off
setlocal EnableExtensions
title Build Standalone EXE - NBA 2K14 Studio
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Run Launch_2K14_Studio.bat once first to create .venv.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m pip install pyinstaller
".venv\Scripts\pyinstaller.exe" --noconfirm --onefile --name "NBA2K14_Studio" --add-data "web;web" app.py
echo.
echo Done! Your standalone EXE is in: dist\NBA2K14_Studio.exe
pause
