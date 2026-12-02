@echo off
rem paper-study installer for Windows. No administrator rights, no registry, no PATH changes.
rem Only fixed absolute paths are run. Nothing is looked up in this folder or in PATH.
setlocal
set "NoDefaultCurrentDirectoryInExePath=1"
title paper-study install
cd /d "%~dp0"
"%SystemRoot%\System32\chcp.com" 65001 >nul
set PYTHONUTF8=1
if not exist "%~dp0setup\install.py" goto notunzipped
goto try1

:try1
if not defined LocalAppData goto try2
set "PYEXE=%LocalAppData%\Programs\Python\Python314\python.exe"
if not exist "%PYEXE%" goto try2
"%PYEXE%" -I -c "import sys; sys.exit(sys.version_info[:2] != (3, 14))" >nul 2>nul
if not "%ERRORLEVEL%"=="0" goto try2
goto found

:try2
if not defined LocalAppData goto try3
set "PYEXE=%LocalAppData%\Programs\Python\Python314-64\python.exe"
if not exist "%PYEXE%" goto try3
"%PYEXE%" -I -c "import sys; sys.exit(sys.version_info[:2] != (3, 14))" >nul 2>nul
if not "%ERRORLEVEL%"=="0" goto try3
goto found

:try3
if not defined ProgramFiles goto try4
set "PYEXE=%ProgramFiles%\Python314\python.exe"
if not exist "%PYEXE%" goto try4
"%PYEXE%" -I -c "import sys; sys.exit(sys.version_info[:2] != (3, 14))" >nul 2>nul
if not "%ERRORLEVEL%"=="0" goto try4
goto found

:try4
if not defined ProgramFiles goto try5
set "PYEXE=%ProgramFiles%\Python 3.14\python.exe"
if not exist "%PYEXE%" goto try5
"%PYEXE%" -I -c "import sys; sys.exit(sys.version_info[:2] != (3, 14))" >nul 2>nul
if not "%ERRORLEVEL%"=="0" goto try5
goto found

:try5
if not defined LocalAppData goto try6
set "PYEXE=%LocalAppData%\Python\pythoncore-3.14-64\python.exe"
if not exist "%PYEXE%" goto try6
"%PYEXE%" -I -c "import sys; sys.exit(sys.version_info[:2] != (3, 14))" >nul 2>nul
if not "%ERRORLEVEL%"=="0" goto try6
goto found

:try6
if not defined LocalAppData goto try7
set "PYEXE=%LocalAppData%\Python\bin\python3.14.exe"
if not exist "%PYEXE%" goto try7
"%PYEXE%" -I -c "import sys; sys.exit(sys.version_info[:2] != (3, 14))" >nul 2>nul
if not "%ERRORLEVEL%"=="0" goto try7
goto found

:try7
goto nopython

:found
"%PYEXE%" -I -X utf8 -B "%~dp0setup\install.py" %*
set "CODE=%ERRORLEVEL%"
pause
exit /b %CODE%

:nopython
type "%~dp0setup\no-python.txt"
dir /a:l /b "%~dp0support-log.txt" >nul 2>nul
if not errorlevel 1 goto ask
>>"%~dp0support-log.txt" echo install NO_PYTHON
:ask
"%SystemRoot%\System32\choice.exe" /c YN /n /m "Open https://www.python.org/downloads/windows/ now? [Y/N] "
if errorlevel 2 goto end
start "" "https://www.python.org/downloads/windows/"
:end
pause
exit /b 1

:notunzipped
rem The Korean message says: unzip the whole folder first, then run install.bat inside it.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Write-Host ([regex]::Unescape('[\uBA48\uCDA4] \uC555\uCD95\uC744 \uBA3C\uC800 \uD480\uC5B4\uC57C \uD569\uB2C8\uB2E4. zip \uD30C\uC77C\uC744 \uC624\uB978\uCABD \uB2E8\uCD94\uB85C \uB20C\uB7EC \uBAA8\uB450 \uD47C \uB4A4, \uD480\uB9B0 \uD3F4\uB354\uC758 install.bat\uC744 \uC2E4\uD589\uD558\uC138\uC694.'))"
pause
exit /b 1
