@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "STAGING=%TEMP%\MediaConverter_share_%RANDOM%"
set "ZIP=%~dp0MediaConverter-Source.zip"

echo [MediaConverter] Packing source package...
robocopy "%~dp0." "%STAGING%" /E /XD .venv data temp tmp __pycache__ /XF *.zip *.pyc >nul
if errorlevel 8 (
    echo [MediaConverter] Failed to copy files for packaging.
    pause
    exit /b 1
)

if exist "%ZIP%" del /q "%ZIP%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path '%STAGING%\*' -DestinationPath '%ZIP%' -Force"
set "RC=%ERRORLEVEL%"
rmdir /s /q "%STAGING%" >nul 2>&1
if not "%RC%"=="0" (
    echo [MediaConverter] Failed to create zip archive.
    pause
    exit /b 1
)

echo [MediaConverter] Done: %ZIP%
echo [MediaConverter] Recipients need Python 3.12+ and FFmpeg installed (see README.md).
pause
endlocal
