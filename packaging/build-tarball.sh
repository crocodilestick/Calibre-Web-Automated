#!/usr/bin/env bash
# Build the release tarball: the committed source plus the built web app and translations,
# so it installs with pip and no Node. Run packaging/build-wheel.sh first.
# Left out: pictures, docs, the website, tests and repository housekeeping.
# Output: dist/calibre-web-automated-<version>.tar.gz
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

version="$(sed -n 's/^VERSION = "\(.*\)"$/\1/p' packaging/calibre_web_automated/_version.py)"
[ -n "$version" ] || { echo "No VERSION in _version.py" >&2; exit 1; }
[ -f frontend/build/index.html ] && [ -f cps/translations/de/LC_MESSAGES/messages.mo ] \
    || { echo "Run packaging/build-wheel.sh first: the web app or the translations are missing" >&2; exit 1; }

name="calibre-web-automated-$version"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/$name" dist

git archive HEAD -- . ':(exclude)docs' ':(exclude)README_images' ':(exclude)wiki_images' \
    ':(exclude)website' ':(exclude)tests' ':(exclude).github' | tar -x -C "$work/$name"
cp -r frontend/build "$work/$name/frontend/"
find cps/translations -name '*.mo' -exec cp --parents {} "$work/$name/" \;

tar --owner=0 --group=0 -czf "dist/$name.tar.gz" -C "$work" "$name"
ls -1 "dist/$name.tar.gz"
