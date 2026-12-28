# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""
Hardcover.app GraphQL API client for syncing reading progress and annotations.

This module provides a client for interacting with Hardcover's GraphQL API to:
- Track reading progress
- Sync book annotations/highlights
- Manage reading journal entries
- Update book status (Want to Read, Reading, Read)
"""

from datetime import datetime
import requests

from .. import logger

log = logger.create()

# API Configuration
GRAPHQL_ENDPOINT = "https://api.hardcover.app/v1/graphql"
REQUEST_TIMEOUT = 10  # seconds

# Book Status Constants (Hardcover status IDs)
STATUS_WANT_TO_READ = 1
STATUS_READING = 2
STATUS_READ = 3

# Progress Calculation Constants
MAX_PROGRESS_PERCENTAGE = 100
DECIMAL_PLACES = 2  # For rounding percentages

USER_BOOK_FRAGMENT = """
    fragment userBookFragment on user_books {
        id
        status_id
        book_id
        book {
            slug
            title
        }
        edition  {
            id
            pages
        }
        user_book_reads(order_by: {started_at: desc}, where: {finished_at: {_is_null: true}}) {
            id
            started_at
            finished_at
            edition_id
            progress_pages
        }
    }"""


def escape_markdown(text):
    """Escape markdown special characters to prevent injection.

    Escapes both markdown syntax and HTML to prevent injection attacks
    when annotations are displayed on Hardcover.
    """
    if not text:
        return text
    # Order matters: backslash must be first to avoid double-escaping
    # Remove '-' and '.' as they don't need escaping in most markdown flavors
    # Add '<' and '>' to prevent HTML injection
    special_chars = ['\\', '`', '*', '_', '{', '}', '[', ']', '(', ')', '#', '+', '!', '|', '<', '>']
    for char in special_chars:
        text = text.replace(char, '\\' + char)
    return text


class MissingHardcoverToken(Exception):
    """Exception raised when Hardcover API token is missing."""
    pass


class HardcoverClient:
    def __init__(self, token: str):
        if not token:
            raise MissingHardcoverToken("Hardcover API token is required")
        self.endpoint = GRAPHQL_ENDPOINT
        self.headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        }
        try:
            self.privacy = self.get_privacy()
        except Exception as e:
            log.error(f"Error fetching Hardcover account privacy setting: {e}")
            raise

    def get_privacy(self):
        query = """
            {
                me {
                    account_privacy_setting_id
                }
            }"""
        response = self.execute(query)
        return (response.get("me")[0] or [{}]).get("account_privacy_setting_id", 1)

    def get_user_book(self, ids):
        ids = self.parse_identifiers(ids)
        # Return None if no hardcover identifiers present
        if not ids or not any(key in ids for key in ["hardcover-edition", "hardcover-id", "hardcover-slug"]):
            log.warning("No Hardcover identifiers (hardcover-id, hardcover-edition, or hardcover-slug) found for book. Skipping Hardcover sync.")
            return None

        query = ""
        variables = {}
        if "hardcover-edition" in ids and "hardcover-id" in ids:
            # A user has a book once, in the edition they picked, which may not be ours.
            query = """
                query ($edition: Int, $query: Int) {
                    me {
                        user_books(where: {_or: [{edition_id: {_eq: $edition}}, {book: {id: {_eq: $query}}}]}) {
                            ...userBookFragment
                        }
                    }
                }"""
            variables = {"edition": ids["hardcover-edition"], "query": ids["hardcover-id"]}
        elif "hardcover-edition" in ids:
            query = """
                query ($query: Int) {
                    me {
                        user_books(where:  {edition_id: {_eq: $query}}) {
                            ...userBookFragment
                        }
                    }
                }"""
            variables["query"] = ids["hardcover-edition"]
        elif "hardcover-id" in ids:
            query = """
                query ($query: Int) {
                    me {
                        user_books(where: {book: {id: {_eq: $query}}}) {
                            ...userBookFragment
                        }
                    }
                }"""
            variables["query"] = ids["hardcover-id"]
        elif "hardcover-slug" in ids:
            query = """
                query ($slug: String!) {
                    me {
                        user_books(where: {book: {slug: {_eq: $slug}}}) {
                            ...userBookFragment
                        }
                    }
                }"""
            variables["slug"] = ids["hardcover-slug"]
        query += USER_BOOK_FRAGMENT
        response = self.execute(query, variables)
        return next(iter(response.get("me")[0].get("user_books")), None)

    # TODO Add option for autocreate if missing books instead of forcing it.
    def update_reading_progress(self, identifiers, progress_percent):
        ids = self.parse_identifiers(identifiers)
        if len(ids) != 0:
            book = self.get_user_book(ids)
            # Book doesn't exist, add it in Reading status
            if not book:
                book = self.add_book(ids, status=STATUS_READING)
                if not book:
                    return
            # Book is either WTR or Read, and we aren't finished reading
            if book.get("status_id") != STATUS_READING and progress_percent != MAX_PROGRESS_PERCENTAGE:
                book = self.change_book_status(book, STATUS_READING)
            # Book is already marked as read, and we are also done
            if book.get("status_id") == STATUS_READ and progress_percent == MAX_PROGRESS_PERCENTAGE:
                return
            # "edition" can be present but null (#1718).
            edition = book.get("edition") or {}
            pages = edition.get("pages") or 0
            if pages:
                pages_read = round(pages * (progress_percent / 100))
                read = next(iter(book.get("user_book_reads") or []), None)
                if not read:
                    # A book just added, or moved from Want to Read, has no read yet:
                    # start one, or its first (maybe only) progress update is lost (#1718).
                    read = self.add_read(book, pages_read)
                if not read:
                    log.info("Hardcover: no read for user book %s, progress not synced", book.get("id"))
                    return
                else:
                    mutation = """
                    mutation ($readId: Int!, $pages: Int, $editionId: Int, $startedAt: date, $finishedAt: date) {
                        update_user_book_read(id: $readId, object: {
                            progress_pages: $pages,
                            edition_id: $editionId,
                            started_at: $startedAt,
                            finished_at: $finishedAt
                        }) {
                            id
                        }
                    }"""
                    variables = {
                        "readId": int(read.get("id")),
                        "pages": pages_read,
                        "editionId": int(edition["id"]) if edition.get("id") else None,
                        "startedAt": read.get(
                            "started_at", datetime.now().strftime("%Y-%m-%d")
                        ),
                        "finishedAt": (
                            datetime.now().strftime("%Y-%m-%d")
                            if progress_percent == MAX_PROGRESS_PERCENTAGE
                            else None
                        ),
                    }
                    if progress_percent == MAX_PROGRESS_PERCENTAGE:
                        self.change_book_status(book, STATUS_READ)
                    self.execute(query=mutation, variables=variables)
            elif progress_percent == MAX_PROGRESS_PERCENTAGE:
                # Progress is sent in pages, so this edition can't have any. Finished still counts.
                self.change_book_status(book, STATUS_READ)
            return
        else:
            return

    def change_book_status(self, book, status):
        mutation = (
            """
            mutation ($id:Int!, $status_id: Int!) {
                update_user_book(id: $id, object: {status_id: $status_id}) {
                    error
                    user_book {
                        ...userBookFragment
                    }
                }
            }"""
            + USER_BOOK_FRAGMENT
        )
        variables = {"id": book.get("id"), "status_id": status}
        response = self.execute(query=mutation, variables=variables)
        return response.get("update_user_book", {}).get("user_book", {})


    def add_journal_entry(self, identifiers, note_text, progress_percent=None, progress_page=None, highlighted_text=None, highlight_color=None):
        """
        Add a journal entry (reading note) to Hardcover.

        Args:
            identifiers: Book identifiers (hardcover-id, hardcover-edition, isbn)
            note_text: The note text to add
            progress_percent: Optional reading progress (0-100)
            highlighted_text: Optional highlighted quote

        Returns:
            Response from Hardcover API or None if failed
        """
        ids = self.parse_identifiers(identifiers)
        if len(ids) == 0:
            log.warning("No valid Hardcover identifiers found")
            return None

        book = self.get_user_book(ids)
        if not book:
            log.warning("Book not found on Hardcover, cannot add journal entry")
            return None

        user_book_id = book.get("book_id")
        if not user_book_id:
            log.warning("No user_book_id found")
            return None

        # Combine highlighted text and note
        # Escape markdown special characters to prevent injection
        journal_text = ""
        if highlighted_text:
            escaped_highlight = escape_markdown(highlighted_text)
            if note_text:
                escaped_note = escape_markdown(note_text)
                journal_text = f'> {escaped_highlight}' + '\n\n -- ' + escaped_note
            else:
                journal_text = f'> {escaped_highlight}'
        elif note_text:
            # This shouldn't happen but just in case
            journal_text = escape_markdown(note_text)
        else:
            log.warning("No text provided for journal entry")
            return None

        # Calculate page number and prepare metadata if progress is provided
        metadata = {}
        if progress_percent is not None or progress_page is not None:
            pages = (book.get("edition") or {}).get("pages") or 0

            # Calculate actual page number from percentage or use provided page
            page_number = progress_page if progress_page else round(pages * (progress_percent / 100))

            # Calculate percentage from page number if only page was provided
            page_percent = round((page_number / pages) * 100, DECIMAL_PLACES) if pages else None

            # Use provided percentage or calculated percentage
            percent = round(progress_percent, DECIMAL_PLACES) if progress_percent is not None else page_percent

            # Match Hardcover's web UI metadata structure for progress tracking.
            # Without a page count there is no position to give; the highlight still goes.
            if pages:
                metadata["position"] = {
                    "type": "pages",           # Progress type (pages vs. percentage)
                    "value": page_number,      # Current page number
                    "percent": percent,        # Overall progress percentage
                    "possible": pages          # Total pages in book
                }
                log.info(f"Highlight at page {page_number} of {pages} ({percent}%)")

        mutation = """
            mutation ($bookId: Int!, $entry: String!, $event: String!, $privacySettingId: Int!, $editionId: Int, $actionAt: date, $tags: [BasicTag]!, $metadata: jsonb) {
                insert_reading_journal(object: {
                    book_id: $bookId,
                    entry: $entry,
                    event: $event,
                    privacy_setting_id: $privacySettingId,
                    edition_id: $editionId,
                    action_at: $actionAt,
                    tags: $tags,
                    metadata: $metadata
                }) {
                    errors
                    id
                    reading_journal {
                        id
                        entry
                    }
                }
            }"""
        variables = {
            "bookId": int(book.get("book_id")),
            "entry": journal_text,
            # quote or note in Hardcover,
            "event": "note" if note_text else "quote",
            "privacySettingId": self.privacy,
            "editionId": int(book.get("edition", {}).get("id")) if book.get("edition") else None,
            "tags": [
                {"tag": "CWA", "category": "general", "spoiler": False},
                {"tag": "Kobo", "category": "general", "spoiler": False}
            ],
            "metadata": metadata if metadata else None
        }

        # Add the highlight color as a tag
        if highlight_color:
            variables["tags"].append({"tag": highlight_color, "category": "general", "spoiler": False})

        try:
            response = self.execute(query=mutation, variables=variables)

            if not response:
                log.error("Empty response from Hardcover API")
                return None

            errors = response.get("insert_reading_journal", {}).get("errors")
            if errors:
                log.error(f"Hardcover journal entry errors: {errors}")
                return None

            journal_entry = response.get("insert_reading_journal", {}).get("reading_journal")
            if not journal_entry:
                log.error("No journal entry returned in response")
                return None

            return journal_entry
        except requests.exceptions.Timeout as e:
            log.error(f"Timeout syncing to Hardcover: {e}")
            return None
        except requests.exceptions.RequestException as e:
            log.error(f"Network error syncing to Hardcover: {e}")
            return None
        except (KeyError, AttributeError) as e:
            log.error(f"Malformed Hardcover API response: {e}")
            return None
        except Exception as e:
            log.error(f"Unexpected error adding journal entry: {e}")
            import traceback
            log.error(traceback.format_exc())
            return None


    def update_journal_entry(self, journal_id: int, note_text: str | None = None, highlighted_text: str | None = None):
        """
        Update a journal entry (reading note) in Hardcover.

        Args:
            journal_id: The ID of the journal entry to update
            note_text: The note text to update
            highlighted_text: The highlighted text to update
        """
        # Combine highlighted text and note
        # Escape markdown special characters to prevent injection
        journal_text = ""
        if highlighted_text:
            escaped_highlight = escape_markdown(highlighted_text)
            if note_text:
                escaped_note = escape_markdown(note_text)
                journal_text = f'> {escaped_highlight}' + '\n\n -- ' + escaped_note
            else:
                journal_text = f'> {escaped_highlight}'
        elif note_text:
            # This shouldn't happen but just in case
            journal_text = escape_markdown(note_text)
        else:
            log.warning("No text provided for journal entry")
            return None
        mutation = """
            mutation ($journalId: Int!, $entry: String!, $event: String!) {
                update_reading_journal(id: $journalId, object: {
                    entry: $entry,
                    event: $event,
                }) {
                    errors
                    id
                }
            }"""
        variables = {
            "journalId": journal_id,
            "entry": journal_text,
            # quote or note in Hardcover,
            "event": "note" if note_text else "quote",
        }
        try:
            response = self.execute(query=mutation, variables=variables)

            if not response:
                log.error("Empty response from Hardcover API")
                return None

            errors = response.get("update_reading_journal", {}).get("errors")
            if errors:
                log.error(f"Hardcover journal entry errors: {errors}")
                return None

            # The answer has the entry's id, not the entry itself.
            updated_id = response.get("update_reading_journal", {}).get("id")
            if not updated_id:
                log.error("No journal entry returned in response")
                return None

            return {"id": updated_id}
        except requests.exceptions.Timeout as e:
            log.error(f"Timeout syncing to Hardcover: {e}")
            return None
        except requests.exceptions.RequestException as e:
            log.error(f"Network error syncing to Hardcover: {e}")
            return None
        except (KeyError, AttributeError) as e:
            log.error(f"Malformed Hardcover API response: {e}")
            return None
        except Exception as e:
            log.error(f"Unexpected error adding journal entry: {e}")
            import traceback
            log.error(traceback.format_exc())
            return None

    def delete_journal_entry(self, journal_id: int):
        """
        Delete a journal entry from Hardcover.

        Args:
            journal_id: The ID of the journal entry to delete

        Returns:
            The deleted journal entry ID or None if failed
        """
        mutation = """
            mutation ($journal_id: Int!) {
                delete_reading_journal(id: $journal_id) {
                    id
                }
            }"""
        variables = {"journal_id": journal_id}
        response = self.execute(query=mutation, variables=variables)
        return response.get("delete_reading_journal", {}).get("id")

    def add_book(self, identifiers, status=1):
        ids = self.parse_identifiers(identifiers)
        # Return None if no hardcover-id present (required for adding book)
        if not ids or "hardcover-id" not in ids:
            log.warning("No hardcover-id identifier found for book. Cannot add book to Hardcover. Please fetch metadata to add Hardcover identifiers.")
            return None

        mutation = (
            """
            mutation ($object: UserBookCreateInput!) {
                insert_user_book(object: $object) {
                    error
                    user_book {
                        ...userBookFragment
                    }
                }
            }"""
            + USER_BOOK_FRAGMENT
        )
        variables = {
            "object": {
                "book_id": int(ids.get("hardcover-id")),
                "edition_id": (
                    int(ids.get("hardcover-edition"))
                    if ids.get("hardcover-edition")
                    else None
                ),
                "status_id": status,
                "privacy_setting_id": self.privacy,
            }
        }
        response = self.execute(query=mutation, variables=variables)
        return response.get("insert_user_book", {}).get("user_book", {})

    def add_read(self, book, pages=0):
        mutation = """
            mutation ($id: Int!, $pages: Int, $editionId: Int, $startedAt: date) {
                insert_user_book_read(user_book_id: $id, user_book_read: {
                    progress_pages: $pages,
                    edition_id: $editionId,
                    started_at: $startedAt,
                }) {
                    error
                    user_book_read {
                        id
                        started_at
                        finished_at
                        edition_id
                        progress_pages
                    }
                }
            }"""
        edition = book.get("edition") or {}
        variables = {
            "id": int(book.get("id")),
            "editionId": int(edition["id"]) if edition.get("id") else None,
            "pages": pages,
            "startedAt": datetime.now().strftime("%Y-%m-%d"),
        }
        response = self.execute(query=mutation, variables=variables) or {}
        return (response.get("insert_user_book_read") or {}).get("user_book_read")

    def parse_identifiers(self, identifiers):
        if type(identifiers) != dict:
            return {id.type: id.val for id in identifiers if "hardcover" in id.type}
        return identifiers

    def execute(self, query, variables=None):
        payload = {"query": query, "variables": variables or {}}
        response = requests.post(self.endpoint, json=payload, headers=self.headers, timeout=REQUEST_TIMEOUT)
        try:
            response.raise_for_status()
        except requests.exceptions.HTTPError as e:
            # 401 Unauthorized means invalid/missing token - treat as missing token
            if response.status_code == 401:
                raise MissingHardcoverToken("Invalid or expired Hardcover API token")
            raise Exception(f"HTTP error occurred: {e}")
        result = response.json()
        if "errors" in result:
            raise Exception(f"GraphQL error: {result['errors']}")
        return result.get("data", {})
