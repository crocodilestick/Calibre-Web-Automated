---
title: "Metadata settings"
description: "Settings → Metadata: fetching for new books, providers and their order, and writing metadata into files."
---

For fetching and editing by hand, see [Metadata](/docs/use/metadata/) and [Editing books](/docs/use/editing/).

## Book files

Keeps the metadata inside each book file in step with the library.

- **Write metadata and covers into book files:** edits made in CWA are written into the EPUB or AZW3 file itself, so e-readers and desktop Calibre see them too. Other formats are left as they are.
- **Add metadata when a book leaves CWA:** downloads, conversions and emailed books carry the library's current details, except PDFs. The file in the library isn't touched.

## Fetch for new books

CWA looks up the details of each new book by itself.

| Setting | What it does |
|---|---|
| Fetch metadata for new books | Look up title, authors, description, cover and more when a book is imported. It runs in the background, so the book is in the library first and the details follow |
| When a book already has metadata | What wins when the file came with details of its own: **Fill gaps** or **Replace what's there** |
| Fill gaps | Keep what the file came with, and add only what is missing, plus tags. The default on new installs |
| Replace what's there | The first match overwrites the book's details; the providers below it fill in the rest |
| Skip books whose description contains | Under **Skip some books…**. Put this text (for example `[no-metadata-fetch]`) in a hand-curated book's description and automatic fetching leaves it alone. Blank turns it off |
| Fields to fetch | Automatic fetching never touches a field that is switched off: title, authors, description, publisher, tags, series, rating, published date, identifiers, cover |

How a match is judged: the title and an author must agree, or the ISBN. A result that only adds a subtitle counts when a second provider names the same book. Summaries, boxed sets, other volumes and editions in another language are never used. When nothing fits, the book is left as it is.

## Books already in your library

These are on the **Repair** sub-tab.

### Books with the wrong metadata

A wrong match can leave a book with another book's title, author or series. Automatic fetching before 5.0 did this often. On **Settings > Metadata > Repair**, press **Check your library**. Nothing changes yet: CWA compares each book with its own EPUB or KEPUB file and lists the ones that differ (**Different title**, **Different author**, **Matched to another book**), with what would change. If the file was overwritten too, the folder name (**Filed under another author**) or the backup kept at import (**Imported with another author**) can still show the original author.

Tick the books, or **Select all**, and press **Repair**. The file's values go back on the books; tags and ratings stay as they are. With **Then look up what's missing** on, the details the file lacks, such as the series, are fetched afterwards. Each book is shown with its current cover: if that one belongs to another book too, tick **Get a new cover**. It is replaced when a provider has a sure match with a cover, and Undo brings the old one back. A repair can be undone on each book's page.

If a listed book is right, for example because you corrected it yourself, press **It's correct, keep it**. It stays off the list until its title or authors change. **List them again** brings all such books back. Books in other formats, or kept in Google Drive, are not checked.

### Books with missing details

**Fetch for N books** looks up the books missing a cover, description, author, publisher, date or tags. It only fills gaps, whatever the setting for new books, and works with that setting off. It runs in the background: you can leave the page, and **Stop** ends it. New imports go first. Books looked up without luck are left alone for 30 days.

## Providers

The websites CWA asks for book details, best first.

- **Provider order and switches:** automatic fetching asks the top provider first, and the ones below for what is still missing. Drag by the dots or use the arrows to reorder; on a phone, tap the dots to show the arrows. A provider switched off here is off for everyone, on the edit page too.
- **Provider settings:** providers that take a key or options have a wrench beside their switch. A **Needs setup** pill means the provider can't search until you fill it in (Hardcover's API token); **No key** means it works without one, with limits (ComicVine's shared key). In the settings window, **Test connection** runs one real search with the values typed, saved or not, and explains a failure such as a rejected token. Saved passwords are never shown again ("Saved, type to replace"); **Remove** clears one when you save.
- **Cover file size limit:** the largest cover downloaded from a provider or URL.
- **Amazon stores:** every Amazon store you add is a provider of its own (Amazon.com, Amazon.co.uk, Amazon.de…), ordered and switched like the others. Pick a store and press **Add as provider**; **×** removes one. Available: .com, .co.uk, .ca, .com.au, .in, .de, .fr, .it, .es, .nl, .com.br and .com.mx. For Japan, install AmazonJp from Community providers.
- **Kobo stores:** the **Kobo** provider picks a country store by the book's language, or your interface language for English books. Add a store here to search it every time, as a provider of its own (Kobo Brazil, Kobo Canada…). To use only the stores you added, switch **Kobo** off in the list.
- **Community providers:** extra sources made by other CWA users, for a country or language. Install with one click; no restart needed. Admins also reach this from **+ Add or remove sources** in the Fetch metadata window. See [Metadata providers](/docs/contribute/providers/) to write one.

## Goodreads

- **Show author details from Goodreads:** adds a biography and other books to author pages.
- **Goodreads API key:** needed for it, and only keys from before December 2020 work. Goodreads gives out no new ones.
