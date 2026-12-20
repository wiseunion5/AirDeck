@echo off
chcp 65001 >nul
title Uninstall AirDeck
echo ============================================================
echo                   UNINSTALL AIRDECK (PC)
echo ============================================================
echo.
echo Menutup AirDeck, scrcpy, dan adb...
taskkill /F /IM AirDeck.exe >nul 2>&1
taskkill /F /IM scrcpy.exe >nul 2>&1
taskkill /F /IM adb.exe >nul 2>&1
timeout /t 1 /nobreak >nul

echo Menghapus Auto-start Windows dan pintasan Desktop / Start Menu...
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "AirDeck" /f >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) 'AirDeck.lnk') -Force -ErrorAction SilentlyContinue; " ^
  "Remove-Item (Join-Path ([Environment]::GetFolderPath('Programs')) 'AirDeck.lnk') -Force -ErrorAction SilentlyContinue;"

echo Menghapus folder instalasi %LOCALAPPDATA%\AirDeck ...
if exist "%LOCALAPPDATA%\AirDeck" rmdir /S /Q "%LOCALAPPDATA%\AirDeck"

echo.
echo AirDeck berhasil dihapus dari PC ini.
echo.
pause
