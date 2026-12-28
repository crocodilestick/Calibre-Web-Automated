#!/bin/sh
# Container entrypoint for the demo backend: installs Python deps into a volume the first
# time (and again whenever requirements.txt changes), then starts server.py.
set -e
cd /repo
want=$(sha256sum requirements.txt | cut -d' ' -f1)
if [ ! -x /venv/bin/python ] || [ "$(cat /venv/.requirements.sha 2>/dev/null)" != "$want" ]; then
  echo "Installing Python dependencies (first start takes a few minutes)..."
  python -m venv /venv
  # LDAP needs system headers and is optional; the demo runs without it.
  grep -vi ldap requirements.txt > /tmp/requirements-demo.txt
  /venv/bin/pip install --disable-pip-version-check -q -r /tmp/requirements-demo.txt
  echo "$want" > /venv/.requirements.sha
fi
exec /venv/bin/python dev/ui-demo/server.py
