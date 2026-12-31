# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from . import paths as cwa_paths
import hashlib
import os
import json
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import inspect

from cps import logger, db
from cps import metadata_match as matching
from cps.book_filter import whole_library
from cps.services import metadata_history as history
from cps.search_metadata import cl as metadata_providers
import sys
sys.path.insert(1, cwa_paths.scripts_dir())
from cwa_db import CWA_DB
import value_rules

log = logger.create()

DEFAULT_PROVIDERS = ["hardcover", "ibdb", "google"]
# After this many unanswered calls in a row a provider is left alone for a while, so a
# long run does not wait for a dead or rate-limited one on every book.
_REFUSALS_BEFORE_PAUSE = 3
_PAUSE_SECONDS = 300.0
_CALL_GAP_SECONDS = 1.0      # between two calls to one provider; IBDb refuses faster runs


@dataclass
class FetchResult:
    outcome: str
    changes: list = field(default_factory=list)
    providers: list = field(default_factory=list)
    down: list = field(default_factory=list)      # providers that did not answer
    log_id: int = None                            # the row in the change log

    @property
    def applied(self):
        return self.outcome == history.APPLIED

    @property
    def retry(self):
        """Worth trying again later: a provider that might have helped did not answer, or
        the library was busy."""
        return bool(self.down) or self.outcome == history.NO_ANSWER


def fetch_and_apply_metadata(book_id: int) -> bool:
    """Fetch metadata for a newly imported book, if the admin turned that on.
    True when the book changed."""
    result = fetch_for_book(book_id)
    return bool(result and result.applied)


@dataclass
class Refresh:
    """What somebody asked for when fetching chosen books again: the fields to touch, and
    whether to replace the values that are there."""
    fields: set
    replace: bool = False


