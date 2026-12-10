@echo off
chcp 65001 >nul
title SKM - Setup
cd /d "%~dp0"

if not exist "runtime\python.exe" (
  echo   [X] runtime folder missing - please extract the zip again
  pause
  exit /b 1
)

echo   runtime: %CD%\runtime\python.exe
"runtime\python.exe" "tools\setup.py"
if errorlevel 1 (
  echo.
  echo   [X] setup failed, see data\setup.log
  pause
)
exit /b 0