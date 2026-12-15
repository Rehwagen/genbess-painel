@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  set "PY=.venv\Scripts\python.exe"
  goto :run
)
set "PY=python"
py -3.12 -c "import pandas" >nul 2>nul
if not errorlevel 1 set "PY=py -3.12"
:run
%PY% -m robo_genbess site
echo.
echo Se o servidor parou, leia a mensagem acima. Para usar outra porta: set PAINEL_PORTA=8090
pause