def fetch_for_book(book_id: int, source: str = "import", new_cover: bool = False, refresh: Refresh = None):
    """Look a book up and write what was found. None when there was nothing to do.

    ``source`` "import" follows the settings for new books. "gaps" is the run over existing
    books: it works with the setting off, and only ever fills in what is missing. So does
    "repair", for books just put back to their file's values. ``new_cover``: an admin said the
    cover is wrong, so a match's cover replaces it, once the old one is kept for Undo.
    ``refresh`` goes with source "refresh" and wins over the settings.
    """
    session = None
    try:
        if not db.CalibreDB.session_factory:
            log.error("CalibreDB not initialized; skipping metadata fetch")
            return None
        settings = CWA_DB().get_cwa_settings()
        if new_cover:
            settings = dict(settings, auto_metadata_update_cover=True)
        if refresh:
            settings = _with_fields(settings, refresh.fields)
        if source == "import" and not settings.get('auto_metadata_fetch_enabled', False):
            log.debug("Auto metadata fetch disabled by administrator")
            return None

        library = db.CalibreDB(expire_on_commit=False, init=True)
        session = library.session
        record = library.get_book(book_id)
        if not record:
            log.error(f"Book with ID {book_id} not found")
            return None
        title, uuid = record.title, str(getattr(record, "uuid", "") or "")

        def done(outcome, **found):
            matches = found.pop("matches", ())
            closest = found.pop("closest", None)
            row = history.record(
                book_id, uuid, title, source, outcome, found.get("providers", ()), found.get("changes", ()),
                [{"provider": p.name, "grade": p.grade, "reason": p.reason, "title": p.result.title} for p in matches],
                closest.record if closest else None)
            return FetchResult(outcome, log_id=row, **found)

        # Books the owner looks after by hand carry this text in their description.
        sentinel = (settings.get('auto_metadata_ignore_sentinel', '') or '').strip()
        if sentinel and record.comments and sentinel in (record.comments[0].text or ""):
            log.info(f"Skipping metadata fetch for book '{title}' - ignore sentinel found in description")
            return done(history.SKIPPED)

        replace = refresh.replace if refresh else (
            source == "import" and not settings.get('auto_metadata_smart_application', False))
        if refresh and not replace and record.tags:     # "only what is missing" holds for tags too
            settings = _with_fields(settings, refresh.fields - {"tags"})
        enabled = enabled_fields(settings)
        book = matching.Book(
            title=title or "", authors=[a.name for a in (record.authors or [])],
            isbn=matching.book_isbn(record),
            languages=frozenset(l.lang_code for l in (getattr(record, "languages", None) or [])))
        check_number = source == "repair" and _may_lack_series_number(record)
        wanted = {"cover"} if new_cover else set()
        if refresh and replace:
            # Ask on when the first match lacks one of these. Many books have no series, rating
            # or ISBN anywhere, and every provider would be asked in vain.
            wanted |= refresh.fields - {"series", "rating", "identifiers"}
        missing = _missing_fields(record) | wanted | ({"series"} if check_number else set())
        # End the read before going online: the lookups take seconds, and someone may edit
        # the book meanwhile.
        session.rollback()

        providers = _active_providers(settings)
        if not providers:
            log.info("No metadata provider is switched on; nothing to ask about '%s'", title)
            return done(history.NO_ANSWER)
        # A book in one language is looked up in that language's store, where a provider has several.
        language = next(iter(book.languages)) if len(book.languages) == 1 else None
        found = matching.gather(book, missing, enabled, providers,
                                lambda provider, query: _search(provider, query, language),
                                replace=replace, languages_of=_result_languages)
        usable = found.usable
        if not found.asked:
            log.info("'%s' lacks nothing the providers could add", title)
            return done(history.NOTHING_NEW)
        if not usable:
            if found.down:
                return done(history.NO_ANSWER, down=found.down)
            if found.picks:
                log.info("Only a possible match for '%s' (%s), leaving it alone", title,
                         ", ".join(f"{p.name}: {p.result.title}" for p in found.picks))
                return done(history.UNSURE, closest=found.closest)
            log.info("No match for '%s' from %s", title, ", ".join(found.asked))
            return done(history.NO_MATCH, closest=found.closest)

        record = library.get_book(book_id)
        if not record:
            return None
        check_number = check_number and _may_lack_series_number(record)
        values, sources = matching.merge(
            usable, _missing_fields(record) | wanted | ({"series"} if check_number else set()), enabled, replace)
        number = _better_series_number(record, values.pop("series", None)) if check_number else None
        if check_number and number is None:
            sources.pop("series", None)
        before = history.snapshot(record)
        old_cover = _keep_old_cover(record) if (replace or new_cover) and "cover" in values and before["cover"] else False
        if new_cover and before["cover"] and not old_cover:     # no way back, so leave it
            values.pop("cover", None)
        written, rules = _tidied(values)
        _leave_out_same(written, before)
        if number is not None:      # saved with the rest, or on its own below
            record.series_index = number
        applied = _apply_metadata_to_book(record, written, library, smart=not replace, settings=settings,
                                          changed=number is not None, new_cover=new_cover)
        if old_cover:
            old_cover = history.settle_cover(book_id, getattr(written, "cover_saved", False))
        changes = history.changes_between(
            before, history.snapshot(record), sources,
            new_cover=getattr(written, "cover_saved", False), cover_kept=old_cover) if applied else []
        if applied:
            value_rules.save_use(rules)
        names = list(dict.fromkeys(c["provider"] for c in changes))
        if changes and refresh:
            _pass_on(record, changes)
        if changes:
            log.info("Filled %s of '%s' from %s", ", ".join(c["field"] for c in changes), title, ", ".join(names))
            return done(history.APPLIED, changes=changes, providers=names, down=found.down, matches=usable)
        unfinished = found.down or getattr(written, "failed", False)
        if refresh:     # a match is an answer, even when another provider had none
            unfinished = getattr(written, "failed", False) or getattr(written, "cover_failed", False)
        return done(history.NO_ANSWER if unfinished else history.NOTHING_NEW, down=found.down, matches=usable)
    except Exception as e:
        log.error(f"Error fetching metadata for book {book_id}: {e}", exc_info=True)
        if session is not None:
            try:
                session.rollback()
            except Exception:
                pass
        return None
    finally:
        if session is not None:
            session.close()


