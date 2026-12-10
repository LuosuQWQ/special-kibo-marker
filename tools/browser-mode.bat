@echo off
chcp 65001 >nul
cd /d "%~dp0.."
echo   browser mode (troubleshooting)
"runtime\python.exe" -u "program\app.py"
pause