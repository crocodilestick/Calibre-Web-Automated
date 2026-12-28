#!/bin/sh
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# Live view of what the devices ask the preview, with times, for the test session.
# Run on the devbox:  sh watch.sh            (Ctrl+C to stop)
# Also appends everything to ./device-log-YYYY-MM-DD.txt to read later.
# Lines kept: Kobo sync, KOSync, OPDS, Grimmory, web reader saves, send-to-Kindle mail,
# plus every warning, error and traceback.
C=${CONTAINER:-cwa-ui-demo-api-1}
OUT="${OUT_DIR:-$(dirname "$0")}/device-log-$(date +%F).txt"
docker logs -f --since 1m --timestamps "$C" 2>&1 \
  | grep --line-buffered -Ei '/kobo/|kobo|/kosync|kosync|/opds|grimmory|/reader|send.*kindle|smtp|mail|warn|error|traceback|exception' \
  | tee -a "$OUT"
