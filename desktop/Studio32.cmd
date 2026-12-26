@echo off
cd /d "%~dp0"
python -B studio32.py
if errorlevel 1 pause
