@echo off
setlocal
cd /d "%~dp0"
where pythonw >nul 2>nul
if errorlevel 1 (
  python -X utf8 run.py gui
) else (
  start "" pythonw -X utf8 run.py gui
)
endlocal
