@echo off
rem Atuo launcher: double-click this file to open the menu.
rem You can also pass a command, for example:  atuo.bat scan
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if not errorlevel 1 (
    py -3 "%~dp0atuo.py" %*
    goto done
)

rem "python" may be the Microsoft Store shortcut, so check that it really runs.
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>nul
if not errorlevel 1 (
    python "%~dp0atuo.py" %*
    goto done
)

echo.
echo   Python 3.8 or newer is needed to run Atuo.
echo   1. Download Python from https://www.python.org/downloads/
echo   2. In the installer, tick "Add python.exe to PATH".
echo   3. Double-click atuo.bat again.

:done
echo.
pause
