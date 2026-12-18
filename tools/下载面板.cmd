@echo off
rem Start dl2d if needed and open the local download dashboard.
where pythonw >nul 2>nul
if %ERRORLEVEL%==0 (
  start "" pythonw "%~dp0dl2ui.py"
) else (
  start "" python "%~dp0dl2ui.py"
)
exit /b 0
