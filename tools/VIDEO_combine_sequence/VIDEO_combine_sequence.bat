:: LAUNCHER FOR VIDEO COMBINE SEQUENCE
:: Runs the tool with the project virtual environment (venv at repo root).
:: Keeps the console open on exit so errors stay visible.

@echo off
setlocal ENABLEEXTENSIONS

:: Bat lives in tools\VIDEO_combine_sequence\ -> project root is two levels up
cd /d "%~dp0"
set "PROJECT_ROOT=%~dp0..\.."
set "VENV_PYTHON=%PROJECT_ROOT%\venv\Scripts\python.exe"
set "TOOL_SCRIPT=%~dp0VIDEO_combine_sequence.py"

echo ===================================================
echo Video Combine Sequence Tool
echo ===================================================
echo [INFO] Tool:   %TOOL_SCRIPT%
echo [INFO] Python: %VENV_PYTHON%
echo.

if not exist "%VENV_PYTHON%" (
    echo [ERROR] venv python not found at:
    echo   %VENV_PYTHON%
    echo Run 00_install_and_launch.bat at the project root first.
    pause
    exit /b 1
)

if not exist "%TOOL_SCRIPT%" (
    echo [ERROR] Tool script not found:
    echo   %TOOL_SCRIPT%
    pause
    exit /b 1
)

"%VENV_PYTHON%" "%TOOL_SCRIPT%"
set "EXIT_CODE=%ERRORLEVEL%"

echo.
if %EXIT_CODE% NEQ 0 (
    echo [ERROR] Tool exited with code %EXIT_CODE%
) else (
    echo [INFO] Tool closed normally
)
pause
endlocal
