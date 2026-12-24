#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
tmpdir=$(mktemp -d)
trap 'rm -rf "$tmpdir"' EXIT

mkdir -p "$tmpdir/watch" "$tmpdir/processing" "$tmpdir/recent"
processor_log="$tmpdir/processor.log"
post_batch_log="$tmpdir/post-batch.log"
touch "$processor_log"
touch "$post_batch_log"

stub="$tmpdir/processor-stub.sh"
cat > "$stub" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$1" >> "$PROCESSOR_LOG"
exit "${PROCESSOR_EXIT_CODE:-0}"
STUB
chmod +x "$stub"

post_batch_stub="$tmpdir/post-batch-stub.sh"
cat > "$post_batch_stub" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
printf 'post-batch\n' >> "$POST_BATCH_LOG"
STUB
chmod +x "$post_batch_stub"

export WATCH_FOLDER="$tmpdir/watch"
export CWA_INGEST_SERVICE_TEST_MODE=1
export CWA_INGEST_PROCESSING_DIR="$tmpdir/processing"
export CWA_INGEST_RECENT_DIR="$tmpdir/recent"
export CWA_INGEST_RETRY_QUEUE="$tmpdir/retry_queue"
export CWA_INGEST_STATUS_FILE="$tmpdir/status"
export CWA_INGEST_RECENT_EVENT_TTL=2
export CWA_INGEST_BATCH_DIRTY_FILE="$tmpdir/batch_dirty"
export CWA_INGEST_BATCH_LAST_SUCCESS_FILE="$tmpdir/batch_last_success"
export CWA_INGEST_BATCH_QUIET_SECONDS=1
export CWA_INGEST_POST_BATCH_CMD="$post_batch_stub"
export CWA_INGEST_PROCESSOR_CMD="$stub"
export PROCESSOR_LOG="$processor_log"
export POST_BATCH_LOG="$post_batch_log"
export PROCESSOR_EXIT_CODE=0

# Record python3 calls made while the run script is sourced: in test mode it must
# not run the Calibre plugin sync (which would touch the real /config).
python_log="$tmpdir/python3-calls.log"
mkdir -p "$tmpdir/python-stub"
real_python3=$(command -v python3 || true)
cat > "$tmpdir/python-stub/python3" <<STUB
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$python_log"
if [ -n "$real_python3" ]; then exec "$real_python3" "\$@"; fi
STUB
chmod +x "$tmpdir/python-stub/python3"
saved_path="$PATH"
export PATH="$tmpdir/python-stub:$PATH"

# shellcheck disable=SC1091
source "$REPO_ROOT/root/etc/s6-overlay/s6-rc.d/cwa-ingest-service/run" >/dev/null

export PATH="$saved_path"
if [ -f "$python_log" ] && grep -q "calibre_plugins.py" "$python_log"; then
        printf 'Sourcing the run script in test mode ran the Calibre plugin sync:\n' >&2
        cat "$python_log" >&2
        exit 1
fi

assert_contains() {
        local haystack="$1"
        local needle="$2"
        if [[ "$haystack" != *"$needle"* ]]; then
                printf 'Expected output to contain: %s\nActual output:\n%s\n' "$needle" "$haystack" >&2
                exit 1
        fi
}

assert_processor_invocations() {
        local expected="$1"
        local actual
        actual=$(wc -l < "$processor_log" | tr -d ' ')
        if [ "$actual" != "$expected" ]; then
                printf 'Expected %s processor invocations, saw %s\n' "$expected" "$actual" >&2
                printf 'Processor log:\n' >&2
                cat "$processor_log" >&2
                exit 1
        fi
}

assert_marker_count() {
        local dir="$1"
        local expected="$2"
        local actual
        actual=$(find "$dir" -type f | wc -l | tr -d ' ')
        if [ "$actual" != "$expected" ]; then
                printf 'Expected %s marker(s) in %s, saw %s\n' "$expected" "$dir" "$actual" >&2
                find "$dir" -type f -print >&2
                exit 1
        fi
}

missing_path="$tmpdir/watch/missing.epub"
output=$(handle_event "$missing_path" 2>&1)
assert_contains "$output" "Skipping stale event for missing file"
assert_processor_invocations 0
assert_marker_count "$CWA_INGEST_RECENT_DIR" 1

output=$(handle_event "$missing_path" 2>&1)
assert_contains "$output" "Skipping duplicate recent event"
assert_processor_invocations 0
assert_marker_count "$CWA_INGEST_RECENT_DIR" 1

sleep 3
printf 'replacement\n' > "$missing_path"
output=$(handle_event "$missing_path" 2>&1)
assert_contains "$output" "Starting Ingest Processor"
assert_processor_invocations 1
assert_marker_count "$CWA_INGEST_PROCESSING_DIR" 0

odd_path="$tmpdir/watch/odd name [1] ; test.epub"
printf 'odd\n' > "$odd_path"
output=$(handle_event "$odd_path" 2>&1)
assert_contains "$output" "Starting Ingest Processor"
assert_processor_invocations 2
assert_marker_count "$CWA_INGEST_PROCESSING_DIR" 0

