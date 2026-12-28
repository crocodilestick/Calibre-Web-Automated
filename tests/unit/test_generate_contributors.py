# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""CONTRIBUTORS credits people named in Co-authored-by trailers, not only commit
authors (GitHub's contributors list leaves co-authors out)."""

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import generate_contributors as gc


def test_parse_coauthor():
    assert gc.parse_coauthor("Donovan Nichols <Donovan@Example.net>") == ("Donovan Nichols", "donovan@example.net")
    assert gc.parse_coauthor("ajn142 <>") == ("ajn142", "")
    assert gc.parse_coauthor("no brackets") is None


@pytest.mark.parametrize("name,email", [
    ("Claude Opus 5.5", "noreply@anthropic.com"),
    ("Claude", "someone@else.org"),
    ("Anonymous", "anonymous@example.com"),
    ("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com"),
    ("Barry (someone's automation assistant)", "barry@example.net"),
])
def test_tools_and_placeholders_are_not_people(name, email):
    assert not gc.is_person(name, email)


def test_collect_counts_each_commit_once_and_skips_tools():
    commits = [
        ("a1", ["Donovan Nichols <d@n.example>", "Claude Opus 5.5 <noreply@anthropic.com>"]),
        ("a2", ["Donovan Nichols <d@n.example>", "Donovan Nichols <D@N.example>"]),
        ("a3", ["ajn142 <>"]),
    ]
    people = gc.collect_coauthors(commits)
    assert people["d@n.example"] == {"name": "Donovan Nichols", "commits": 2, "sample": "a1"}
    assert people["ajn142"]["commits"] == 1
    assert len(people) == 2


def test_noreply_address_gives_the_login_without_a_lookup(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert gc.github_login_for("123+Some-User@users.noreply.github.com", "a1", None, 1) == "Some-User"
    assert gc.github_login_for("chloeroform@users.noreply.github.com", "a1", None, 1) == "chloeroform"
    assert gc.github_login_for("d@n.example", "a1", "o/r", 1) is None  # no token: name is shown


def test_section_uses_login_when_known_and_sorts_by_count():
    people = {"d@n.example": {"name": "Donovan Nichols", "commits": 8, "sample": "a"},
              "x@y.example": {"name": "Xavier", "commits": 1, "sample": "b"}}
    text = gc.format_coauthor_section(people, {"d@n.example": "Dbones202"})
    lines = [l for l in text.splitlines() if l.startswith("- ")]
    assert lines == ["- Dbones202 (8 co-authored commits)", "- Xavier (1 co-authored commit)"]


def test_reads_trailers_from_git_history(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    git("init", "-q")
    git("config", "user.email", "maint@example.net")
    git("config", "user.name", "Maintainer")
    git("commit", "-q", "--allow-empty", "-m", "Port of a fix\n\nCo-authored-by: Donovan Nichols <d@n.example>")
    git("commit", "-q", "--allow-empty", "-m", "No trailer here")
    commits = gc.git_coauthor_commits(tmp_path)
    assert len(commits) == 1
    assert commits[0][1] == ["Donovan Nichols <d@n.example>"]


def test_origin_repo_parses_https_and_ssh(tmp_path):
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    for url in ("https://github.com/crocodilestick/CWA-5.0.git", "git@github.com:crocodilestick/CWA-5.0.git"):
        subprocess.run(["git", "-C", str(tmp_path), "remote", "remove", "origin"], capture_output=True)
        subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", url], check=True)
        assert gc.origin_repo(tmp_path) == "crocodilestick/CWA-5.0"
