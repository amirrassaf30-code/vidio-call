
@echo off
chcp 65001 >nul
title Local WiFi Chat

cd /d "%~dp0"

echo.
echo ==========================================
echo          LOCAL WIFI CHAT
echo ==========================================
echo.

if not exist ".venv" (
    echo Creating virtual environment...
    python -m venv .venv
)

call .venv\Scripts\activate.bat

echo Installing requirements...
python -m pip install -r requirements.txt

if errorlevel 1 (
    echo.
    echo ERROR: Package installation failed.
    pause
    exit /b 1
)

echo.
echo Starting Local WiFi Chat...
echo.

python app.py

echo.
echo Server stopped.
pause