if ! grep -Fxq "$odd_path" "$processor_log"; then
        printf 'Expected odd path to be passed safely to processor stub\n' >&2
        cat "$processor_log" >&2
        exit 1
fi

output=$(handle_event "$odd_path" 2>&1)
assert_contains "$output" "Skipping duplicate recent event"
assert_processor_invocations 2

printf 'odd changed content\n' > "$odd_path"
output=$(handle_event "$odd_path" 2>&1)
assert_contains "$output" "Starting Ingest Processor"
assert_processor_invocations 3
assert_marker_count "$CWA_INGEST_PROCESSING_DIR" 0

export PROCESSOR_EXIT_CODE=2
busy_path="$tmpdir/watch/busy.epub"
printf 'busy\n' > "$busy_path"
handle_event "$busy_path" >/dev/null 2>&1 || true
assert_processor_invocations 4
assert_marker_count "$CWA_INGEST_PROCESSING_DIR" 0
if ! grep -Fxq "$busy_path" "$CWA_INGEST_RETRY_QUEUE"; then
        printf 'Expected busy path to remain in retry queue\n' >&2
        cat "$CWA_INGEST_RETRY_QUEUE" >&2
        exit 1
fi

rm -f "$busy_path"
process_retry_queue >/dev/null 2>&1
if [ -s "$CWA_INGEST_RETRY_QUEUE" ]; then
        printf 'Expected vanished retry path to be dropped from queue\n' >&2
        cat "$CWA_INGEST_RETRY_QUEUE" >&2
        exit 1
fi

rm -f "$missing_path" "$odd_path" "$busy_path"
printf 'dirty\n' > "$CWA_INGEST_BATCH_DIRTY_FILE"
touch "$CWA_INGEST_BATCH_LAST_SUCCESS_FILE"
sleep 2
output=$(maybe_run_post_batch_follow_up 2>&1)
assert_contains "$output" "Post-batch follow-up triggered"
assert_contains "$output" "Post-batch follow-up completed"
if [ -e "$CWA_INGEST_BATCH_DIRTY_FILE" ]; then
        printf 'Expected dirty marker to be cleared after successful post-batch follow-up\n' >&2
        exit 1
fi
if [ "$(wc -l < "$post_batch_log" | tr -d ' ')" != "1" ]; then
        printf 'Expected exactly one post-batch invocation\n' >&2
        cat "$post_batch_log" >&2
        exit 1
fi
maybe_run_post_batch_follow_up >/dev/null 2>&1
if [ "$(wc -l < "$post_batch_log" | tr -d ' ')" != "1" ]; then
        printf 'Expected clean state not to retrigger post-batch follow-up\n' >&2
        cat "$post_batch_log" >&2
        exit 1
fi

# Startup sweep: files already in the ingest folder are listed oldest first,
# skipping partial downloads, sidecar manifests and unsupported files.
sweep_dir="$WATCH_FOLDER/sweep"
mkdir -p "$sweep_dir/sub dir"
printf 'x' > "$sweep_dir/newer.epub"; touch -d '1 minute ago' "$sweep_dir/newer.epub"
printf 'x' > "$sweep_dir/sub dir/older book.mobi"; touch -d '10 minutes ago' "$sweep_dir/sub dir/older book.mobi"
printf 'x' > "$sweep_dir/partial.epub.crdownload"
printf 'x' > "$sweep_dir/newer.epub.cwa.json"
printf 'x' > "$sweep_dir/cover.jpg"
expected=$(printf 'EXISTING %s\nEXISTING %s' "$sweep_dir/sub dir/older book.mobi" "$sweep_dir/newer.epub")
actual=$(list_existing_ingest_files)
if [ "$actual" != "$expected" ]; then
        printf 'Unexpected startup sweep output.\nExpected:\n%s\nActual:\n%s\n' "$expected" "$actual" >&2
        exit 1
fi

# Swept files go through handle_event like live events; a second event for the
# same file (e.g. inotify firing while the sweep runs) is skipped.
: > "$processor_log"
export PROCESSOR_EXIT_CODE=0
while read -r events filepath; do
        handle_event "$filepath" > "$tmpdir/sweep_handle.log" 2>&1 || { rc=$?; cat "$tmpdir/sweep_handle.log" >&2; printf 'handle_event failed (%s) for %s\n' "$rc" "$filepath" >&2; exit 1; }
done <<< "$actual"
output=$(handle_event "$sweep_dir/newer.epub" 2>&1)
assert_contains "$output" "Skipping duplicate recent event"
if [ "$(wc -l < "$processor_log" | tr -d ' ')" != "2" ]; then
        printf 'Expected each swept file to be processed exactly once\n' >&2
        cat "$processor_log" >&2
        exit 1
fi
rm -rf "$sweep_dir"

echo "ingest service shell tests passed"
