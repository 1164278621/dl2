@echo off
rem dl2.cmd -- enqueue a download through dl2d (tray/queue visible), fall back to direct engine.
rem usage: tools\dl2.cmd URL [outdir] [name] [--conns=8] [--max-conns=16] [--sha256=...]
where py >nul 2>nul
if %ERRORLEVEL%==0 (
  py -3 "%~dp0dl2send.py" %*
) else (
  python "%~dp0dl2send.py" %*
)
exit /b %ERRORLEVEL%
