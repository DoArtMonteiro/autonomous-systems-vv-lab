@echo off
cd /d "%~dp0"
python -B studio29.py
if errorlevel 1 pause
