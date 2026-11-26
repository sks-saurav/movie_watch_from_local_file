@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=C:\Users\saura\AppData\Local\Python\bin\python.exe"
if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE=python"
)

echo Starting Local Movie Browser...
"%PYTHON_EXE%" app.py
pause
