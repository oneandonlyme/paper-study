@echo off
rem Command-line runner. Example: paper-run.bat status
setlocal
set "NoDefaultCurrentDirectoryInExePath=1"
set PYTHONUTF8=1
dir /a:l /b "%~dp0.venv*" >nul 2>nul
if not errorlevel 1 goto linked
rem Any link or junction anywhere under .venv: Python would load code from elsewhere when it starts.
dir /a:l /s /b "%~dp0.venv\*" >nul 2>nul
if not errorlevel 1 goto linked
if not exist "%~dp0.venv\Scripts\python.exe" goto notinstalled
rem A folder under .venv that cannot be read could hide a link. Any error message, or a check that did not run, stops here.
dir /a /s /b "%~dp0.venv\*" 2>&1 >nul | "%SystemRoot%\System32\findstr.exe" /r "." >nul
if not "%ERRORLEVEL%"=="1" goto unchecked
"%~dp0.venv\Scripts\python.exe" -X utf8 "%~dp0paper-pipeline\scripts\paper_run.py" %*
exit /b %ERRORLEVEL%

:notinstalled
echo Run install.bat first.
exit /b 1

:linked
echo A link or junction is in the .venv folder. It was not used.
exit /b 1

:unchecked
echo A folder in .venv could not be checked for links. It was not used. Install again into a new folder.
exit /b 1
