@echo off
setlocal
cd /d "%~dp0"

set "PY=.venv-build\Scripts\python.exe"
if not exist "%PY%" py -m venv .venv-build
if not exist "%PY%" goto :fail

"%PY%" -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto :fail

"%PY%" -m PyInstaller --noconfirm --clean RCBeamDesigner.spec
if errorlevel 1 goto :fail
if not exist dist\RCBeamDesigner\RCBeamDesigner.exe goto :fail

echo.
echo Build completed successfully.
echo EXE path: %cd%\dist\RCBeamDesigner\RCBeamDesigner.exe
pause
exit /b 0

:fail
echo.
echo Build failed. Review the messages above.
pause
exit /b 1
