@echo off
rem Start the dl2 helper (local queue + tray + browser bridge).
where pythonw >nul 2>nul
if %ERRORLEVEL%==0 (
  start "" pythonw "%~dp0dl2d.py"
) else (
  start "" python "%~dp0dl2d.py"
)
exit /b 0
