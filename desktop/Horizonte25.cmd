@echo off
cd /d "%~dp0"
python -B horizonte25.py
if errorlevel 1 pause
