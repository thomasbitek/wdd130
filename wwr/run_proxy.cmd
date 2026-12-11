@echo off
setlocal
cd /d "%~dp0"
set "CADDY_EXE="

for /d %%D in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\CaddyServer.Caddy_*") do (
    if exist "%%~fD\caddy.exe" set "CADDY_EXE=%%~fD\caddy.exe"
)
if not defined CADDY_EXE (
    for /f "delims=" %%C in ('where caddy.exe 2^>nul') do if not defined CADDY_EXE set "CADDY_EXE=%%C"
)
if not defined CADDY_EXE (
    echo Caddy was not found. Install it on this server with: winget install --id CaddyServer.Caddy --exact
    exit /b 1
)

"%CADDY_EXE%" run --config "%~dp0Caddyfile"
