@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run setup.cmd first.
    exit /b 1
)
.venv\Scripts\python.exe -m flask --app "app:create_app" create-admin
if errorlevel 1 (
    echo Administrator account was not created.
    exit /b 1
)
