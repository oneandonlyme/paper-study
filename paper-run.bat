@echo off
rem Command-line runner. Example: paper-run.bat status
setlocal
set "NoDefaultCurrentDirectoryInExePath=1"
set PYTHONUTF8=1
dir /a:l /b "%~dp0.venv*" >nul 2>nul
if not errorlevel 1 goto linked
dir /a:l /b "%~dp0.venv\Scripts*" >nul 2>nul
if not errorlevel 1 goto linked
dir /a:l /b "%~dp0.venv\Scripts\python.exe" >nul 2>nul
if not errorlevel 1 goto linked
if not exist "%~dp0.venv\Scripts\python.exe" goto notinstalled
"%~dp0.venv\Scripts\python.exe" -X utf8 "%~dp0paper-pipeline\scripts\paper_run.py" %*
exit /b %ERRORLEVEL%

:notinstalled
echo Run install.bat first.
exit /b 1

:linked
echo The .venv folder is a link or junction. It was not used.
exit /b 1
