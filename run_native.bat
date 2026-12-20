@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=C:\Users\Mac GunJon\AppData\Local\Programs\Python\Python313\python.exe"
if not exist "%PYTHON%" (
  where py >nul 2>nul
  if not errorlevel 1 set "PYTHON=py -3.13"
)
if not exist "%PYTHON%" (
  where python >nul 2>nul
  if not errorlevel 1 set "PYTHON=python"
)
"%PYTHON%" -c "import fastapi,uvicorn,aiosqlite,psutil" >nul 2>nul
if errorlevel 1 "%PYTHON%" -m pip install -r backend\requirements.txt
"%PYTHON%" run_native.py
