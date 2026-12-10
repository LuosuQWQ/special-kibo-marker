@echo off
title Kibo Atlas - Admin Check
cd /d "%~dp0\.."
"runtime\python.exe" "tools\check_admin.py"
echo.
pause
