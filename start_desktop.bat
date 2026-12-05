@echo off
setlocal
cd /d "%~dp0"
title CellDopeEnum Doping Configuration Enumerator

if not exist "run_desktop.py" (
    echo.
    echo [ERROR] run_desktop.py was not found next to this launcher.
    echo Please keep start_desktop.bat in the project root folder.
    echo.
    pause
    exit /b 1
)

where pythonw >nul 2>nul
if errorlevel 1 goto no_python

start "" pythonw "run_desktop.py" %*
exit /b 0

:no_python
echo.
echo [ERROR] pythonw was not found on PATH.
echo.
echo Please install Python 3.10 or newer and tick these options:
echo    - Add python.exe to PATH
echo    - tcl/tk and IDLE
echo Then double-click start_desktop.bat again.
echo.
echo If Python is installed but not on PATH, run this from the project folder:
echo    python -m pip install -r requirements.txt
echo    python run_desktop.py
echo.
pause
exit /b 1
