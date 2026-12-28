#!/bin/sh
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# Copy the 10 device test books (T01-T10) from the test fixtures into one folder.
# Usage: sh dev/device-testing/make_books.sh [target dir]   (default: ./device-test-books)
set -e
F="$(cd "$(dirname "$0")/../../tests/fixtures" && pwd)"
D="${1:-./device-test-books}"
mkdir -p "$D"
cp "$F/positions/alice-pg11.epub"             "$D/T01 Alice in Wonderland.epub"
cp "$F/positions/metamorphosis-221.epub"      "$D/T02 Metamorphosis.epub"
cp "$F/sample_books/pride_and_prejudice.epub" "$D/T03 Pride and Prejudice.epub"
cp "$F/sample_books/christmas_carol.epub"     "$D/T04 A Christmas Carol.epub"
cp "$F/sample_books/sherlock_holmes.epub"     "$D/T05 Sherlock Holmes.epub"
cp "$F"/sample_books/test_international_*.epub "$D/T06 International title.epub"
cp "$F/device/fixed-layout-test.epub"         "$D/T07 Fixed layout test.epub"
cp "$F/reader/kindle-fixture.azw3"            "$D/T08 Kindle fixture.azw3"
cp "$F/sample_books/alice_in_wonderland.mobi" "$D/T09 Alice in Wonderland.mobi"
cp "$F/sample_books/test_rich_metadata.epub"  "$D/T10 Rich metadata test.epub"
ls -1 "$D"
