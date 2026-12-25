@echo off
cd /d "%~dp0"
python -B visual24.py 
if errorlevel 1 pause
