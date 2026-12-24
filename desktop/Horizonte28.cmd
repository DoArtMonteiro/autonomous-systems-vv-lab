@echo off
cd /d "%~dp0"
python -B horizonte28.py
if errorlevel 1 pause
