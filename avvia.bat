@echo off
rem Avvio su Windows: doppio clic, oppure  avvia.bat [comando]
setlocal
title Gateway IA di casa
cd /d "%~dp0backend"
set "VENV=.venv-win"

"%VENV%\Scripts\python.exe" -c "" >nul 2>nul
if not errorlevel 1 goto librerie
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if errorlevel 1 (
  echo Serve Python 3.10 o superiore: https://www.python.org/downloads/
  goto errore
)
python -m venv --clear "%VENV%" || goto errore

:librerie
fc /b requirements.txt "%VENV%\installato.txt" >nul 2>nul
if not errorlevel 1 goto avvio
echo Installo le librerie (solo la prima volta)...
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || goto errore
copy /y requirements.txt "%VENV%\installato.txt" >nul

:avvio
"%VENV%\Scripts\python.exe" -m gateway %*
if errorlevel 1 goto errore
exit /b 0

:errore
if "%~1"=="" pause
exit /b 1
