#!/usr/bin/env bash
# Runs the site and API on this laptop. Stop both with Ctrl+C.
set -e
cd "$(dirname "$0")"
PY="$PWD/backend/.venv/bin/python"
trap 'kill $(jobs -p) 2>/dev/null' EXIT
(cd backend && exec "$PY" -m flask --app app run --port 5000) &
"$PY" -m http.server 5500 --bind 127.0.0.1 --directory frontend >/dev/null 2>&1 &
echo "Site:     http://localhost:5500"
echo "Bookings: http://localhost:5500/admin.html"
wait -n
