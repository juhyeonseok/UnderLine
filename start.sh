#!/usr/bin/env sh
# macOS / Linux: creates the virtual environment on first run, then starts the local server.
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install -r requirements.txt
fi
.venv/bin/python backend/manage.py migrate --noinput
echo "Open http://127.0.0.1:8000"
exec .venv/bin/python backend/manage.py runserver 127.0.0.1:8000 --noreload
