@echo off
setlocal

set "INSTALL_DIR=%LOCALAPPDATA%\Programs\BITMOI MED"
set "DESKTOP_SHORTCUT=%USERPROFILE%\Desktop\BITMOI MED.lnk"
set "START_MENU_SHORTCUT=%APPDATA%\Microsoft\Windows\Start Menu\Programs\BITMOI MED.lnk"

if exist "%DESKTOP_SHORTCUT%" del /q "%DESKTOP_SHORTCUT%"
if exist "%START_MENU_SHORTCUT%" del /q "%START_MENU_SHORTCUT%"
if exist "%INSTALL_DIR%" rmdir /s /q "%INSTALL_DIR%"

echo BITMOI MED has been removed.
echo Your local database and settings were kept in "%LOCALAPPDATA%\BITMOI MED\Data".
exit /b 0
