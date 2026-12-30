@echo off
setlocal
title RC Beam Designer
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"

if not exist update.zip goto env
echo Updating the program...
"%SystemRoot%\System32\tar.exe" -xf update.zip
if errorlevel 1 goto badupdate
del update.zip

:env

if exist "%PY%" goto check
echo Preparing the program for first use...
py -3.12 -m venv .venv 2>nul
if not exist "%PY%" py -3.11 -m venv .venv 2>nul
if not exist "%PY%" python -m venv .venv
if not exist "%PY%" goto nopython

:check
fc /b requirements.txt .venv\installed.txt >nul 2>&1
if not errorlevel 1 goto start
echo Installing the libraries. This happens once and takes a few minutes...
"%PY%" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
copy /y requirements.txt .venv\installed.txt >nul

:start
start "" ".venv\Scripts\pythonw.exe" -m rc_beam_designer.main
exit /b 0

:badupdate
echo.
echo The update could not be unpacked. Close the program and try again.
pause
exit /b 1

:nopython
echo.
echo Python 3.11 or newer was not found.
pause
exit /b 1

:failed
echo.
echo The libraries could not be installed. Check the internet connection and the free disk space, then try again.
pause
exit /b 1
