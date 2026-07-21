#!/bin/bash
# Supervisor — keeps the API server alive.
# Exit 42 = restart (self-update). Other exit = crash → try backup.
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SERVER="$SCRIPT_DIR/remote-runner.py"
LOG="/tmp/runner.log"
RETRIES=0
MAX_RETRIES=5

mkdir -p "$SCRIPT_DIR/work"

echo "[$(date)] Supervisor started. Server: $SERVER"

while true; do
    echo "[$(date)] Starting server..."
    python3 "$SERVER" >> "$LOG" 2>&1
    EXIT=$?

    if [ $EXIT -eq 42 ]; then
        echo "[$(date)] Server requested restart. Reloading..."
        RETRIES=0
        sleep 1
        continue
    fi

    RETRIES=$((RETRIES + 1))
    echo "[$(date)] Server exited ($EXIT). Crash attempt $RETRIES/$MAX_RETRIES."

    if [ $RETRIES -ge $MAX_RETRIES ]; then
        echo "[$(date)] Max retries reached. Giving up. Check $LOG"
        exit $EXIT
    fi

    if [ -f "$SERVER.bak" ]; then
        echo "[$(date)] Restoring backup..."
        cp "$SERVER.bak" "$SERVER"
    fi
    sleep 2
done
