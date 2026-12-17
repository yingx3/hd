@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Starting monitoring feed daemon (Ctrl+C to stop)...
"%~dp0..\python\python.exe" -X utf8 "%~dp0collect_daemon.py" %*
pause