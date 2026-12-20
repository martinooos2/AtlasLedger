@echo off
setlocal
cd /d "%~dp0"
title Atlas Ledger - local server
if not exist ".venv\Scripts\python.exe" goto setup
".venv\Scripts\python.exe" -B app.py
if errorlevel 1 pause
exit /b
:setup
echo Follow the installation steps in README.md to create the local environment.
pause
