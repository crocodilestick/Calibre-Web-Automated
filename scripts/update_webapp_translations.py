#!/usr/bin/env python3
"""Collect the web app's texts for translators and refresh every language's webapp.po.

    python scripts/update_webapp_translations.py

Needs node (npm ci in frontend/) and Babel. Writes webapp.pot and merges it into
cps/translations/<locale>/LC_MESSAGES/webapp.po. A text the classic interface already has
a translation for is taken from messages.po. Existing translations are never overwritten.
"""

import ast
import copy
import json
import os
import re
import subprocess
from pathlib import Path

from babel.messages.catalog import Catalog
from babel.messages.pofile import read_po, write_po

ROOT = Path(__file__).resolve().parents[1]
TRANSLATIONS = ROOT / "cps" / "translations"
HEADER = """\
# Translations of the Calibre-Web Automated web app (frontend/).
# What follows ## in a text explains it: leave that out of the translation.
# {0}, {1} are values; <0>...</0> marks a link, button or emphasis inside the sentence.
# This file is distributed under the same license as the project.
#"""


# Babel adds a form for exact millions here; messages.po and Weblate use the common two.
PLURALS = {"es": "(n != 1)", "it": "(n != 1)", "pt": "(n != 1)", "fr": "(n > 1)", "pt_BR": "(n > 1)"}


def app_texts():
    out = subprocess.run(["node", "i18n/extract.mjs"], cwd=ROOT / "frontend", check=True,
                         capture_output=True, text=True, encoding="utf-8").stdout
    return json.loads(out)


def _assigned(tree, name):
    return next(node.value for node in tree.body if isinstance(node, ast.Assign)
                and getattr(node.targets[0], "id", "") == name)


def _opds_titles(tree):
    """The entries of the OPDS catalogue, sorted and hidden under Settings > Display."""
    for entry in _assigned(tree, "OPDS_ROOT_ENTRY_DEFS").values:
        yield next(v.value for k, v in zip(entry.keys, entry.values) if k.value == "title")


def _series_covers(tree):
    """The choices for which book is a series' cover."""
    for choice in _assigned(tree, "SERIES_COVER_STRATEGIES").elts:
        yield choice.elts[1].value


def _tools(tree):
    """What each tool on Settings > Import is needed for."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_tool_status":
            yield node.args[-1].value


def _services(tree):
    """The state of the import services on CWA stats."""
    function = next(n for n in tree.body if getattr(n, "name", "") == "cwa_services_message")
    for node in ast.walk(function):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_":
            yield node.args[0].value


def server_texts():
    """What /api/v1 sends as plain English: error messages, and the names of choices in Settings."""
    found = {}
    for path in sorted((ROOT / "cps" / "api").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "api_error"
                    and len(node.args) > 1 and isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[1].value, str) and " " in node.args[1].value):
                found.setdefault(node.args[1].value, set()).add(path.relative_to(ROOT).as_posix())
    for name, names in (("opds", _opds_titles), ("series_covers", _series_covers),
                        ("api/admin", _tools), ("cwa_functions", _services)):
        path = ROOT / "cps" / f"{name}.py"
        for text in names(ast.parse(path.read_text(encoding="utf-8"))):
            found.setdefault(text, set()).add(path.relative_to(ROOT).as_posix())
    return found


def template():
    pot = Catalog(project="Calibre-Web Automated web app", header_comment=HEADER,
                  msgid_bugs_address="https://github.com/crocodilestick/Calibre-Web-Automated")
    for text in app_texts():
        msgid = (text["id"], text["many"]) if text["many"] else text["id"]
        pot.add(msgid, locations=[(ref, None) for ref in text["refs"]])
    for text, refs in server_texts().items():
        if text not in pot:
            pot.add(text, locations=[(ref, None) for ref in sorted(refs)])
    # {0} is this app's own placeholder; without this Babel marks it python-brace-format.
    for message in pot:
        message.flags.discard("python-brace-format")
    return pot


def _key(text):
    return re.sub(r"[\s.:\u2026!?]+$", "", text).strip().lower()


def carried(messages_po, one):
    """The classic translation of the same text, with this text's own ending."""
    exact, loose = messages_po
    if one in exact:
        return exact[one]
    hit = loose.get(_key(one))
    if not hit:
        return None
    end = re.search(r"[\s.:\u2026!?]*$", one).group()
    return re.sub(r"[\s.:\u2026!?\u3002\uff1a\uff01\uff1f]+$", "", hit) + end


def classic(path):
    exact, loose = {}, {}
    if path.exists():
        with path.open("rb") as f:
            for m in read_po(f):
                if m.id and isinstance(m.id, str) and m.string and not m.fuzzy and "%" not in m.id:
                    exact[m.id] = m.string
                    loose.setdefault(_key(m.id), m.string)
    return exact, loose


def update(pot, folder):
    path = folder / "LC_MESSAGES" / "webapp.po"
    if path.exists():
        with path.open("rb") as f:
            po = read_po(f, locale=folder.name)
    else:
        po = Catalog(locale=folder.name, project=pot.project, header_comment=HEADER, fuzzy=False)
        if folder.name in PLURALS:
            po._num_plurals, po._plural_expr = 2, PLURALS[folder.name]
    # A copy: update() puts the template's own messages into the catalog.
    po.update(copy.deepcopy(pot), no_fuzzy_matching=True)
    po.obsolete.clear()
    old = classic(folder / "LC_MESSAGES" / "messages.po")
    ported = 0
    for m in po:
        if m.id and isinstance(m.id, str) and not m.string:
            text = carried(old, m.id)
            if text:
                m.string = text
                ported += 1
    path.write_bytes(b"")
    with path.open("wb") as f:
        write_po(f, po, width=0)
    done = sum(1 for m in po if m.id and (all(m.string) if isinstance(m.string, (tuple, list)) else m.string))
    print("{}: {} of {} translated, {} new from the classic interface".format(folder.name, done, len(po), ported))


def main():
    pot = template()
    with (ROOT / "webapp.pot").open("wb") as f:
        write_po(f, pot, width=0)
    print("{} texts".format(len(pot)))
    if os.environ.get("SKIP_PO_MERGE") == "1":  # Weblate owns the .po files (update-translations.yml)
        return
    for folder in sorted(p for p in TRANSLATIONS.iterdir() if (p / "LC_MESSAGES").is_dir()):
        update(pot, folder)


if __name__ == "__main__":
    main()
