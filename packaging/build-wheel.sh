#!/usr/bin/env bash
# Build the wheel: the web app (frontend/build) and the translations (.mo) first,
# since the git checkout holds neither. Needs node/npm, Python 3.10+ and msgfmt (gettext) or Babel.
# Output: dist/calibre_web_automated-<version>-py3-none-any.whl
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ "${SKIP_FRONTEND:-0}" != "1" ]; then
    (cd frontend && npm ci --no-audit --no-fund && npm run build)
fi
if command -v msgfmt >/dev/null; then
    bash scripts/compile_translations.sh >/dev/null
else
    python3 -m babel.messages.frontend compile -D "messages webapp" -d cps/translations >/dev/null
fi
python3 -m pip wheel --no-deps -w dist .
ls -1 dist/*.whl
