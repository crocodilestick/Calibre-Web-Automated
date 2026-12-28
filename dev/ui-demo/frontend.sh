#!/bin/sh
# Container entrypoint for the Vite dev server: npm ci into a volume when package-lock.json
# changes, then serve with hot reload on port 5173.
set -e
cd /repo/frontend
want=$(sha256sum package-lock.json | cut -d' ' -f1)
if [ "$(cat node_modules/.lock.sha 2>/dev/null)" != "$want" ]; then
  echo "Installing npm packages..."
  npm ci --no-audit --no-fund
  echo "$want" > node_modules/.lock.sha
fi
exec npx vite dev --host 0.0.0.0 --port 5173 --strictPort
