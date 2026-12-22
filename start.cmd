@echo off
cd /d "%~dp0"
if exist "D:\DOWNL\anaconda3\pythonw.exe" (
  start "" "D:\DOWNL\anaconda3\pythonw.exe" -B desktop.py
) else (
  python -B desktop.py
  if errorlevel 1 pause
)
