#!/usr/bin/env bash
# Install a wheel or release tarball in a clean virtualenv, start CWA, and check that the
# web app loads and an EPUB dropped in the ingest folder reaches the library. No calibre needed.
# Usage: [PORT=18083] packaging/test-package.sh dist/<file>
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
package="$(realpath "$1")"
port="${PORT:-18083}"
work="$(mktemp -d)"
pid=""

finish() {
    status=$?
    if [ -n "$pid" ]; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    fi
    if [ "$status" -ne 0 ] && [ -f "$work/cwa.log" ]; then tail -n 80 "$work/cwa.log"; fi
    rm -rf "$work"
    exit "$status"
}
trap finish EXIT

# wait_for <seconds> <what> <command...>
wait_for() {
    local seconds=$1 what=$2
    shift 2
    for _ in $(seq "$seconds"); do
        if "$@" >/dev/null 2>&1; then echo "OK: $what"; return 0; fi
        sleep 1
    done
    echo "FAILED after ${seconds}s: $what" >&2
    return 1
}

python3 -m venv "$work/venv"
"$work/venv/bin/pip" install --quiet --disable-pip-version-check "$package"

# Away from the checkout, so nothing is picked up from it. No inherited CWA settings.
cd "$work"
export CWA_DATA_DIR="$work/data" CWA_PORT_OVERRIDE="$port"
unset CWA_CONFIG_DIR CWA_LIBRARY_DIR CWA_INGEST_DIR CALIBRE_DBPATH PYTHONPATH
if [ "$(id -u)" = 0 ]; then export CWA_ALLOW_ROOT=1; fi

"$work/venv/bin/cwa" version
"$work/venv/bin/cwa" run >"$work/cwa.log" 2>&1 &
pid=$!

wait_for 90 "health check" curl -fsS "http://127.0.0.1:$port/health"

page="$(curl -fsS "http://127.0.0.1:$port/login")"
asset="$(grep -oE '/?[A-Za-z0-9_./-]*_app/immutable/[A-Za-z0-9_./-]+\.js' <<<"$page" | head -n 1)"
[ -n "$asset" ] || { echo "FAILED: the sign-in page loads no web app script" >&2; exit 1; }
curl -fsS -o /dev/null "http://127.0.0.1:$port/${asset#/}"
echo "OK: web app"

cp "$ROOT/tests/fixtures/sample_books/metamorphosis.epub" "$CWA_DATA_DIR/ingest/"
in_library() { [ -n "$(find "$CWA_DATA_DIR/library" -name '*.epub' -print -quit)" ]; }
wait_for 120 "EPUB added to the library" in_library
