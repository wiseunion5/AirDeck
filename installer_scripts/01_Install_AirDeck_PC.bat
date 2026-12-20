@echo off
chcp 65001 >nul
title Installer AirDeck - Virtual Android Controller
echo ============================================================
echo        INSTALLER AIRDECK - VIRTUAL ANDROID CONTROLLER
echo ============================================================
echo.
set "SRC=%~dp0app_files"
set "DEST=%LOCALAPPDATA%\AirDeck"

if not exist "%SRC%\AirDeck.exe" (
    echo [ERROR] Folder app_files tidak ditemukan!
    echo Pastikan kamu sudah MENGEKSTRAK seluruh isi file ZIP terlebih dahulu.
    echo.
    pause
    exit /b 1
)

echo [1/3] Menutup AirDeck, scrcpy, dan adb lama (jika sedang berjalan)...
taskkill /F /IM AirDeck.exe >nul 2>&1
taskkill /F /IM scrcpy.exe >nul 2>&1
taskkill /F /IM adb.exe >nul 2>&1
timeout /t 1 /nobreak >nul

echo [2/3] Memasang AirDeck ke "%DEST%" ...
if not exist "%DEST%" mkdir "%DEST%"
xcopy "%SRC%\*" "%DEST%\" /E /I /Y /Q >nul
if errorlevel 1 (
    echo [ERROR] Gagal menyalin berkas ke "%DEST%". Pastikan tidak ada berkas yang sedang terkunci.
    echo.
    pause
    exit /b 1
)

echo [3/3] Membuat pintasan di Desktop dan Start Menu...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$dest = Join-Path $env:LOCALAPPDATA 'AirDeck'; " ^
  "$exe = Join-Path $dest 'AirDeck.exe'; " ^
  "$ws = New-Object -ComObject WScript.Shell; " ^
  "foreach ($d in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) { " ^
  "  $s = $ws.CreateShortcut((Join-Path $d 'AirDeck.lnk')); " ^
  "  $s.TargetPath = $exe; " ^
  "  $s.Arguments = ''; " ^
  "  $s.WorkingDirectory = $dest; " ^
  "  $s.IconLocation = ($exe + ',0'); " ^
  "  $s.Description = 'AirDeck - Virtual Android Controller'; " ^
  "  $s.Save(); " ^
  "}"

echo.
echo ============================================================
echo  BERHASIL! AirDeck sudah terpasang di Desktop dan Start Menu.
echo  Tips: Install juga AirDeck_Android.apk di folder 03_Aplikasi_HP_Android ke HP kamu.
echo ============================================================
echo.
start "" "%DEST%\AirDeck.exe"
timeout /t 4 >nul
