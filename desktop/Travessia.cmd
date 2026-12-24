@echo off
cd /d "%~dp0"
python -B travessia.py
if errorlevel 1 pause
