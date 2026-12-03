@echo off
rem Start paper-study on this computer only (127.0.0.1) and open the browser. Close this window to stop.
setlocal
set "NoDefaultCurrentDirectoryInExePath=1"
title paper-study
cd /d "%~dp0"
"%SystemRoot%\System32\chcp.com" 65001 >nul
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
"%~dp0.venv\Scripts\python.exe" -I -X utf8 "%~dp0setup\start.py" %*
set "CODE=%ERRORLEVEL%"
if "%CODE%"=="0" exit /b 0
pause
exit /b %CODE%

:notinstalled
if exist "%~dp0setup\not-installed.txt" type "%~dp0setup\not-installed.txt"
pause
exit /b 1

:linked
if exist "%~dp0setup\linked.txt" type "%~dp0setup\linked.txt"
pause
exit /b 1

:unchecked
if exist "%~dp0setup\unchecked.txt" type "%~dp0setup\unchecked.txt"
pause
exit /b 1
