---
title: Editing books
description: Edit one book, many books at once, or step through a selection one by one.
---

Anyone with the Edit permission can change a book's details and cover. Changes are saved to the library and written into the EPUB and AZW3 files.

## One book

On the book's page, choose **Edit book**. Change the title and title sort, authors and author sort, series and number, tags, publisher, language, rating, description, identifiers and custom columns, or upload a new cover. **Fetch metadata** fills fields from online sources: see [Metadata](/docs/use/metadata/).

Authors, series, tags, publisher and languages suggest what your library already has as you type, with the number of books. Pick one, or type a new one and press Enter. Languages can be found by name or by code, such as `eng`.

Nothing is saved until you press **Save changes**. Each changed field shows its old value with an **Undo** link, and a new cover, uploaded or picked with **Apply selected** in Fetch metadata, waits as a **Preview** on the cover. **Preview effect** under the cover picks how a waiting cover is shown: Scrying light, Wane, Mist, Mist and wane, Echo, or Off. Your choice is saved for your account.

**Generate cover** makes a plain cloth cover with the title and author, the same one the web app shows for a book without a cover. A book left without a cover gets that cloth cover on Kobo, in OPDS apps and in emailed EPUBs too. **Generate cover** starts in the book's own colour; the dots below the preview change it to one of ten. **Use this cover** saves it as the book's cover.

## Many books at once

Select books in the library (click checkboxes, or shift-click a range). A bar appears with **Shelf**, **Edit** and **More**.

![Bulk edit for six books](../../../../assets/screens/bulk-edit.webp)

**Edit** changes them all at once:

- add or remove tags
- set a series and number the books either in the order you picked them (from a first number) or from the number in each title
- set authors, publisher, languages, rating or published date

**More** holds **Download as zip**, **Convert…** (to EPUB, KEPUB, AZW3, MOBI, PDF, DOCX, RTF, FB2, TXT, HTMLZ, LIT or LRF), **Resend to Kobo** (send them again at the next Kobo sync, for example after one timed out) and **Merge into one book…**, which keeps one book, copies in the formats it lacks from the others, and deletes the others after you confirm.

## One by one

**Edit → Edit one by one** opens each selected book's edit page in turn. A bar at the top steps through them: **Back**, **Skip** (leave this book as it is), save and open the next one (Ctrl+Enter), and **End queue** (books not reached stay as they are). It's the quickest way to fix a batch of imports that each need something different.

## The book table

**Book table** in the sidebar shows the library as a spreadsheet. Click a cell to edit it in place, sort by any column, and show or hide columns, including custom columns. Bulk edits from the table add tags to the ones a book has rather than replacing them. Cells and bulk edits suggest what your library already has, like the edit page.

## Tidying names across the library

To rename or merge tags, series, publishers or languages everywhere at once, use the metadata manager: see [Metadata](/docs/use/metadata/#tidying-a-whole-library).
