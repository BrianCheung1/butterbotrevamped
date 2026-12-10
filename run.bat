@echo off
:: Start ButterBot with the project's virtual environment (.venv).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo No .venv found. Create it first: py -3.13 -m venv .venv
    pause
    exit /b 1
)
".venv\Scripts\python.exe" main.py
pause