def apply_closest(book, closest, calibre_db_instance) -> bool:
    """Apply the result the fetch turned down (``closest`` of a change log row), because an
    admin says it is this book after all. Same settings as the fetch; logged, with undo."""
    settings = CWA_DB().get_cwa_settings()
    smart = bool(settings.get('auto_metadata_smart_application', False))
    values, provider = closest.get("result") or {}, closest.get("provider") or ""
    book_id, uuid = book.id, str(book.uuid or "")
    before = history.snapshot(book)
    old_cover = _keep_old_cover(book) if values.get("cover") and before["cover"] and not smart else False
    written, rules = _tidied(values)
    applied = _apply_metadata_to_book(book, written, calibre_db_instance, smart=smart, settings=settings)
    if old_cover:
        old_cover = history.settle_cover(book_id, getattr(written, "cover_saved", False))
    if not applied:
        return False
    value_rules.save_use(rules)
    calibre_db_instance.session.expire(book)    # a new description only shows once re-read
    changes = history.changes_between(before, history.snapshot(book), dict.fromkeys(matching.FIELDS, provider),
                                      new_cover=getattr(written, "cover_saved", False), cover_kept=old_cover)
    if not changes:
        return False
    history.record(book_id, uuid, book.title, "review", history.APPLIED, [provider], changes,
                   [{"provider": provider, "grade": matching.SURE, "reason": "chosen", "title": values.get("title")}])
    return True


def enabled_fields(settings):
    """The fields the admin lets automatic fetching touch."""
    return {name for name in matching.FIELDS if settings.get('auto_metadata_update_' + name, True)}


def _with_fields(settings, fields):
    """The settings with exactly these fields switched on."""
    return dict(settings, **{'auto_metadata_update_' + name: name in fields for name in matching.FIELDS})


def _missing_fields(book):
    """The fields this book lacks. "identifiers" stands for an ISBN."""
    comments = getattr(book, "comments", None) or []
    lacks = {
        "title": not _has_meaningful_title(book),
        "authors": not _has_meaningful_authors(book),
        "description": not (comments and (comments[0].text or "").strip()),
        "cover": not getattr(book, "has_cover", False),
        "publisher": not getattr(book, "publishers", None),
        "published_date": not _has_pubdate(book),
        "series": not getattr(book, "series", None),
        "tags": not getattr(book, "tags", None),
        "rating": not any(getattr(r, "rating", 0) for r in (getattr(book, "ratings", None) or [])),
        "identifiers": not matching.book_isbn(book),
    }
    return {name for name, empty in lacks.items() if empty}


def _may_lack_series_number(book):
    """A series with number 1, which is also what files say that don't know the number."""
    try:
        return bool(book.series) and float(book.series_index) == 1
    except (TypeError, ValueError):
        return False


def _better_series_number(book, found):
    """The number a match gives for the series the book is in, or None."""
    if not found or matching.normalize_title(found[0]) != matching.normalize_title(book.series[0].name):
        return None
    try:
        number = float(found[1])
    except (TypeError, ValueError):
        return None
    return str(number) if number > 0 and number != 1 else None


def _active_providers(settings):
    """The providers automatic fetching may ask, in the admin's order."""
    try:
        order = json.loads(settings.get('metadata_provider_hierarchy') or "null") or DEFAULT_PROVIDERS
    except (json.JSONDecodeError, TypeError):
        order = DEFAULT_PROVIDERS
    try:  # catch up with a community provider installed in another process
        from cps.search_metadata import refresh_if_changed
        refresh_if_changed()
    except Exception:
        pass
    enabled = _parse_metadata_providers_enabled(settings.get('metadata_providers_enabled', '{}'))
    known = {p.__id__: p for p in metadata_providers}
    return [known[i] for i in order if i in known and enabled.get(i, True) and known[i].active]


_refusals = {}      # provider id -> (unanswered calls in a row, paused until)
_last_call = {}     # provider id -> when it was last asked


def provider_paused():
    """Whether some provider is being left alone after refusing several calls in a row."""
    now = time.monotonic()
    return any(until > now for _count, until in _refusals.values())


