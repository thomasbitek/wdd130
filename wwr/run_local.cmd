@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\waitress-serve.exe" (
    echo Run setup.cmd first.
    exit /b 1
)
set BITMOI_COOKIE_SECURE=0
echo Starting local-only BITMOI MED at http://127.0.0.1:8080
echo Local HTTP is only for the pharmacy computer. Use the HTTPS LAN setup for shared staff access.
.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8080 --threads=8 --call app:create_app
