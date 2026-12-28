#!/usr/bin/env bash
# Run the same checks as .github/workflows/tests.yml, without GitHub Actions.
#
#   scripts/ci-local.sh            fast + frontend + webapp (what a PR needs)
#   scripts/ci-local.sh fast       one stage: fast | frontend | webapp
#
# Needs Python 3.13, Node 22, and write access to /config and /books (root or
# sudo). Creates .venv-ci and reuses it on later runs. Prints a summary block
# at the end: paste it into the PR as the check result.
set -uo pipefail

ROOT="$(git rev-parse --show-toplevel 2>/dev/null || { cd "$(dirname "$0")/.." && pwd; })"
cd "$ROOT"
STAGES=("$@"); [ ${#STAGES[@]} -eq 0 ] && STAGES=(fast frontend webapp)
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
VENV="$ROOT/.venv-ci"
declare -A RESULT

sys_deps() {
  # python-ldap builds from source and needs these headers.
  local missing=()
  for p in libldap2-dev libsasl2-dev libssl-dev; do
    dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p")
  done
  [ ${#missing[@]} -eq 0 ] && return 0
  command -v apt-get >/dev/null || { echo "install: ${missing[*]}"; return 1; }
  $SUDO apt-get update -qq && $SUDO apt-get install -y -qq "${missing[@]}"
}

py_env() {
  sys_deps || return 1
  if [ ! -x "$VENV/bin/python" ]; then
    python3 -m venv "$VENV" || return 1
  fi
  # shellcheck disable=SC1091
  . "$VENV/bin/activate"
  local stamp="$VENV/.req-hash" want
  want="$(cat requirements.txt requirements-dev.txt | sha256sum | cut -c1-16)"
  if [ "$(cat "$stamp" 2>/dev/null)" != "$want" ]; then
    pip install -q --upgrade pip &&
      pip install -q -r requirements.txt -r requirements-dev.txt playwright &&
      echo "$want" > "$stamp" || return 1
  fi
  export PYTHONPATH="$ROOT:$ROOT/scripts" PYTHONDONTWRITEBYTECODE=1
}

test_dirs() {
  $SUDO mkdir -p /config /books/import /books/ingest /config/processed_books &&
    $SUDO chmod -R 777 /config /books &&
    touch /config/epub-fixer.log /config/converter.log /config/cwa.db
}

frontend_build() {
  (cd frontend && { [ -d node_modules ] && [ node_modules -nt package-lock.json ] || npm ci; } && npm run build)
}

stage_fast() {
  find . -path ./.venv-ci -prune -o -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null
  py_env && test_dirs && pytest -m "smoke or unit" -n auto --maxfail=3 -q --tb=short
}

stage_frontend() {
  (cd frontend && npm ci && npm run check && npx vitest run && npm run build)
}

stage_webapp() {
  py_env && test_dirs || return 1
  # Use a preinstalled Chromium when one exists (cloud sessions have it).
  if [ -d /opt/pw-browsers ]; then export PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers
  else python -m playwright install --with-deps chromium || return 1; fi
  frontend_build && timeout 15m pytest tests/webapp -m webapp -q
}

for s in "${STAGES[@]}"; do
  echo "=== $s ==="
  start=$SECONDS
  if "stage_$s"; then RESULT[$s]="pass"; else RESULT[$s]="FAIL"; fi
  RESULT[$s]+=" ($((SECONDS - start))s)"
done

fail=0
echo
echo "--- ci-local summary ---"
echo "commit: $(git rev-parse --short HEAD)$(git diff --quiet || echo ' +uncommitted')"
for s in "${STAGES[@]}"; do
  echo "$s: ${RESULT[$s]}"
  [[ ${RESULT[$s]} == FAIL* ]] && fail=1
done
exit $fail
