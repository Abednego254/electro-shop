@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Electro Shop
set "URL=http://127.0.0.1:5000"
set "VENVPY=%~dp0venv\Scripts\python.exe"
set "HOST=127.0.0.1"
set "DORESET="
for %%A in (%*) do (
  if /i "%%A"=="lan" set "HOST=0.0.0.0"
  if /i "%%A"=="reset" set "DORESET=1"
  if /i "%%A"=="stop" set "DOSTOP=1"
)

echo.
echo   Electro Shop
echo   ------------

if defined DOSTOP goto stop_only

netstat -ano | findstr /R /C:":5000 .*LISTENING" >nul
if errorlevel 1 goto not_running
if /i "%HOST%"=="0.0.0.0" goto restart_running
if defined DORESET goto restart_running
goto already_running
:restart_running
echo   Restarting the running shop...
call :stop_server
:not_running

if exist "%VENVPY%" goto have_venv
set "PYCMD="
python -c "import sys" >nul 2>nul && set "PYCMD=python"
if not defined PYCMD py -3 -c "import sys" >nul 2>nul && set "PYCMD=py -3"
if not defined PYCMD goto no_python
echo   First run: setting things up. This takes a minute or two...
%PYCMD% -m venv venv
if errorlevel 1 goto fail
:have_venv

echo   Checking packages...
"%VENVPY%" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto fail_pip

if exist ".env" goto have_env
echo   Creating private settings...
"%VENVPY%" -c "import secrets; print('JWT_SECRET_KEY=' + secrets.token_hex(32))" > .env
>> .env echo TZ_OFFSET_HOURS=3
:have_env

if defined DORESET goto seed_reset
if exist "instance\shop.db" goto seeded
echo   Loading demo data...
"%VENVPY%" seed.py
if errorlevel 1 goto fail
goto seeded
:seed_reset
echo   Resetting to fresh demo data...
"%VENVPY%" seed.py --reset
if errorlevel 1 goto fail
:seeded

echo.
echo   Ready. Open this in your browser:
echo       %URL%
if /i "%HOST%"=="0.0.0.0" (
  netsh advfirewall firewall add rule name="Electro Shop" dir=in action=allow protocol=TCP localport=5000 >nul 2>nul
  echo   From a phone on the same Wi-Fi, use one of these:
  for /f "tokens=2 delims=:" %%I in ('ipconfig ^| findstr /C:"IPv4"') do echo       http://%%I:5000
)
echo.
echo   Logins:  owner / owner123    brian / brian123    faith / faith123
echo   Leave this window open while you use the shop. Close it or press Ctrl+C to stop.
echo.
if not defined NO_BROWSER start "" /b powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 3; Start-Process '%URL%'"
"%VENVPY%" app.py
echo.
echo   The shop has stopped.
pause
exit /b 0

:already_running
echo   The shop is already running on %URL%
echo   To stop it: start.bat stop     To share with a phone: start.bat lan
if not defined NO_BROWSER start "" "%URL%"
timeout /t 4 >nul
exit /b 0

:stop_only
netstat -ano | findstr /R /C:":5000 .*LISTENING" >nul
if errorlevel 1 (
  echo   The shop is not running.
  exit /b 0
)
call :stop_server
echo   The shop has been stopped.
exit /b 0

:stop_server
for /f "tokens=5" %%P in ('netstat -ano ^| findstr /R /C:":5000 .*LISTENING"') do taskkill /F /T /PID %%P >nul 2>nul
timeout /t 2 >nul
exit /b 0

:no_python
echo.
echo   Python was not found on this computer.
echo   Install Python 3.12 from https://www.python.org/downloads/
echo   (tick "Add python.exe to PATH"), then run this file again.
echo.
pause
exit /b 1

:fail_pip
echo.
echo   Could not install the packages. Check the internet connection and run this file again.
echo.
pause
exit /b 1

:fail
echo.
echo   Something went wrong during setup. The message above says what.
echo.
pause
exit /b 1
