@echo off
setlocal
cd /d "%~dp0"

set "INSTALL_DIR=%LOCALAPPDATA%\Programs\BITMOI MED"
set "DESKTOP_SHORTCUT=%USERPROFILE%\Desktop\BITMOI MED.lnk"
set "START_MENU_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs"
set "START_MENU_SHORTCUT=%START_MENU_DIR%\BITMOI MED.lnk"

echo Installing BITMOI MED for the current Windows user...
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%"

robocopy "%~dp0" "%INSTALL_DIR%" app.py desktop_app.py requirements.txt setup.cmd /NFL /NDL /NJH /NJS
if errorlevel 8 goto failed
robocopy "%~dp0templates" "%INSTALL_DIR%\templates" /E /NFL /NDL /NJH /NJS
if errorlevel 8 goto failed
robocopy "%~dp0static" "%INSTALL_DIR%\static" /E /NFL /NDL /NJH /NJS
if errorlevel 8 goto failed

pushd "%INSTALL_DIR%"
call setup.cmd
if errorlevel 1 (
    popd
    goto failed
)
popd

set "BITMOI_INSTALL_DIR=%INSTALL_DIR%"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
    "$installDir = $env:BITMOI_INSTALL_DIR; " ^
    "$shell = New-Object -ComObject WScript.Shell; " ^
    "$shortcuts = @($env:USERPROFILE + '\Desktop\BITMOI MED.lnk', $env:APPDATA + '\Microsoft\Windows\Start Menu\Programs\BITMOI MED.lnk'); " ^
    "foreach ($path in $shortcuts) { " ^
    "$shortcut = $shell.CreateShortcut($path); " ^
    "$shortcut.TargetPath = Join-Path $installDir '.venv\Scripts\pythonw.exe'; " ^
    "$shortcut.Arguments = '\"' + (Join-Path $installDir 'desktop_app.py') + '\"'; " ^
    "$shortcut.WorkingDirectory = $installDir; " ^
    "$shortcut.Description = 'Open BITMOI MED pharmacy management'; " ^
    "$shortcut.IconLocation = '%SystemRoot%\System32\shell32.dll,13'; " ^
    "$shortcut.Save(); " ^
    "}"
if errorlevel 1 goto failed

echo.
echo BITMOI MED installed successfully.
echo Use the BITMOI MED shortcut on your Desktop or Start Menu.
exit /b 0

:failed
echo.
echo BITMOI MED installation failed. Review the errors above.
exit /b 1
