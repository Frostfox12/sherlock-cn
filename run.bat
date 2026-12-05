@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
where python >nul 2>nul
if errorlevel 1 (
  echo [!] Python not found in PATH. Install Python 3.10+ first.
  pause
  exit /b 1
)
python "%~dp0sherlock_term.py" %*
echo.
pause
