@echo off
setlocal
cd /d "%~dp0"

set "INSTALL_DIR=%LOCALAPPDATA%\Programs\BITMOI MED"
set "START_MENU_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs"

echo Installing BITMOI MED for the current Windows user...
set "SOURCE_DIR=%~dp0"
set "BITMOI_INSTALL_DIR=%INSTALL_DIR%"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
    "$source = $env:SOURCE_DIR; " ^
    "$destination = $env:BITMOI_INSTALL_DIR; " ^
    "New-Item -ItemType Directory -Force -Path $destination | Out-Null; " ^
    "Copy-Item -LiteralPath (Join-Path $source 'app.py') -Destination $destination -Force; " ^
    "Copy-Item -LiteralPath (Join-Path $source 'desktop_app.py') -Destination $destination -Force; " ^
    "Copy-Item -LiteralPath (Join-Path $source 'requirements.txt') -Destination $destination -Force; " ^
    "Copy-Item -LiteralPath (Join-Path $source 'setup.cmd') -Destination $destination -Force; " ^
    "Copy-Item -LiteralPath (Join-Path $source 'templates') -Destination $destination -Recurse -Force; " ^
    "Copy-Item -LiteralPath (Join-Path $source 'static') -Destination $destination -Recurse -Force"
if errorlevel 1 goto failed

pushd "%INSTALL_DIR%"
call setup.cmd
if errorlevel 1 (
    popd
    goto failed
)
popd

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
    "$installDir = $env:BITMOI_INSTALL_DIR; " ^
    "$shell = New-Object -ComObject WScript.Shell; " ^
    "$desktop = Join-Path ([Environment]::GetFolderPath('Desktop')) 'BITMOI MED.lnk'; " ^
    "$startMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\BITMOI MED.lnk'; " ^
    "$shortcuts = [string[]]@($desktop, $startMenu); " ^
    "foreach ($path in $shortcuts) { " ^
    "$shortcut = $shell.CreateShortcut($path); " ^
    "$shortcut.TargetPath = Join-Path $installDir '.venv\Scripts\pythonw.exe'; " ^
    "$shortcut.Arguments = '\"' + (Join-Path $installDir 'desktop_app.py') + '\"'; " ^
    "$shortcut.WorkingDirectory = $installDir; " ^
    "$shortcut.Description = 'Open BITMOI MED pharmacy management'; " ^
    "$shortcut.IconLocation = Join-Path $env:SystemRoot 'System32\shell32.dll,13'; " ^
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
