#!/usr/bin/env bash
# Launch the Django backend and the Angular frontend together for local development.
#
# Usage:
#   ./dev.sh
#
# Django serves the legacy UI at http://localhost:8000/app/ and the Angular dev server serves the
# new UI at http://localhost:4200. Postgres and Redis are not started here; run `make services-up`.
# Stops both servers on Ctrl+C (or if either one exits/crashes).
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

# `uv run` and the dev servers spawn children, so stop the whole process tree.
kill_tree() {
    local child
    for child in $(pgrep -P "$1" 2>/dev/null || true); do
        kill_tree "$child"
    done
    kill "$1" 2>/dev/null || true
}

cleanup() {
    trap - EXIT INT TERM
    echo
    echo "Stopping dev servers..."
    [[ -n "${API_PID:-}" ]] && kill_tree "$API_PID"
    [[ -n "${WEB_PID:-}" ]] && kill_tree "$WEB_PID"
    wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "Starting Django backend on http://localhost:8000 ..."
(cd backend && exec uv run manage.py runserver) &
API_PID=$!

echo "Starting Angular frontend on http://localhost:4200 ..."
(cd frontend && exec pnpm start) &
WEB_PID=$!

# Poll instead of `wait -n` (unavailable in the bash 3.2 that ships with macOS).
while kill -0 "$API_PID" 2>/dev/null && kill -0 "$WEB_PID" 2>/dev/null; do
    sleep 1
done
status=0
if ! kill -0 "$API_PID" 2>/dev/null; then
    wait "$API_PID" || status=$?
fi
if ! kill -0 "$WEB_PID" 2>/dev/null; then
    wait "$WEB_PID" || status=$?
fi
exit "$status"
