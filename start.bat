@echo off
rem Starts the Clipper web app and opens it in your browser.
cd /d "%~dp0"
if exist venv\Scripts\python.exe (
  venv\Scripts\python.exe server.py %*
) else (
  python server.py %*
)
pause
