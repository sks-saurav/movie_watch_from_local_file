@echo off
setlocal
cd /d "%~dp0"

set "PYTHONW_EXE=C:\Users\saura\AppData\Local\Python\bin\pythonw.exe"
if not exist "%PYTHONW_EXE%" (
    where pythonw >nul 2>nul
    if not errorlevel 1 (
        set "PYTHONW_EXE=pythonw"
    ) else (
        set "PYTHONW_EXE=python"
    )
)

start "" "%PYTHONW_EXE%" app.py
