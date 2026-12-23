@echo off
REM Startet den Prototyp lokal (Windows).
REM   start.bat          -> http://localhost:8000
REM   start.bat --https  -> https://<LAN-IP>:8443  (Scanner-App mit Kamera auf dem Handy)
cd /d %~dp0
if not exist .venv (
  py -3 -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\pip install -r requirements.txt
)
if "%1"=="--https" (
  for /f %%i in ('.venv\Scripts\python tools\make_cert.py') do set IP=%%i
  if "%BASE_URL%"=="" set BASE_URL=https://%IP%:8443
  echo Scanner-App: %BASE_URL%/scan
  .venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 8443 --ssl-keyfile data\key.pem --ssl-certfile data\cert.pem
  goto :eof
)
if "%PORT%"=="" set PORT=8001
echo Prototyp laeuft auf http://localhost:%PORT%  (Scanner: /scan)
.venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port %PORT%
