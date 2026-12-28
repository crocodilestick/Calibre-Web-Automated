#!/bin/bash
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Removes the parts of the official calibre bundle that CWA never runs: the desktop GUI
# programs, text-to-speech, audio/video, Wayland, device drivers, the editor's spell
# checker, news recipes and calibre's own content server.
#
# Kept on purpose: Qt WebEngine (ebook-convert renders PDF output with it), Qt Core/Gui/
# Widgets (calibredb renders and saves covers through Qt), poppler tools (PDF input and
# PDF covers), and every calibre-extensions module for a book format (chm, djvu, rar, 7z).
#
# Whole components are removed by name, so a file a future calibre release adds is kept.
# Every removal was checked by tracing all files calibre opens across the operations CWA
# uses (calibredb add/add_format/set_metadata/remove/list/export/check_library/
# restore_database, the Cache helper, ebook-convert to and from 12 formats, ebook-polish).
#
# Usage: slim-calibre.sh /app/calibre

set -euo pipefail

CALIBRE_DIR="${1:?usage: slim-calibre.sh <calibre dir>}"
if [[ ! -x "${CALIBRE_DIR}/calibredb" ]]; then
    echo "[slim-calibre] ${CALIBRE_DIR} does not look like a calibre install, refusing" >&2
    exit 1
fi
cd "${CALIBRE_DIR}"

before=$(du -sm . | cut -f1)
EXT=lib/calibre-extensions

remove() {
    local path
    for path in "$@"; do
        [[ -e "${path}" || -L "${path}" ]] && rm -rf -- "${path}"
    done
    return 0
}

shopt -s nullglob

# ffmpeg is listed library by library: calibre 9.21 ships libavif (AVIF images), which libav* would hit.
# Text-to-speech (onnxruntime, piper, espeak voices) and audio/video (ffmpeg, Qt Multimedia)
remove lib/libonnxruntime.so* lib/libespeak-ng.so* share/espeak-ng-data \
       lib/libavcodec.so* lib/libavdevice.so* lib/libavfilter.so* lib/libavformat.so* lib/libavutil.so* \
       lib/libswresample.so* lib/libswscale.so* lib/libpostproc.so* \
       lib/libQt6Multimedia*.so* lib/libQt6SpatialAudio.so* lib/libQt6TextToSpeech.so* \
       "${EXT}"/PyQt6.QtMultimedia*.so "${EXT}"/PyQt6.QtSpatialAudio.so "${EXT}"/PyQt6.QtTextToSpeech.so \
       "${EXT}"/ffmpeg.so "${EXT}"/piper.so \
       plugins/multimedia plugins/texttospeech

# Desktop-only Qt modules and platform plugins (CWA runs calibre headless)
# (calibre 9.21's qt.webengine imports QtWebEngineWidgets, QtQuickWidgets and QtOpenGLWidgets, so they stay)
remove lib/libQt6WaylandClient.so* lib/libQt6Sensors.so* lib/libQt6Sql.so* \
       "${EXT}"/PyQt6.QtSensors.so "${EXT}"/PyQt6.QtSql.so "${EXT}"/PyQt6.QtTest.so \
       "${EXT}"/PyQt6.QtPdfWidgets.so "${EXT}"/PyQt6.QtSvgWidgets.so \
       "${EXT}"/pictureflow.so \
       plugins/wayland-* plugins/xcbglintegrations plugins/platforminputcontexts plugins/platformthemes \
       plugins/sqldrivers plugins/egldeviceintegrations plugins/iconengines

# Device drivers (MTP/USB readers), editor spell checking, viewer, content server, news recipes
remove "${EXT}"/libmtp.so "${EXT}"/libusb.so "${EXT}"/hunspell.so lib/libhunspell*.so* \
       resources/dictionaries resources/viewer.js resources/content-server resources/builtin_recipes.zip \
       resources/qtwebengine_devtools_resources.pak

# LanguageTool rule data for the editor's grammar checker (calibre 9.19+, ~245 MB)
remove resources/langtool

# WebEngine UI translations: PDF output only needs the English locale file
if [[ -d translations/qtwebengine_locales ]]; then
    find translations/qtwebengine_locales -type f ! -name 'en-US.pak' -delete
fi

# GUI launchers (calibre, viewer, editor, LRF viewer, content server, device tool)
remove calibre ebook-viewer ebook-edit lrfviewer calibre-server ebook-device \
       bin/calibre bin/ebook-viewer bin/ebook-edit bin/lrfviewer bin/calibre-server bin/ebook-device

for required in calibredb ebook-convert ebook-polish calibre-debug calibre-parallel; do
    if [[ ! -x "${required}" ]]; then
        echo "[slim-calibre] ${required} is missing after slimming, refusing to continue" >&2
        exit 1
    fi
done

after=$(du -sm . | cut -f1)
echo "[slim-calibre] ${CALIBRE_DIR}: ${before} MB -> ${after} MB"
