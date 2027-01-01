
@echo off
chcp 65001 >nul
title Connect Private Messenger

cd /d "%~dp0"

echo =====================================
echo       CONNECT PRIVATE MESSENGER
echo =====================================
echo.

if not exist "static" mkdir static
if not exist "uploads" mkdir uploads
if not exist "database" mkdir database

echo Checking Python...
python --version
if errorlevel 1 (
    echo Python is not installed.
    pause
    exit /b 1
)

echo.
echo Installing requirements...
python -m pip install -r requirements.txt

if errorlevel 1 (
    echo Package installation failed.
    pause
    exit /b 1
)

echo.
echo Starting Connect...

set "PORT=8765"
set "COOKIE_SECURE=0"
set "CONNECT_SECRET=CHANGE_THIS_TO_A_LONG_RANDOM_SECRET_64_CHARS"

python app.py

pause
