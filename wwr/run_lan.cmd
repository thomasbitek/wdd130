@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\waitress-serve.exe" (
    echo Run setup.cmd first.
    exit /b 1
)
set BITMOI_COOKIE_SECURE=1
echo Starting BITMOI MED on 127.0.0.1:8080 behind the HTTPS reverse proxy.
echo Start Caddy with the included Caddyfile. Do not expose port 8080 to the LAN.
.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8080 --threads=8 --call app:create_app
