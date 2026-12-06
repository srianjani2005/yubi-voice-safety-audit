@echo off
setlocal
title Yubi Voice Safety Audit Server
cd /d "%~dp0"

set "PY_EXE=%~dp0.venv\Scripts\python.exe"
if not exist "%PY_EXE%" (
    set "PY_EXE=python"
)

echo Checking if server is already running at http://127.0.0.1:8000 ...
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/v1/health' -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }"
if %errorlevel%==0 (
    echo Server is already running. Opening http://127.0.0.1:8000 in your browser...
    start "" "http://127.0.0.1:8000"
    exit /b 0
)

echo Starting Yubi Voice Agent Safety ^& Invariant Verification server...
echo Keep this window open while using the dashboard in Chrome. Press Ctrl+C to stop.
start "" /min powershell -NoProfile -Command "for ($i=0; $i -lt 40; $i++) { Start-Sleep -Milliseconds 500; try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/v1/health' -UseBasicParsing -TimeoutSec 1; if ($r.StatusCode -eq 200) { Start-Process 'http://127.0.0.1:8000'; break } } catch {} }"

"%PY_EXE%" -m src.main --seed
if %errorlevel% neq 0 (
    echo.
    echo Server exited with an error. Check that .venv dependencies are installed: pip install -r requirements.txt
    pause
)
