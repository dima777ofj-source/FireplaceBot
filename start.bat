@echo off
setlocal
cd /d "%~dp0"
echo Starting FireplaceRelax-AI Telegram bot setup...

where py >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python launcher "py" was not found. Install Python from python.org and enable Add Python to PATH.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  py -m venv .venv
  if errorlevel 1 (
    echo ERROR: Could not create virtual environment.
    pause
    exit /b 1
  )
)

echo Installing requirements...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto install_error
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto install_error

if not exist ".env" (
  copy /y .env.example .env >nul
  echo.
  echo Created .env. Open it in Notepad and add your NEW Telegram token and YouTube API key.
  echo Then run start.bat again.
  notepad .env
  pause
  exit /b 0
)

echo Starting bot...
".venv\Scripts\python.exe" bot.py
echo.
echo Bot process stopped. Check any error message above.
pause
exit /b 0

:install_error
echo ERROR: Dependency installation failed. Check your internet connection and Python installation.
pause
exit /b 1
