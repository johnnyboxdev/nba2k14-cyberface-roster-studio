@echo off
setlocal
title NBA 2K14 Cyberface ^& Roster Studio
cd /d "%~dp0"

echo ============================================================
echo   NBA 2K14 Cyberface ^& Roster Studio
echo ============================================================
echo.

set "PY_CMD="
where py >nul 2>&1 && set "PY_CMD=py -3"
if "%PY_CMD%"=="" (
    where python >nul 2>&1 && set "PY_CMD=python"
)

if "%PY_CMD%"=="" (
    echo [ERROR] Python 3 was not found on this PC.
    echo Please install Python 3.10+ from https://www.python.org/downloads/
    echo Make sure to check "Add Python to PATH" during installation.
    echo.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/2] First-time setup: creating virtual environment...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
    echo [2/2] Installing Pillow (texture & DDS engine)...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install Pillow. Check your internet connection.
        pause
        exit /b 1
    )
    echo Setup complete!
    echo.
)

echo Launching NBA 2K14 Studio in your browser...
".venv\Scripts\python.exe" app.py
pause
