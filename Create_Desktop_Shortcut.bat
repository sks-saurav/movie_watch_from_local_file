@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=C:\Users\saura\AppData\Local\Python\bin\python.exe"
if not exist "%PYTHON_EXE%" (
    where python >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON_EXE=python"
    )
)

"%PYTHON_EXE%" scripts\create_shortcut.py
if errorlevel 1 (
    echo.
    echo Failed to create Desktop shortcut.
    pause
    exit /b 1
)

echo.
echo Desktop shortcut "CINEVAULT" created with the CineVault icon!
timeout /t 3 >nul
