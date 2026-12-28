# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import abc
import dataclasses
import os
import re
from typing import Dict, Generator, List, Optional, Union

from cps import constants

# The interface a metadata provider is written against (the Metadata class and
# MetaRecord). Community providers declare it in their index entry; bump it only on a
# change that breaks existing providers.
METADATA_API_VERSION = 1

@dataclasses.dataclass
class MetaSourceInfo:
    id: str
    description: str
    link: str


@dataclasses.dataclass
class MetaRecord:
    id: Union[str, int]
    title: str
    authors: List[str]
    url: str
    source: MetaSourceInfo
    cover: str = os.path.join(constants.STATIC_DIR, 'generic_cover.svg')
    description: Optional[str] = ""
    series: Optional[str] = None
    series_index: Optional[Union[int, float]] = 0
    identifiers: Dict[str, Union[str, int]] = dataclasses.field(default_factory=dict)
    publisher: Optional[str] = None
    publishedDate: Optional[str] = None
    rating: Optional[int] = 0
    languages: Optional[List[str]] = dataclasses.field(default_factory=list)
    tags: Optional[List[str]] = dataclasses.field(default_factory=list)
    format: Optional[str] = None
    confidence_score: Optional[float] = None
    match_reason: Optional[str] = ""
    other_titles: Optional[List[str]] = dataclasses.field(default_factory=list)  # translations, spellings
    readers: int = 0  # how many people have the book there, to tell it from a near-empty duplicate


class Metadata:
    __name__ = "Generic"
    __id__ = "generic"
    # Settings shown behind the wrench next to the provider in Settings > Metadata
    # (see cps/services/provider_settings.py for the field format), plus a line of
    # text and a link shown above them.
    settings_fields: List[dict] = []
    settings_help: str = ""
    settings_link: str = ""
    # The fields this provider can ever supply, as in cps/metadata_match.FIELDS. Automatic
    # fetching skips it when the book lacks none of them. "identifiers" stands for an ISBN
    # here. None means any field.
    provides: Optional[frozenset] = None

    def __init__(self):
        self.active = True

    def set_status(self, state):
        self.active = state

    def setting(self, key: str):
        """The value saved for one of settings_fields (or its default)."""
        from cps.services import provider_settings
        return provider_settings.value(self, key)

    @abc.abstractmethod
    def search(
        self, query: str, generic_cover: str = "", locale: str = "en"
    ) -> Optional[List[MetaRecord]]:
        pass

    @staticmethod
    def get_title_tokens(
        title: str, strip_joiners: bool = True
    ) -> Generator[str, None, None]:
        """
        Taken from calibre source code
        It's a simplified (cut out what is unnecessary) version of
        https://github.com/kovidgoyal/calibre/blob/99d85b97918625d172227c8ffb7e0c71794966c0/
        src/calibre/ebooks/metadata/sources/base.py#L363-L367
        (src/calibre/ebooks/metadata/sources/base.py - lines 363-398)
        """
        title_patterns = [
            (re.compile(pat, re.IGNORECASE), repl)
            for pat, repl in [
                # Remove things like: (2010) (Omnibus) etc.
                (
                    r"(?i)[({\[](\d{4}|omnibus|anthology|hardcover|"
                    r"audiobook|audio\scd|paperback|turtleback|"
                    r"mass\s*market|edition|ed\.)[\])}]",
                    "",
                ),
                # Remove any strings that contain the substring edition inside
                # parentheses
                (r"(?i)[({\[].*?(edition|ed.).*?[\]})]", ""),
                # Remove commas used a separators in numbers
                (r"(\d+),(\d+)", r"\1\2"),
                # Remove hyphens only if they have whitespace before them
                (r"(\s-)", " "),
                # Replace other special chars with a space
                (r"""[:,;!@$%^&*(){}.`~"\s\[\]/]《》「」“”""", " "),
            ]
        ]

        for pat, repl in title_patterns:
            title = pat.sub(repl, title)

        tokens = title.split()
        for token in tokens:
            token = token.strip().strip('"').strip("'")
            if token and (
                not strip_joiners or token.lower() not in ("a", "and", "the", "&")
            ):
                yield token
