@echo off

chcp 65001 >nul

cd /d "%~dp0"

title Online Mobile Chat

python -m pip install -r requirements.txt

python app.py

pause