@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "VENV_PY=.venv\Scripts\python.exe"
set "VENV_OK="
if exist "%VENV_PY%" (
    "%VENV_PY%" -c "import PySide6, PIL" >nul 2>&1
    if not errorlevel 1 set "VENV_OK=1"
)

if defined VENV_OK goto :run

if exist ".venv" (
    echo [MediaConverter] Existing virtual environment is not usable on this computer. Rebuilding...
    rmdir /s /q ".venv"
)

set "PY="
call :check_python "%PYTHON_EXE%"
if not defined PY (
    for /f "delims=" %%I in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do if not defined PY set "PY=%%I"
)
if not defined PY (
    for /f "delims=" %%I in ('where python 2^>nul') do if not defined PY call :check_python "%%I"
)
if not defined PY (
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if not defined PY call :check_python "%%~D\python.exe"
)
if not defined PY (
    for /d %%D in ("C:\Python3*") do if not defined PY call :check_python "%%~D\python.exe"
)
if not defined PY (
    echo [MediaConverter] Python 3.12+ was not found.
    echo Please install Python 3.12 or newer, or set PYTHON_EXE to python.exe and retry.
    pause
    exit /b 1
)

echo [MediaConverter] Using Python: %PY%
echo [MediaConverter] Creating virtual environment...
"%PY%" -m venv .venv
if errorlevel 1 (
    echo [MediaConverter] Failed to create virtual environment.
    pause
    exit /b 1
)
echo [MediaConverter] Installing dependencies ^(PySide6-Essentials, Pillow^)...
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
)
if errorlevel 1 (
    echo [MediaConverter] Failed to install dependencies. Check your network connection and retry.
    pause
    exit /b 1
)

:run
start "" ".venv\Scripts\pythonw.exe" -m app.main
endlocal
goto :eof

:check_python
if defined PY goto :eof
if "%~1"=="" goto :eof
if not exist "%~1" goto :eof
"%~1" -c "import sys; sys.exit(0 if sys.version_info[0]*100+sys.version_info[1] >= 312 else 1)" >nul 2>&1
if not errorlevel 1 set "PY=%~1"
goto :eof
