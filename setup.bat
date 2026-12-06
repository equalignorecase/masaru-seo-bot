@echo off
setlocal EnableDelayedExpansion

cd /d "%~dp0"

set "PYTHON_CMD="

where py >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3.12 -c "import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)" >nul 2>&1
    if !ERRORLEVEL!==0 (
        set "PYTHON_CMD=py -3.12"
        goto :run_bootstrap
    )
    py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)" >nul 2>&1
    if !ERRORLEVEL!==0 (
        set "PYTHON_CMD=py -3"
        goto :run_bootstrap
    )
)

where python >nul 2>&1
if %ERRORLEVEL%==0 (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)" >nul 2>&1
    if !ERRORLEVEL!==0 (
        set "PYTHON_CMD=python"
        goto :run_bootstrap
    )
)

echo [WARN] Python 3.12+ not found on this Windows machine.
set /p "INSTALL_PY=Install Python 3.12 automatically via winget? [Y/n]: "
if /i "%INSTALL_PY%"=="n" (
    echo Please install Python 3.12+ from https://www.python.org/downloads/windows/ and re-run setup.bat
    pause
    exit /b 1
)

where winget >nul 2>&1
if not %ERRORLEVEL%==0 (
    echo [ERROR] winget is not available. Please install Python 3.12+ from https://www.python.org/downloads/windows/
    pause
    exit /b 1
)

winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
if not %ERRORLEVEL%==0 (
    echo [ERROR] Python installation failed. Please install manually from https://www.python.org/downloads/windows/
    pause
    exit /b 1
)

echo [INFO] Python 3.12 installed. Please close and re-run setup.bat so PATH refreshes.
pause
exit /b 0

:run_bootstrap
echo [OK] Using Python command: %PYTHON_CMD%
%PYTHON_CMD% scripts\bootstrap.py %*
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo [ERROR] Setup failed with exit code %EXIT_CODE%.
    pause
    exit /b %EXIT_CODE%
)
pause
exit /b 0
