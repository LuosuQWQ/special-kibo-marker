@echo off
chcp 65001 >nul
title SKM - diagnose
cd /d "%~dp0.."
if not exist "runtime\python.exe" (
  echo   [X] runtime missing
  pause
  exit /b 1
)
"runtime\python.exe" "program\diag_report.py"
echo.
echo   Report saved in: %CD%\data\
pause