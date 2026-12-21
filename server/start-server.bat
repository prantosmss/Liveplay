@echo off
cd /d "%~dp0"
echo Starting Liveplay server...
python server.py
echo.
echo Server stopped.
pause
