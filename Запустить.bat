@echo off
cd /d "%~dp0"
python code\app.py || py code\app.py
pause
