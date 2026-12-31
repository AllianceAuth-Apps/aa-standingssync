#!/bin/bash
# Take the README screenshots from a temporary site. See README.md for details.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
PORT=8765
export SHOT_URL=http://127.0.0.1:$PORT SHOT_OUT=$REPO/.temp/screenshots
export DJANGO_SETTINGS_MODULE=shot_settings PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH=$HERE:$REPO

if curl -s -o /dev/null "$SHOT_URL"; then echo "Port $PORT is in use"; exit 1; fi
SHOT_DIR=$(mktemp -d); export SHOT_DIR
trap '[ -n "$SERVER" ] && kill $SERVER 2>/dev/null; rm -rf "$SHOT_DIR"' EXIT
mkdir -p "$SHOT_OUT"
# The system checks of Alliance Auth need Redis, so they are skipped
python -m django migrate -v0 --skip-checks
python "$HERE/seed.py"
python -m django runserver "127.0.0.1:$PORT" --noreload --skip-checks >"$SHOT_OUT/server.log" 2>&1 &
SERVER=$!
for _ in $(seq 60); do curl -s -o /dev/null "$SHOT_URL" && break; sleep 0.5; done
python "$HERE/shoot.py"
echo "Screenshots are in $SHOT_OUT"