def _search(provider, query, book_language=None):
    """``(results, answered)`` for one query, within the lookup deadline."""
    from cps.services import lookups
    count, paused_until = _refusals.get(provider.__id__, (0, 0.0))
    if time.monotonic() < paused_until:
        return [], False
    wait = _last_call.get(provider.__id__, float("-inf")) + _CALL_GAP_SECONDS - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last_call[provider.__id__] = time.monotonic()
    extra = lookups.language_kwargs(provider, book_language)
    outcome = lookups.run_lookups([(provider.__id__, lambda: provider.search(query, "", "en", **extra))])
    answered = outcome.answered(provider.__id__)
    if answered:
        _refusals.pop(provider.__id__, None)
        return outcome.done[provider.__id__] or [], True
    reason = outcome.refused.get(provider.__id__) or outcome.failed.get(provider.__id__) or "no answer in time"
    log.warning("%s did not answer for '%s': %s", provider.__name__, query, reason)
    count += 1
    _refusals[provider.__id__] = (count, time.monotonic() + _PAUSE_SECONDS if count >= _REFUSALS_BEFORE_PAUSE else 0.0)
    return [], False


def _result_languages(result):
    """ISO 639-2 codes for the languages a provider reports (English names or codes)."""
    from cps import isoLanguages
    codes, names = set(), []
    for value in getattr(result, "languages", None) or []:
        value = str(value or "").strip()
        if len(value) == 3 and value.islower():
            codes.add(value)
        elif len(value) == 2:
            codes.add(isoLanguages.get_lang3(value.lower()))
        elif value:
            names.append(value)
    if names:
        codes.update(isoLanguages.get_language_code_from_name("en", names, []))
    return codes - {None, "", "und"}


def _as_metadata(values):
    """The merged fields in the shape _apply_metadata_to_book reads."""
    series, series_index = values.get("series") or (None, None)
    return SimpleNamespace(
        title=values.get("title"), authors=values.get("authors"), description=values.get("description"),
        publisher=values.get("publisher"), publishedDate=values.get("published_date"), series=series,
        series_index=series_index, tags=values.get("tags"), rating=values.get("rating"),
        identifiers=values.get("identifiers"), cover=values.get("cover"))


def _tidied(values):
    """``(metadata, rules)``: the merged fields with the Metadata manager's rules applied, before
    any of it reaches the book."""
    metadata = _as_metadata(values)
    rules = value_rules.load(known=_known_values)
    for name, value in rules.clean_found(vars(metadata), count=True).items():
        setattr(metadata, name, value)
    return metadata, rules


def _leave_out_same(metadata, current):
    """Drop what the book already has. Writing it again would date the book as changed, and
    every Kobo would download it anew. ``current`` is a snapshot. Names that differ in capitals
    only are the same: the library keeps the spelling it has."""
    def names(values):
        return [v.strip().casefold() for v in values if v and v.strip()]

    if metadata.title and metadata.title.strip() == current["title"]:
        metadata.title = None
    if metadata.publisher and names([metadata.publisher]) == names([current["publisher"]]):
        metadata.publisher = None
    if metadata.description and metadata.description.strip() == current["description"].strip():
        metadata.description = None
    if metadata.authors and names(metadata.authors) == names(current["authors"]):
        metadata.authors = None
    if metadata.tags:
        had = set(names(current["tags"]))
        metadata.tags = [t for t in metadata.tags if t and t.strip().casefold() not in had]
    if metadata.identifiers:
        metadata.identifiers = {k: v for k, v in metadata.identifiers.items() if current["identifiers"].get(k) != v}
    if metadata.series and current["series"] and names([metadata.series]) == names([current["series"]["name"]]):
        try:    # a match that doesn't know the number must not make it 1
            if float(metadata.series_index or current["series"]["index"]) == float(current["series"]["index"]):
                metadata.series = None
        except (TypeError, ValueError):
            pass
    try:
        if metadata.rating and int(float(metadata.rating) * 2) == current["rating"]:
            metadata.rating = None
    except (TypeError, ValueError):
        pass
    date = metadata.publishedDate
    date = date if isinstance(date, str) else getattr(date, "strftime", lambda _f: "")("%Y-%m-%d")
    # "1815" says less than the date that is there, not something else.
    if date and current["published_date"].startswith(date):
        metadata.publishedDate = None


