---
title: "View defaults"
description: "Settings → View defaults: how the library looks for everyone, defaults for new accounts, and interface notices."
---

## Library view

How the library looks for everyone.

| Setting | What it does |
|---|---|
| Site title | The name of the catalog in OPDS reading apps |
| Books per OPDS page | How many books a page of an [OPDS](/docs/devices/opds/) feed holds. Reading apps load the next page themselves |
| Read status column | A Calibre yes/no column to store read status in, or None to use CWA's own |
| Restriction column | A custom column used for per-user [restrictions](/docs/security/users/) |
| Subtitle column | A text column shown under the title on the book page |
| Custom columns to hide (regex) | Calibre columns whose name matches this pattern never show |
| Title sort regex | Which words at the start of a title ("The", "A") are ignored when sorting |

## New user defaults

Applied when an account is created, however it's created. Changing these doesn't touch existing accounts.

- **Interface language:** the language new accounts start in. Everyone can change their own in their profile.
- **Show books in:** all books, or only those in one language.
- **Permissions**, **Sidebar** and **Restrictions:** what new accounts may do, see in the sidebar, and which tags they are kept to or kept from. See [Users and permissions](/docs/security/users/).

## Interface

Notices in the web app, for everyone.

- **Translation help notices:** ask people reading CWA in another language to help correct its translation on [Weblate](/docs/contribute/translate/).
