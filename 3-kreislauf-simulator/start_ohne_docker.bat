@echo off
REM Kreislauf-Simulator ohne Docker starten (Windows). Voraussetzung: Python 3.10-3.12 installiert.
cd /d "%~dp0"
if not exist .venv (
  echo Richte Python-Umgebung ein ^(nur beim ersten Mal, dauert etwas^) ...
  py -3 -m venv .venv || python -m venv .venv
  call .venv\Scripts\activate.bat
  python -m pip install --upgrade pip
  pip install -r requirements.txt
) else (
  call .venv\Scripts\activate.bat
)
set BASE_URL=http://localhost:8000
echo.
echo Kreislauf-Simulator laeuft auf http://localhost:8000  (Beenden: Strg+C)
start "" http://localhost:8000
uvicorn app.main:app --host 127.0.0.1 --port 8000