def _pass_on(book, changes):
    """After somebody asked for new metadata, as after an edit: the worker writes it into the
    book's files, and Kobos that have the book get it again. Both are best effort."""
    from . import config
    if not getattr(config, "config_use_google_drive", False):      # its files aren't here
        payload = {"title": book.title, "authors": " & ".join(a.name for a in db._ordered_authors(book)),
                   "_cwa_meta": {"modify_date": True, "change_count": len(changes), "has_content": True,
                                 "source": "metadata_refresh", "timestamp": datetime.now().isoformat()}}
        try:
            folder = cwa_paths.metadata_change_logs_dir()
            os.makedirs(folder, exist_ok=True)
            name = "{}-{}.json".format(datetime.now().strftime("%Y%m%d%H%M%S"), book.id)
            with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=4, ensure_ascii=False)
        except OSError as e:
            log.warning("The new metadata of book %s will not reach its files: %s", book.id, e)
    try:
        con = sqlite3.connect(cwa_paths.app_db_path(), timeout=30)
        try:
            with con:
                con.execute("UPDATE kobo_synced_books SET resend = 1 WHERE book_id = ?", (book.id,))
        finally:
            con.close()
    except sqlite3.Error as e:
        log.warning("Kobos will not get the new metadata of book %s by themselves: %s", book.id, e)


def _known_values(field, keys):
    return value_rules.known_in(os.path.join(_library_path(), "metadata.db"))(field, keys)


def _library_path():
    from . import config
    try:
        return config.get_book_path()
    except AttributeError:  # settings not loaded in this process
        return cwa_paths.library_dir()


def _keep_old_cover(book):
    from . import config
    if getattr(config, 'config_use_google_drive', False):
        return False
    return history.keep_cover(book.id, os.path.join(_library_path(), book.path, "cover.jpg"))


