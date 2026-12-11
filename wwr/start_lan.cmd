@echo off
setlocal
cd /d "%~dp0"

start "BITMOI MED backend" /D "%~dp0" "%~dp0run_lan.cmd"
start "BITMOI MED HTTPS" /D "%~dp0" "%~dp0run_proxy.cmd"
