@echo off
setlocal EnableExtensions
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [MediaConverter] Virtual environment not found. Run start.bat first.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m pip --version >nul 2>&1
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m ensurepip --upgrade >nul 2>&1
)

".venv\Scripts\python.exe" -m pip show pyinstaller >nul 2>&1
if errorlevel 1 (
    echo [MediaConverter] Installing PyInstaller...
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --timeout 60 pyinstaller
    if errorlevel 1 (
        echo [MediaConverter] Failed to install PyInstaller.
        pause
        exit /b 1
    )
)

echo [MediaConverter] Building MediaConverter.exe ...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed --name MediaConverter --icon "app\assets\icons\app.ico" --add-data "app\assets;app\assets" --paths app --hidden-import PySide6.QtSvg run_media_converter.py
if errorlevel 1 (
    echo [MediaConverter] Build failed.
    pause
    exit /b 1
)

copy /y "dist\MediaConverter.exe" "MediaConverter.exe" >nul
echo [MediaConverter] Done: MediaConverter.exe (double-click to run, also copied to dist\MediaConverter.exe)
pause
endlocal