def _apply_metadata_to_book(book, metadata, calibre_db_instance, smart=None, settings=None, changed=False,
                             new_cover=False) -> bool:
    """
    Apply fetched metadata to a book record.
    
    Args:
        book: The book database record
        metadata: The metadata record from provider
        calibre_db_instance: Database instance
        smart: only fill in what is missing (default: the setting)
        settings: CWA settings, when the caller has them
        changed: the caller already changed the record, so save it in any case
        new_cover: replace the cover, smart mode or not
        
    Returns:
        bool: True if metadata was successfully applied
    """
    try:
        # Get CWA settings to check smart application preference and field selections
        cwa_settings = settings if settings is not None else CWA_DB().get_cwa_settings()
        use_smart_application = (cwa_settings.get('auto_metadata_smart_application', False)
                                 if smart is None else smart)
        
        updated = changed
        names_before = _shared_names(book)

        # The cover first (#1117): the download takes seconds, and once a field below has
        # changed, the library is locked for every other writer until the commit. The file
        # moves along when a new title or author renames the folder. Smart mode keeps an
        # existing cover.
        cover_url = getattr(metadata, 'cover', None)
        if (cwa_settings.get('auto_metadata_update_cover', True) and
                isinstance(cover_url, str) and cover_url.startswith(('http://', 'https://')) and
                not (use_smart_application and book.has_cover and not new_cover)):
            had = _cover_digest(book)
            saved = _save_fetched_cover(book, cover_url)
            metadata.cover_failed = saved is False
            if saved and (had is None or _cover_digest(book) != had):
                book.has_cover = 1
                metadata.cover_saved = True
                updated = True

        # Title or authors changed: the folder and file names must follow (#1692).
        renamed = False
        
        # Update title - only if enabled in settings. Smart mode only fills a
        # missing title. It used to take the longer one, and a summary or study
        # guide's title is nearly always longer than the book's.
        if (cwa_settings.get('auto_metadata_update_title', True) and 
            metadata.title and metadata.title.strip()):
            if use_smart_application:
                if not _has_meaningful_title(book):
                    book.title = metadata.title.strip()
                    updated = renamed = True
            else:
                renamed = renamed or book.title != metadata.title.strip()
                book.title = metadata.title.strip()
                updated = True
            
        # Update authors - only if enabled in settings. In smart mode, never clear
        # an existing meaningful author (NextGen #403): a weak match must not replace a
        # correct author with a foreign edition's translator.
        if (cwa_settings.get('auto_metadata_update_authors', True) and
            metadata.authors and len(metadata.authors) > 0 and
            not (use_smart_application and _has_meaningful_authors(book))):
            from . import helper
            old_authors = [a.name for a in book.authors]
            # Clear existing authors
            book.authors.clear()
            # calibre stores a comma in a name as "|"
            for author_name in [(a or "").replace(",", "|") for a in metadata.authors]:
                if author_name and author_name.strip():
                    author = calibre_db_instance.get_author_by_name(author_name.strip())
                    if not author:
                        # Sort name as calibre makes it ("Doe, Jane"), not the plain name.
                        author = db.Authors(author_name.strip(),
                                            helper.get_sorted_author(author_name.strip().replace("|", ",")))
                        calibre_db_instance.session.add(author)
                    book.authors.append(author)
            if book.authors:
                book.author_sort = " & ".join(a.sort for a in book.authors)
            renamed = renamed or [a.name for a in book.authors] != old_authors
            updated = True
            
        # Update description - only if enabled in settings
        if (cwa_settings.get('auto_metadata_update_description', True) and 
            metadata.description and metadata.description.strip()):
            current_description = book.comments[0].text if book.comments else ""
            # Smart mode only fills a missing description, for the same reason as
            # the title: the longer text is often a summary's disclaimer.
            if use_smart_application:
                if not (current_description or "").strip():
                    if book.comments:
                        book.comments[0].text = metadata.description.strip()
                    else:
                        book.comments.append(db.Comments(metadata.description.strip(), book.id))
                    updated = True
            else:
                if book.comments:
                    book.comments[0].text = metadata.description.strip()
                else:
                    book.comments.append(db.Comments(metadata.description.strip(), book.id))
                updated = True
            
        # Update publisher - only if enabled in settings
        if (cwa_settings.get('auto_metadata_update_publisher', True) and 
            metadata.publisher and metadata.publisher.strip()):
            if use_smart_application:
                if not book.publishers or len(book.publishers) == 0:
                    publisher = calibre_db_instance.get_publisher_by_name(metadata.publisher.strip())
                    if not publisher:
                        publisher = db.Publishers(metadata.publisher.strip(), metadata.publisher.strip())
                        calibre_db_instance.session.add(publisher)
                    book.publishers = [publisher]
                    updated = True
            else:
                # Clear existing publishers and add new one
                book.publishers.clear()
                publisher = calibre_db_instance.get_publisher_by_name(metadata.publisher.strip())
                if not publisher:
                    publisher = db.Publishers(metadata.publisher.strip(), metadata.publisher.strip())
                    calibre_db_instance.session.add(publisher)
                book.publishers = [publisher]
                updated = True
                
        # Update tags if available and enabled in settings
        if (cwa_settings.get('auto_metadata_update_tags', True) and 
            hasattr(metadata, 'tags') and metadata.tags):
            for tag_name in metadata.tags:
                if tag_name and tag_name.strip():
                    tag = calibre_db_instance.get_tag_by_name(tag_name.strip())
                    if not tag:
                        tag = db.Tags(name=tag_name.strip())
                        calibre_db_instance.session.add(tag)
                    if tag not in book.tags:
                        book.tags.append(tag)
            updated = True
            
        # Update series if available and enabled in settings. Smart mode keeps an
        # existing series rather than overwriting it (NextGen #403).
        if (cwa_settings.get('auto_metadata_update_series', True) and
            hasattr(metadata, 'series') and metadata.series and metadata.series.strip() and
            not (use_smart_application and book.series)):
            series = calibre_db_instance.get_series_by_name(metadata.series.strip())
            if not series:
                series = db.Series(metadata.series.strip(), metadata.series.strip())
                calibre_db_instance.session.add(series)
            book.series.clear()
            book.series.append(series)
            
            # Set series index if available
            if hasattr(metadata, 'series_index') and metadata.series_index:
                try:
                    # Convert to float first to validate, then store as string (DB column is String)
                    float_value = float(metadata.series_index)
                    book.series_index = str(float_value)
                except (ValueError, TypeError):
                    book.series_index = '1.0'
            updated = True
            
        # Update published date if available and enabled in settings. Smart mode
        # keeps an existing publication date (NextGen #403).
        if (cwa_settings.get('auto_metadata_update_published_date', True) and
            hasattr(metadata, 'publishedDate') and metadata.publishedDate and
            not (use_smart_application and _has_pubdate(book))):
            try:
                if isinstance(metadata.publishedDate, str):
                    # Try to parse various date formats
                    for fmt in ['%Y-%m-%d', '%Y-%m', '%Y']:
                        try:
                            book.pubdate = datetime.strptime(metadata.publishedDate, fmt).date()
                            updated = True
                            break
                        except ValueError:
                            continue
                elif hasattr(metadata.publishedDate, 'date'):
                    book.pubdate = metadata.publishedDate.date()
                    updated = True
            except Exception as e:
                log.warning(f"Error parsing published date: {e}")
                
        # Update rating if available and enabled in settings. Smart mode keeps an
        # existing rating (NextGen #403).
        if (cwa_settings.get('auto_metadata_update_rating', True) and
            hasattr(metadata, 'rating') and metadata.rating and
            not (use_smart_application and any(r.rating for r in book.ratings))):
            try:
                rating_value = float(metadata.rating)
                if 0 <= rating_value <= 10:  # Calibre uses 0-10 scale
                    calibre_rating = int(rating_value * 2)
                    rating = calibre_db_instance.session.query(db.Ratings).filter(
                        db.Ratings.rating == calibre_rating).first()
                    if not rating:
                        rating = db.Ratings(rating=calibre_rating)
                        calibre_db_instance.session.add(rating)
                    book.ratings = [rating]
                    updated = True
            except (ValueError, TypeError):
                pass
                
        # Update identifiers if available and enabled in settings. Smart mode fills
        # in identifier types the book is missing but never overwrites an existing
        # value, so a correct ISBN is not clobbered by a foreign edition's (NextGen #403).
        if (cwa_settings.get('auto_metadata_update_identifiers', True) and
            hasattr(metadata, 'identifiers') and metadata.identifiers):
            # Another writer can supply an ISBN while we download the cover.
            state = inspect(book, raiseerr=False)
            if state is not None and state.persistent and not state.attrs.identifiers.history.has_changes():
                state.session.expire(book, ["identifiers"])
            for identifier_type, identifier_value in metadata.identifiers.items():
                if identifier_type and identifier_value:
                    # Check if identifier already exists
                    existing = False
                    for identifier in book.identifiers:
                        # Calibre's unique (book, type) key uses NOCASE.
                        if identifier.type.lower() == identifier_type.lower():
                            if not use_smart_application:
                                identifier.val = identifier_value
                                updated = True
                            existing = True
                            break
                    if not existing:
                        new_identifier = db.Identifiers(identifier_value, identifier_type, book.id)
                        calibre_db_instance.session.add(new_identifier)
                        book.identifiers.append(new_identifier)
                        updated = True
        
        if updated:
            if hasattr(book, 'last_modified'):
                book.last_modified = datetime.now(timezone.utc)
            if hasattr(calibre_db_instance, 'set_metadata_dirty'):
                calibre_db_instance.set_metadata_dirty(book.id)
            if renamed and book.authors:
                from . import helper, calibre_db as shared_calibre_db
                calibre_db_instance.session.flush()
                try:
                    # update_dir_structure reads the book through the shared instance;
                    # background processes (ingest) never initialised it.
                    if shared_calibre_db._session is None:
                        shared_calibre_db.init_db(expire_on_commit=False)
                    rename_error = helper.update_dir_structure(book.id, _library_path(),
                                                               db._ordered_authors(book)[0].name)
                except Exception as ex:
                    rename_error = ex
                if rename_error:
                    log.warning(f"Metadata applied but moving book {book.id} failed: {rename_error}")
            _delete_unused(calibre_db_instance.session, names_before, book)
            calibre_db_instance.session.commit()
            
        return updated
        
    except Exception as e:
        calibre_db_instance.session.rollback()
        metadata.failed = True
        log.error(f"Error applying metadata to book {getattr(book, 'id', 'unknown')}: {e}")
        return False


