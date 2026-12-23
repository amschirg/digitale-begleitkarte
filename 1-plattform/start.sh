#!/usr/bin/env bash
# Startet den Prototyp lokal (macOS / Linux).
#   ./start.sh           -> http://localhost:8000
#   ./start.sh --https   -> https://<LAN-IP>:8443  (für die Scanner-App mit Kamera auf dem Handy)
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  ./.venv/bin/pip install --upgrade pip
  ./.venv/bin/pip install -r requirements.txt
fi
if [ "$1" == "--https" ]; then
  IP=$(./.venv/bin/python tools/make_cert.py)
  export BASE_URL=${BASE_URL:-https://$IP:8443}
  echo "Dashboard:   $BASE_URL"
  echo "Scanner-App: $BASE_URL/scan   (auf dem Handy öffnen, Zertifikatswarnung bestätigen)"
  exec ./.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8443 --ssl-keyfile data/key.pem --ssl-certfile data/cert.pem
fi
PORT=${PORT:-8001}
echo "Prototyp läuft auf http://localhost:$PORT  (Scanner: /scan, Beenden mit Strg+C)"
exec ./.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port $PORT
