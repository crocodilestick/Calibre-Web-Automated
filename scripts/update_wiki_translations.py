#!/usr/bin/env python3
"""Collect the wiki's texts for translators and refresh every language's .po file.

    python scripts/update_wiki_translations.py [new languages, such as sv]

Needs node and Babel. Writes website/i18n/wiki.pot and merges it into website/i18n/<language>.po.
Existing translations are never overwritten; a changed paragraph shows in English until it is
translated again.
"""

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

from babel.messages.catalog import Catalog
from babel.messages.pofile import read_po, write_po

FOLDER = Path(__file__).resolve().parents[1] / "website" / "i18n"
HEADER = """\
# Translations of the Calibre-Web Automated wiki (website/src/content/docs/docs).
# Keep `code`, **bold**, <tags> and the address in [links](/docs/...) as they are: a text
# where one of them is missing or changed is shown in English.
# Bold words are usually buttons and settings: use the words the app uses in your language.
# This file is distributed under the same license as the project.
#"""


def template():
    out = subprocess.run(["node", "extract.mjs"], cwd=FOLDER, check=True,
                         capture_output=True, text=True, encoding="utf-8").stdout
    pot = Catalog(project="Calibre-Web Automated wiki", header_comment=HEADER,
                  msgid_bugs_address="https://github.com/crocodilestick/Calibre-Web-Automated")
    for text in json.loads(out):
        pot.add(text["id"], locations=[(ref, None) for ref in text["refs"]])
    for message in pot:
        message.flags -= {"python-brace-format", "python-format"}
    return pot


def save(catalog, path):
    with Path(path).open("wb") as f:
        write_po(f, catalog, width=0)


def update(pot, path):
    if path.exists():
        with path.open("rb") as f:
            po = read_po(f, locale=path.stem)
    else:
        po = Catalog(locale=path.stem, project=pot.project, header_comment=HEADER, fuzzy=False)
    # A copy: update() puts the template's own messages into the catalog.
    po.update(copy.deepcopy(pot), no_fuzzy_matching=True)
    po.obsolete.clear()
    save(po, path)
    print("{}: {} of {} translated".format(path.stem, sum(1 for m in po if m.id and m.string), len(po)))


def main():
    pot = template()
    save(pot, FOLDER / "wiki.pot")
    print("{} texts".format(len(pot)))
    if os.environ.get("SKIP_PO_MERGE") == "1":  # Weblate owns the .po files (update-translations.yml)
        return
    for language in sorted({p.stem for p in FOLDER.glob("*.po")} | set(sys.argv[1:])):
        update(pot, FOLDER / (language + ".po"))


if __name__ == "__main__":
    main()
