# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""A book's first Hardcover progress update starts a read instead of being dropped (#1718)."""

from unittest.mock import patch

import pytest

from cps.services import hardcover

pytestmark = pytest.mark.unit


def _client():
    with patch.object(hardcover.HardcoverClient, "get_privacy", return_value=1):
        return hardcover.HardcoverClient("token")


def _user_book(status, reads, edition=None):
    return {"id": 7, "status_id": status, "user_book_reads": reads,
            "edition": edition if edition is not None else {"id": 42, "pages": 200}}


def test_new_book_gets_a_read_and_its_progress():
    client = _client()
    calls = []

    def execute(query, variables=None):
        calls.append((query, variables))
        if "insert_user_book_read" in query:
            return {"insert_user_book_read": {"user_book_read": {"id": 99, "started_at": "2026-12-01"}}}
        return {}

    with patch.object(client, "get_user_book", return_value=None), \
         patch.object(client, "add_book", return_value=_user_book(hardcover.STATUS_READING, [])), \
         patch.object(client, "execute", side_effect=execute):
        client.update_reading_progress({"hardcover-id": "123"}, 50)
    update = [v for q, v in calls if "update_user_book_read" in q]
    assert update and update[0]["readId"] == 99 and update[0]["pages"] == 100


def test_finished_want_to_read_book_is_marked_read():
    client = _client()
    with patch.object(client, "get_user_book", return_value=_user_book(hardcover.STATUS_WANT_TO_READ, [])), \
         patch.object(client, "add_read", return_value={"id": 5, "started_at": "2026-12-01"}), \
         patch.object(client, "change_book_status") as status, \
         patch.object(client, "execute", return_value={}) as execute:
        client.update_reading_progress({"hardcover-id": "123"}, 100)
    status.assert_called_with(status.call_args.args[0], hardcover.STATUS_READ)
    variables = execute.call_args.kwargs["variables"]
    assert variables["readId"] == 5 and variables["finishedAt"]


def test_null_edition_does_not_raise():
    client = _client()
    book = _user_book(hardcover.STATUS_READING, [])
    book["edition"] = None
    with patch.object(client, "get_user_book", return_value=book), \
         patch.object(client, "execute") as execute:
        client.update_reading_progress({"hardcover-id": "123"}, 30)
    execute.assert_not_called()
