#!/usr/bin/env bash
set -euo pipefail

python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 &
backend_pid=$!
node frontend/node_modules/next/dist/bin/next start frontend --hostname 0.0.0.0 --port "${PORT:-3000}" &
frontend_pid=$!

stop_servers() {
    kill "$backend_pid" "$frontend_pid" 2>/dev/null || true
    wait "$backend_pid" "$frontend_pid" 2>/dev/null || true
}

trap stop_servers EXIT
trap 'exit 0' TERM INT
while kill -0 "$backend_pid" 2>/dev/null && kill -0 "$frontend_pid" 2>/dev/null; do
    sleep 1
done

if ! kill -0 "$backend_pid" 2>/dev/null; then
    wait "$backend_pid"
else
    wait "$frontend_pid"
fi
