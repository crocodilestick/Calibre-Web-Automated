# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Access to the calibre library that stays correct under concurrency.

writer: the one way to change metadata.db and the book files. Standard library only, so
the background worker can import it without loading Flask.
"""
