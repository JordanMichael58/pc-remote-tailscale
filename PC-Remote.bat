@echo off
rem PC Remote: opens its own "PC Remote" window running the server and the dashboard tab in your browser.
rem Ctrl+C in that window, or closing it, stops the server.
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" for /f "delims=" %%p in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do set "PY=%%p"
if not exist "%PY%" set "PY=python"
start "PC Remote" "%PY%" pc_remote.py %*
