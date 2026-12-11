@echo off
setlocal
cd /d "%~dp0"

where py.exe >nul 2>nul
if not errorlevel 1 goto use_launcher

if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" goto use_installed
where python.exe >nul 2>nul
if not errorlevel 1 goto use_python
echo Python 3.12 is required. Install it from python.org and run setup.cmd again.
exit /b 1

:use_launcher
py -3.12 -m venv .venv
if errorlevel 1 goto failed
goto install

:use_installed
"%LOCALAPPDATA%\Programs\Python\Python312\python.exe" -m venv .venv
if errorlevel 1 goto failed
goto install

:use_python
python -m venv .venv
if errorlevel 1 goto failed

:install
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo BITMOI MED dependencies installed in .venv.
exit /b 0

:failed
echo BITMOI MED setup failed. Review the error above and retry.
exit /b 1
