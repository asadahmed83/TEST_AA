@echo off
cd /d "%~dp0"
title Men's Clothing Assistant

where py >nul 2>nul && (set PY=py) || (set PY=python)
%PY% --version >nul 2>nul || (
  echo Python is not installed. Run:  winget install Python.Python.3.12
  pause
  exit /b 1
)

if not exist .venv (
  echo Setting up for the first time, this takes a minute...
  %PY% -m venv .venv || (echo Could not create the virtual environment. & pause & exit /b 1)
)

call .venv\Scripts\activate.bat
pip install -q -r requirements.txt || (echo Installing packages failed. & pause & exit /b 1)

if not exist .env (
  copy .env.example .env >nul
  echo.
  echo A .env file was created. Open it in Notepad, put your ANTHROPIC_API_KEY after the = sign, save it, then run START.bat again.
  notepad .env
  pause
  exit /b 0
)

echo Starting the app at http://localhost:8000  (close this window to stop it)
start "" http://localhost:8000
uvicorn app:app --port 8000
pause
