@echo off
cd /d "%~dp0"
echo Starting Resflow Control at http://127.0.0.1:8765
".venv\Scripts\python.exe" dashboard_app.py
pause
