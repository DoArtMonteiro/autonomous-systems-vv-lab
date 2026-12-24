@echo off
cd /d "%~dp0"
python -B visual24.py --approve
if errorlevel 1 pause
