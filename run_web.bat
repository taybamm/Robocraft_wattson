@echo off
rem Opens the Wattson web interface at http://localhost:8000 . Run setup.bat once first.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
echo The Wattson interface opens in your browser in a few seconds: http://localhost:8000
echo Close this window to stop it.
start "" /min cmd /c "timeout /t 5 >nul & start http://localhost:8000"
".venv\Scripts\python.exe" -m uvicorn wattson.api:app --port 8000
pause
