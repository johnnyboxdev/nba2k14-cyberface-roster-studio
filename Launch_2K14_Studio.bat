@echo off
setlocal EnableExtensions
title NBA 2K14 Cyberface and Roster Studio
cd /d "%~dp0"

echo ============================================================
echo   NBA 2K14 Cyberface and Roster Studio
echo ============================================================
echo.

if not exist "app.py" (
    echo [ERROR] app.py was not found next to this launcher.
    echo Please EXTRACT the ZIP file first, then run Launch_2K14_Studio.bat
    echo from the extracted folder.
    echo.
    pause
    exit /b 1
)

set "PY_CMD="

py -3 --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3"

if defined PY_CMD goto :found_python
python --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=python"

if defined PY_CMD goto :found_python
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
    if exist "%%~D\python.exe" (
        "%%~D\python.exe" --version >nul 2>&1
        if not errorlevel 1 set PY_CMD="%%~D\python.exe"
    )
)

if defined PY_CMD goto :found_python
echo [ERROR] Python 3 was not found on this PC.
echo.
echo Please install Python 3.11 or 3.12 from:
echo   https://www.python.org/downloads/
echo Make sure to check "Add python.exe to PATH" during setup,
echo then double-click Launch_2K14_Studio.bat again.
echo.
pause
exit /b 1

:found_python
echo Using Python: %PY_CMD%
echo.

if exist ".venv\Scripts\python.exe" goto :launch_app

echo [1/2] First-time setup: creating virtual environment...
%PY_CMD% -m venv .venv
if errorlevel 1 (
    echo [ERROR] Failed to create virtual environment.
    echo.
    pause
    exit /b 1
)

echo [2/2] Installing Pillow for texture and DDS encoding...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install Pillow. Check your internet connection.
    echo.
    pause
    exit /b 1
)
echo Setup complete!
echo.

:launch_app
echo Launching NBA 2K14 Studio in your browser...
".venv\Scripts\python.exe" app.py
if errorlevel 1 (
    echo.
    echo [ERROR] The studio exited with an error. See details above.
)
echo.
pause