def _shared_names(book):
    """The authors, publishers, series and ratings of a book: rows it can share with others."""
    return [row for field in ("authors", "publishers", "series", "ratings") for row in getattr(book, field, None) or ()]


@whole_library()  # a name only hidden books still use must not be deleted
def _delete_unused(session, before, book):
    """Delete the names a fetch replaced when no other book has them, as an edit by hand does."""
    kept = {id(row) for row in _shared_names(book)}
    rows = [row for row in before if id(row) not in kept and getattr(inspect(row, raiseerr=False), "persistent", False)]
    if rows:
        session.flush()
    for row in rows:
        if session.query(db.Books.id).with_parent(row, type(row).books).first() is None:
            session.delete(row)


def _save_fetched_cover(book, cover_url):
    """Download a provider cover into the book's folder. True on success, None when the
    provider turned out to have no cover, only a stand-in picture."""
    from . import config, helper
    book_path = book.path
    if not getattr(config, 'config_use_google_drive', False):
        # Absolute path: save_cover joins it onto the configured library path,
        # which background processes may not have loaded.
        book_path = os.path.join(_library_path(), book.path)
    try:
        ok, message = helper.save_cover_from_url(cover_url, book_path)
    except Exception as ex:
        ok, message = False, ex
    if not ok:
        log.warning(f"Could not apply fetched cover to book {book.id}: {message}")
        return None if isinstance(message, helper.NoCover) else False
    return True


