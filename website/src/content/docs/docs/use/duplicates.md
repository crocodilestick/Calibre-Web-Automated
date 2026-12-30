---
title: Duplicates
description: Find duplicate books after every import, review them, and merge or resolve them automatically.
---

CWA looks for duplicate books after imports, after edits and on a schedule. They are listed in **Settings → Duplicates → Review**, and again in **Settings → Review → Duplicates** beside the other things that wait for you. Admins see the number of groups beside **Duplicates** in the sidebar (or [a dot, or nothing](/docs/use/profile/)), unless **Duplicate notifications** is off.

## Reviewing duplicates

Each group shows the copies side by side. Mark a group **Not a duplicate** to hide it; it stays listed at the top with **Undo**. To clean up, tick groups, or none for all groups except the unsure ones listed under [Resolve automatically](#resolve-automatically). Choose **Which copy to keep**, press **Preview** to see what would be deleted, then **Resolve…** and confirm. The preview also names formats that only the deleted copies have. Removed copies are backed up first.

## What counts as a duplicate

In **Settings → Duplicates → Settings**, under **Detection**:

- **Duplicate detection:** off stops all scans and notices, and nothing is resolved.
- **Match on:** the fields that must all agree before two books count as duplicates. Title and author are the recommended core; you can add series, language, publisher or format. Matching ignores case, accents, punctuation and the spacing of initials, so "J. R. R. Tolkien" and "J.R.R. Tolkien" are one author. Subtitles do count.

These are never treated as copies of each other:

- books with a different number in the same series, such as the volumes of a comic
- an audiobook and an ebook
- books in different languages, while **Language** is on
- books without a title

## Scanning and notifications

Scans run in the background and never block the app.

- **Automatic scans:** the switch for scans after imports and on a schedule. With it off, you start scans yourself.
- **After import:** a scan starts a short while after the last import finishes. Editing a book starts one too. **Manual only** turns these off but keeps the schedule.
- **Wait after the last import:** how long CWA waits for more books before it starts that scan, so a big import causes one scan and not hundreds.
- **Scheduled scans (cron):** a full scan at fixed times, written as minute, hour, day, month, weekday in server time. `0 3 * * *` is every night at 03:00. Leave it blank for none.
- **Duplicate notifications:** shows admins the number of groups beside Duplicates in the sidebar while there are some to look at.

**Scan library** on the Review tab starts a full scan too.

## Resolve automatically

- **Resolve duplicates automatically:** after each scan that finds new duplicates, CWA backs up and deletes the extra copies by the rule below.
- **Which copy to keep:** the rule that picks the copy that stays.

| Option | Keeps |
| --- | --- |
| Keep newest | The most recently added copy |
| Keep oldest | The earliest added copy |
| Merge formats | The newest book, with the others' formats merged in |
| Keep highest quality format | The copy whose format ranks highest in your priority list |
| Keep most metadata | The copy with the most complete details |
| Keep largest file size | The biggest copy |

A copy whose files are missing is never the one kept while another has them.

Deleted copies are backed up to `/config/processed_books/duplicate_resolutions/` first (with Google Drive, they go to the Drive trash instead). Shelves, read status, progress and highlights move to the copy that stays, and so do its libraries and the request that brought it.

CWA leaves these for you to decide:

- groups that anyone marked **Not a duplicate**
- copies where only some have a language, or where the author is unknown, anonymous or “Various”
- copies in different series, such as “Volume 1” of two manga by one author
- a comic and a book that isn't one, such as a novel and its graphic novel
- copies with different ISBNs, which may be different editions
- everything, when title and author aren't both compared
- duplicates that an edit brought to light, until the next full scan

A book that a followed [web story](/docs/use/web-stories/) keeps up to date is always the one kept. **Recently removed**, below the list, shows what was deleted, which copy stayed and the backup folder. **Show more** lists older ones. Admins can press **Restore** to put a copy back as a book of its own, with its files, cover and details. CWA marks the group **Not a duplicate**, so the copy isn't removed again. Shelves, progress and highlights stay with the copy that was kept. Backups stay until you delete them, or for as long as [Delete backups after](/docs/settings/import/#backups) says.

After an import, only groups with a book from that import are resolved. A full scan resolves all others too.

- **Cooldown between resolutions:** the shortest time between two automatic clean-ups, which stops rapid deletions during big imports. `0` turns it off.
- **Format priority:** the ranking used by "Keep highest quality format", here and on the Review tab. The copy with the higher-ranked format is kept.

## Stopping duplicates at import

**Settings → Import → New books** decides what happens when an imported book matches one already in the library: keep both copies, replace the library copy, or keep the library copy and discard the import. You can also skip exact repeat uploads, checked by file hash, and books with the same Hardcover ID under another title.

## Converted formats

Turn on **Rank converted formats as their source** so an EPUB that CWA made from a MOBI ranks as a MOBI. A native EPUB then wins over a converted one. The book page shows converted formats as "EPUB (from MOBI)".
