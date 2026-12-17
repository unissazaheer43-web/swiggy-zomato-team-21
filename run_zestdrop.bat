@echo off
cd /d "%~dp0"
echo Starting ZestDrop Food Delivery & Cleaned Operations Platform...
echo Open http://127.0.0.1:8000 in your browser.
.venv\Scripts\python.exe server.py
pause

