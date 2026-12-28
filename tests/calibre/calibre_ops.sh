#!/bin/bash
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Runs every calibre operation CWA relies on against a calibre install, so a slimmed bundle
# or a calibre version bump that breaks one fails here instead of for users.
# Run it inside the image, as the app user (Qt WebEngine refuses root without --no-sandbox):
#
#   docker run --rm --user abc --entrypoint bash -v "$PWD/tests/calibre:/t:ro" <image> \
#       /t/calibre_ops.sh /tmp/calibre-ops
#
# Env: CALIBRE_DIR (default /app/calibre), KNOWN_FAIL (space-separated op names allowed to fail).
# Exit status: 0 when every op passed or is listed in KNOWN_FAIL, 1 otherwise.

set -u
OUT=${1:-/tmp/calibre-ops}
C=${CALIBRE_DIR:-/app/calibre}
HERE=$(cd "$(dirname "$0")" && pwd)
rm -rf "$OUT"; mkdir -p "$OUT"/{src,lib,conv,exp,polish,logs,home}
export HOME=$OUT/home
python3 -I "$HERE/make_test_books.py" "$OUT/src" || exit 1
S=$OUT/src; L=$OUT/lib; FAILED=()

run() {
    local name=$1; shift
    if timeout 300 "$@" >"$OUT/logs/$name.log" 2>&1; then
        echo "PASS $name"
    else
        echo "FAIL $name (exit $?, log $OUT/logs/$name.log)"
        FAILED+=("$name")
    fi
}

# ebook-convert: user "convert to" targets, and back to EPUB (the ingest path)
for f in mobi azw3 docx fb2 rtf pdf lrf htmlz txtz pdb lit txt; do
    run "convert_epub_to_$f" "$C/ebook-convert" "$S/with_cover.epub" "$OUT/conv/book.$f"
done
for f in mobi azw3 docx fb2 rtf pdf lrf htmlz txtz pdb lit txt; do
    if [[ -f "$OUT/conv/book.$f" ]]; then
        run "convert_${f}_to_epub" "$C/ebook-convert" "$OUT/conv/book.$f" "$OUT/conv/from_$f.epub"
    fi
done
run convert_cbz_to_epub "$C/ebook-convert" "$S/comic.cbz" "$OUT/conv/comic.epub"
run convert_html_to_epub "$C/ebook-convert" "$S/page.html" "$OUT/conv/html.epub"
run convert_plain_txt_to_epub "$C/ebook-convert" "$S/plain.txt" "$OUT/conv/plain.epub"

# calibredb: the commands cps/library/writer.py, embed_helper.py, admin.py and the scripts use
run db_add_epub "$C/calibredb" add "$S/with_cover.epub" --automerge ignore --library-path="$L"
run db_add_epub_no_cover "$C/calibredb" add "$S/no_cover.epub" --automerge ignore --library-path="$L"
run db_add_cbz "$C/calibredb" add "$S/comic.cbz" --automerge ignore --library-path="$L"
for f in pdf mobi docx; do
    [[ -f "$OUT/conv/book.$f" ]] && run "db_add_$f" "$C/calibredb" add "$OUT/conv/book.$f" --automerge ignore --library-path="$L"
done
run db_add_format "$C/calibredb" add_format 1 "$OUT/conv/book.azw3" --library-path="$L"
run db_set_metadata "$C/calibredb" set_metadata 1 --field "title:New Title" --field "tags:a,b" \
    --field "series:Saga" --field series_index:2 --library-path="$L"
run db_list "$C/calibredb" list --fields id,formats --for-machine --library-path="$L"
run db_export_opf "$C/calibredb" export --to-dir "$OUT/exp/opf" 1 --library-path="$L"
run db_export_embed "$C/calibredb" export --dont-write-opf --with-library "$L" --to-dir "$OUT/exp/embed" \
    --formats epub --template tmpl 1
run db_check_library "$C/calibredb" check_library --library-path="$L"
run db_remove "$C/calibredb" remove 2 --library-path="$L"
run db_restore_database "$C/calibredb" restore_database --really-do-it --library-path="$L"
run db_check_library_after_restore "$C/calibredb" check_library --library-path="$L"

# calibre's Cache API, as used by cps/library/calibre_helper.py
cat > "$OUT/cache_add.py" <<'PY'
import sys
from calibre.library import db
from calibre.ebooks.metadata.meta import get_metadata
cache = db(sys.argv[1]).new_api
with open(sys.argv[2], 'rb') as f:
    mi = get_metadata(f, 'epub')
ids, _ = cache.add_books([(mi, {'EPUB': sys.argv[2]})], run_hooks=False)
assert ids, 'no book id returned'
cache.close()
PY
run cache_add_books "$C/calibre-debug" -e "$OUT/cache_add.py" "$L" "$S/with_cover.epub"

# ebook-polish, as used by scripts/cover_enforcer.py
cp "$S/with_cover.epub" "$OUT/polish/book.epub"
OPF=$(find "$OUT/exp/opf" -name '*.opf' | head -1)
run polish_cover_and_opf "$C/ebook-polish" -c "$S/cover.png" -o "$OPF" -U "$OUT/polish/book.epub" "$OUT/polish/book.epub"
run version_calibredb "$C/calibredb" --version
run version_ebook_convert "$C/ebook-convert" --version

status=0
for name in "${FAILED[@]+"${FAILED[@]}"}"; do
    if [[ " ${KNOWN_FAIL:-} " != *" $name "* ]]; then
        status=1
    fi
done
echo "Failed: ${#FAILED[@]} (${FAILED[*]+"${FAILED[*]}"}); unexpected failures make the exit status 1"
exit $status
