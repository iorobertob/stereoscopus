#!/bin/sh
# Start the Stereoscopus site locally: http://127.0.0.1:5000  (admin: /admin)
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt || exit 1
fi
if [ ! -f instance/stereoscopus.sqlite3 ]; then
  .venv/bin/flask --app app init-db
fi
exec .venv/bin/python app.py
