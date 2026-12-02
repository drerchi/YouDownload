@echo off
REM Launch the YouDownload web UI, then open it in the browser.
cd /d "%~dp0"
start "" http://localhost:8000
python -m webapp.server
pause
