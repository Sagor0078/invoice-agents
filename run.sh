#!/usr/bin/env bash
# One-command startup: installs deps, starts the mock accounting API, runs
# extraction + verification + registration across every sample invoice.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  echo "Creating virtualenv..."
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q -r requirements.txt

if [ ! -f .env ]; then
  echo "ERROR: .env is missing. Create it with:"
  echo "  GEMINI_API_KEY=your-key-here"
  exit 1
fi

PID_FILE=".api.pid"
if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "Accounting API already running (PID $(cat "$PID_FILE"))."
else
  echo "Starting mock accounting API on http://localhost:8080 ..."
  nohup python3 accounting_api.py > api.log 2>&1 &
  echo $! > "$PID_FILE"
  sleep 1
fi

python3 main.py "$@"

echo ""
echo "Accounting API is still running (PID $(cat "$PID_FILE"))."
echo "Inspect results with:  curl -H 'X-API-Key: demo-key-1234' http://localhost:8080/invoices"
echo "Stop it with:          kill \$(cat $PID_FILE)"
