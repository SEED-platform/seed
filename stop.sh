#!/usr/bin/env bash
# Stop the local SEED dev processes (Django, Angular dev server/watcher, Celery, and dev.sh).
#
# Usage:
#   ./stop.sh
#
# Only processes whose working directory is inside this checkout are stopped, so other checkouts
# are left alone. The Postgres and Redis containers are never touched; use `make services-down`.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"

# The leading [x] keeps this pattern from matching the command line of this script or its shell.
pattern='[d]ev\.sh|[m]anage\.py runserver|[n]g serve|[n]g build --watch|[p]npm (start|watch)|[c]elery -A seed'

in_checkout() {
    local cwd
    cwd="$(lsof -a -p "$1" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1)"
    [[ "$cwd" == "$root" || "$cwd" == "$root"/* ]]
}

find_pids() {
    local pid
    for pid in $(pgrep -f "$pattern" || true); do
        [[ "$pid" == "$$" ]] && continue
        in_checkout "$pid" && echo "$pid"
    done
    return 0
}

pids="$(find_pids)"
if [[ -z "$pids" ]]; then
    echo "No SEED dev processes are running."
    exit 0
fi

echo "Stopping SEED dev processes:"
# shellcheck disable=SC2086
ps -o pid=,command= -p $pids | cut -c1-120

# shellcheck disable=SC2086
kill $pids 2>/dev/null || true

# Give the servers a few seconds to exit cleanly before forcing them.
for _ in 1 2 3 4 5 6 7 8 9 10; do
    remaining="$(find_pids)"
    [[ -z "$remaining" ]] && break
    sleep 0.5
done

if [[ -n "${remaining:-}" ]]; then
    echo "Force killing: $(echo $remaining)"
    # shellcheck disable=SC2086
    kill -9 $remaining 2>/dev/null || true
fi

echo "Stopped. Postgres and Redis are still running (use 'make services-down' to stop them)."
