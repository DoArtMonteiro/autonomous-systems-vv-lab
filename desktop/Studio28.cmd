@echo off
cd /d "%~dp0"
python -B studio28.py
if errorlevel 1 pause
