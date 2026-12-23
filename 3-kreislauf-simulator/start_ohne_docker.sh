#!/usr/bin/env bash
# Kreislauf-Simulator ohne Docker starten (macOS/Linux/Codespaces). Voraussetzung: Python 3.10–3.12.
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv && . .venv/bin/activate && pip install --upgrade pip && pip install -r requirements.txt
else
  . .venv/bin/activate
fi
export BASE_URL="${BASE_URL:-http://localhost:8000}"
echo "Kreislauf-Simulator läuft auf http://localhost:8000 (Beenden: Strg+C)"
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
