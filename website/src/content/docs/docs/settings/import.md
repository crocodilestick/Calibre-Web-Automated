---
title: "Import"
description: "Settings → Import: what happens to new books, conversion, the Kindle EPUB fixer, backups and leftover uploads."
---

These settings apply to every book dropped into the ingest folder or uploaded. The tab has three parts: **New books**, **Conversion** and **Backups**. Plugins that act on imports are under [Integrations](/docs/settings/integrations/#calibre-plugins). For the how-to, see [Adding books](/docs/use/adding-books/); for the folders themselves, [Folders and files](/docs/settings/folders/).

## New books

What happens to each book as it comes in.

| Setting | What it does |
|---|---|
| Hold new books for review | Hides new books from everyone until an admin approves them. Off by default. See [Reviewing new books](/docs/use/review/) |
| When an imported book is already in the library | **Keep both copies** (default), **Replace the library copy**, or **Keep the library copy** and discard the import |
| Skip books with the same Hardcover ID | Also recognises a book under another title. An EPUB or KEPUB whose `hardcover-id`, language and format a book in the library already has goes to `processed_books/duplicates` instead of being added. It needs **Keep the library copy**. A file without a language is always added. Off by default |
| Skip exact repeat uploads | Remembers each imported file by its SHA-256. The same file arriving again goes to `processed_books/duplicates` instead of becoming another book, even with no metadata to match on |
| Ignored formats | Files in these formats are left out of the library |
| Processing timeout | Longest one book may take. Files that time out go to the failed backup folder |

## Uploads

Adding books from the browser.

- **Allow uploads:** for people whose account has the upload permission.
- **Formats people can upload:** with none picked, any file is accepted.
- **Check that files are what they claim:** refuses a file whose contents aren't one of the allowed formats.

## Move from another book server

Brings books, people, shelves, reading places, highlights, ratings and reviews over from Grimmory or BookOrbit, using a copy of its database. The old server isn't changed. Follow [Moving from Grimmory or BookOrbit](/docs/start/moving/).

- **You are moving from:** the app you used until now. It changes the command shown for copying its database.
- **Folder with the old server's files:** where its book and data folders are mounted in CWA's container, normally `/cwa-move`.

## Conversion

Turns new books into the format you read, using Calibre.

| Setting | What it does |
|---|---|
| Auto-convert | Convert every new book to the target format |
| Target format | EPUB, KEPUB, MOBI, AZW3 or PDF. Writing metadata into files only works for EPUB and AZW3 |
| Never convert | Formats imported as they are. A new install starts with PDF ticked, because PDFs often lose their layout as EPUBs; updating CWA keeps your own choice |
| Keep the original as well | Formats kept next to the converted copy |

To convert books already in the library, use **Convert library** in [Tasks](/docs/settings/tasks/).

## Kindle EPUB fixer

Checks and repairs every EPUB CWA processes, so Amazon's Send to Kindle accepts it: encoding, language, broken links and the files Kindle rejects with E999. Adapted from kindle-epub-fix by innocenat. Run it across the existing library from [Tasks](/docs/settings/tasks/).

## Conversion tools

Shows which Calibre, Kepubify and unrar CWA found, with their versions. CWA looks on the `PATH` and in the usual install places every time it needs a tool, so the Docker image just works, and on a pip install Calibre is picked up as soon as the **Calibre** card on Settings › Server has downloaded it (about 200 MB). The one setting is **Extra Calibre options**: `ebook-convert` arguments added to every conversion.

Tools somewhere unusual can be pointed at with the environment variables `CWA_CALIBRE_DIR` (the folder holding `calibredb` and `ebook-convert`), `CWA_KEPUBIFY_PATH` and `CWA_UNRAR_PATH`.

## Backups

Copies kept under `/config/processed_books`:

- **Back up imports** → `processed_books/imported`
- **Back up conversion originals** → `processed_books/converted`
- **Back up EPUB fixer originals** → `processed_books/fixed_originals`
- **Zip each day's backups:** just before midnight, zips the day's imported, converted and failed files
- **Delete backups after:** a number of days, checked just before midnight. `0`, the default, keeps them for good. It covers the folders above and copies removed as [duplicates](/docs/use/duplicates/). `processed_books/failed` and `processed_books/duplicates` are never emptied, because they may hold the only copy of a file.

## Unfinished uploads

Removes temporary upload files (`.uploading`, `.part`) left in the ingest folder by an interrupted copy. 

- **Remove after:** how old a leftover must be before it is deleted.
- **Check every:** how often CWA looks for them. `0` turns the cleanup off.
