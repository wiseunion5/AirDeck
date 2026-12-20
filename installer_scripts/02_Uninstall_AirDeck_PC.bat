@echo off
chcp 65001 >nul
title Uninstall AirDeck
echo ============================================================
echo                   UNINSTALL AIRDECK (PC)
echo ============================================================
echo.
echo Tindakan ini akan menghapus instalasi AirDeck di:
echo   %LOCALAPPDATA%\AirDeck
echo (termasuk folder screenshots, recordings, dan downloads jika berada di sana).
echo.
set /p "CONFIRM=Ketik Y lalu tekan Enter untuk melanjutkan uninstall: "
if /I not "%CONFIRM%"=="Y" (
    echo Uninstall dibatalkan.
    echo.
    pause
    exit /b 0
)

echo.
echo Menutup AirDeck, scrcpy, dan adb...
taskkill /F /IM AirDeck.exe >nul 2>&1
taskkill /F /IM scrcpy.exe >nul 2>&1
taskkill /F /IM adb.exe >nul 2>&1
timeout /t 1 /nobreak >nul

echo Menghapus Auto-start Windows, cache sesi, dan pintasan Desktop / Start Menu...
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "AirDeck" /f >nul 2>&1
reg delete "HKCU\Software\KloningHP" /f >nul 2>&1
if exist "%TEMP%\airdeck_brand_icons_v1" rmdir /S /Q "%TEMP%\airdeck_brand_icons_v1"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) 'AirDeck.lnk') -Force -ErrorAction SilentlyContinue; " ^
  "Remove-Item (Join-Path ([Environment]::GetFolderPath('Programs')) 'AirDeck.lnk') -Force -ErrorAction SilentlyContinue;"

echo Menghapus folder instalasi "%LOCALAPPDATA%\AirDeck" ...
if exist "%LOCALAPPDATA%\AirDeck" rmdir /S /Q "%LOCALAPPDATA%\AirDeck"

echo.
echo AirDeck berhasil dihapus dari PC ini.
echo.
pause
