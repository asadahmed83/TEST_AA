@echo off
REM Update Data Copilot from GitHub, then build and start it with Docker.
REM Double-click this file, then open http://localhost:8002

REM Run from this file's folder, wherever it was launched from.
cd /d "%~dp0"

echo === git pull ===
git pull
if errorlevel 1 (
  echo.
  echo git pull failed - fix the problem above, then run this again.
  pause
  exit /b 1
)

echo.
echo === docker compose up --build ===
echo Open http://localhost:8002 once you see "Uvicorn running". Press Ctrl+C to stop.
docker compose up --build

echo.
pause