def _cover_digest(book):
    """Tells whether a downloaded cover is the one the book had. None: no cover here."""
    if not book.has_cover:
        return None
    try:
        with open(os.path.join(_library_path(), book.path, "cover.jpg"), "rb") as f:
            return hashlib.sha256(f.read()).digest()
    except OSError:
        return None


def _has_meaningful_authors(book):
    """True if the book already has a real author (not empty / not the Calibre
    'Unknown' placeholder), so smart mode won't overwrite it (NextGen #403)."""
    authors = getattr(book, "authors", None) or []
    return any((getattr(a, "name", "") or "").strip().lower() not in ("", "unknown")
               for a in authors)


def _has_meaningful_title(book):
    """True if the book has a title other than empty or Calibre's 'Unknown'."""
    title = (getattr(book, "title", "") or "").strip().lower()
    return title not in ("", "unknown")


def _has_pubdate(book):
    """True if the book already has a real publication date (not the Calibre
    'undefined' sentinel year 101), so smart mode won't overwrite it (NextGen #403)."""
    pubdate = getattr(book, "pubdate", None)
    return bool(pubdate) and getattr(pubdate, "year", 0) > 101


def _parse_metadata_providers_enabled(raw_value):
    """Lightweight parser for metadata_providers_enabled without importing cwa_functions."""
    try:
        if raw_value is None:
            return {}
        if isinstance(raw_value, bytes):
            raw_value = raw_value.decode('utf-8', errors='ignore')
        if isinstance(raw_value, str):
            s = raw_value.strip()
            if not s:
                return {}
            if s.startswith("'") and s.endswith("'"):
                s = s[1:-1]
            if not s:
                return {}
            data = json.loads(s)
            return data if isinstance(data, dict) else {}
        if isinstance(raw_value, dict):
            return raw_value
        return {}
    except (json.JSONDecodeError, ValueError, TypeError, AttributeError):
        return {}
