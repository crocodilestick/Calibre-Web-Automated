---
title: Adding books
description: The ingest folder, uploads, automatic conversion, the Kindle EPUB fixer and backups.
---

Put a book in the ingest folder, or upload it in the browser, and CWA does the rest: it converts the file if needed, repairs it for Send to Kindle, fetches metadata and a cover, writes them into the file and adds the book to your library. A folder of 10,000 EPUBs takes about 2 minutes.

## Ways in

- **The ingest folder** (`/cwa-book-ingest` in Docker). Copy files or whole folders in. Files are **deleted after import**, so never point it at your library. They first wait in the hidden folder `.cwa_imported` until your disk has stored their books, usually for about a minute; after a power cut, CWA imports what was damaged again from there.
- **The originals folder** (`/config/originals`, or a folder you mount at `/cwa-originals`). CWA imports copies and leaves the files [where they are](#keep-the-original-file-where-it-is).
- **Upload** in the web app: drag files onto the upload page.
- **A link to a [web story](/docs/use/web-stories/)**, once an administrator has turned that on.
- **Other apps** that drop files in the ingest folder, such as [Shelfmark](https://github.com/calibrain/shelfmark) or a download client.

CWA takes 45 book formats, every one the bundled Calibre can read: EPUB, MOBI, AZW3 and PDF, CBZ/CBR comics, DOCX, FB2 (also zipped as `.fb2.zip`), DjVu, Markdown, HTML and more, plus the audiobook formats M4B, M4A and MP4. Other audio files (MP3, FLAC, OGG, OPUS, WAV), DOC and CBT are refused at upload, because CWA can't import them. ACSM and KFX need the matching Calibre plugins. Junk that NAS and Mac file copies leave behind (`__MACOSX`, `._` files, Synology `@eaDir`) is skipped.

## Keep the original file where it is

CWA deletes files from the ingest folder after import. To keep a file, put it in the **originals folder** instead: the one you mounted at `/cwa-originals`, or without that mount `/config/originals`, which CWA creates. CWA imports a copy of each new book in it.

To use a folder you already have, mount it at `/cwa-originals`. CWA then uses that one instead:

```yaml
volumes:
  - /path/to/your/books:/cwa-originals:ro
```

1. Add the mount and restart CWA. The `:ro` (read-only) is optional.
2. If the folder already holds books, open **Settings → Libraries → Folders and files** and choose **New books only** or **Import all of them**. Nothing is imported until you do. If those books are in your library already, choose new books only.
3. From then on, CWA imports from this folder instead of `/config/originals`.

Either way, CWA checks the folder every minute and imports a copy of each new book. It never moves, renames, edits or deletes a file there. It never changes the owner of files in a mounted folder. Files in `/config/originals` follow the owner of `/config`.

CWA remembers every file it has seen:

- A book you delete from the library doesn't come back.
- A file you move or rename isn't imported again.
- A file whose content changes is listed as changed and left alone. **Import again** brings the new version in.

Subfolders are kept, so a folder named after a library or a user [works here too](#add-books-straight-to-a-library). Hidden files and folders are skipped. The import and conversion backups are skipped too, since you still have the original. The library holds its own copy, so each book takes up disk space twice, unless [they can share it](#save-disk-space). A mounted folder has to be separate from the library, ingest and config folders. To stop importing from it, choose **Pause** in **Settings → Libraries → Folders and files**.

### Save disk space

**On Btrfs, XFS and ZFS** CWA does this by itself when the originals folder and the library are on the same file system. On ZFS that means the same dataset, version 2.2 or newer, and block cloning turned on (`zfs_bclone_enabled`, which 2.2 leaves off). The library's copy becomes a clone (a reflink): two separate files that share their space for as long as neither changes. You can change either one without touching the other, and a read-only mount is fine.

This only helps for books CWA stores exactly as they came. A book that is converted on import, or that the Kindle EPUB fixer changes, takes up its own space.

**On other disks, such as ext4, and on NFS and Samba shares** turn on **Settings → Libraries → Folders and files → Hard link PDFs, comics and audiobooks**. The library's copy then becomes a hard link: one file that is in both folders. Books you imported earlier are linked too. Comics are converted to EPUB by default, and then there is nothing to link: put CBZ and CBR under **Never convert** in **Settings → Import** to keep them. EPUB, AZW3 and other formats CWA writes into always stay copies.

Hard links only work inside one mount, so mount the folder above both:

```yaml
environment:
  - CWA_ORIGINALS_DIR=/books/originals
  - CWA_LIBRARY_DIR=/books/library
volumes:
  - /path/to/books:/books
```

If hard links can't be made, the setting says why and CWA keeps copying. What to know before you turn it on:

- **A change reaches both.** CWA never writes into these files, and separates them first when you replace a book's file in CWA. Desktop Calibre doesn't: **Embed metadata**, or replacing the file there, changes your original as well.
- **Deleting is safe.** A book you delete in CWA stays in the originals folder, and the other way round.
- **They share an owner.** If CWA [sets the owner of the library](/docs/reference/environment/), the original gets the same one.
- **Turning it off** stops new links. Books that are linked stay linked.

### With a download client

Let the client save into the originals folder and it keeps its files, under their own names.

1. Mount the client's folder for finished books at `/cwa-originals`.
2. Keep unfinished downloads in a folder outside it, so CWA never picks up half a book. Most clients have a setting for that.
3. To send downloads to one library, save them in its folder, for example `Kids/` inside the originals folder. If your client has categories, give a category that folder.

### Or hardlink into the ingest folder

A **hardlink** in the ingest folder also leaves the original in place. CWA removes only its own link, and works on a copy when it converts or repairs a book.

1. Both folders must be on the **same filesystem**, and the other app must see both through **one** volume mount (for example `/data/downloads` and `/data/cwa-ingest` under one `/data` mount). A hardlink can't cross filesystems or mounts.
2. Most download clients can run a command when a download finishes. Point it at something like:

   ```sh
   find "<finished folder>" -type f \( -iname '*.epub' -o -iname '*.azw3' -o -iname '*.mobi' -o -iname '*.pdf' \) -exec ln {} /data/cwa-ingest/ \;
   ```

   Replace `<finished folder>` with your client's placeholder for the finished download's path, and add the formats you want. If the two folders are on different disks, use `cp` instead of `ln`: it costs disk space but works.
3. After import, CWA deletes its link and the original stays put.

A hardlink shares its owner and permissions with the original. When CWA fixes volume ownership (on first start, after a PUID/PGID change, or on every boot with `CWA_FIX_OWNERSHIP=always`), it also changes the owner of the original. Set `CWA_FIX_OWNERSHIP=never` if the other app must keep owning its files.

## What happens on import

All of these are set in **Settings → Import**.

| Step | What it does | Setting |
| --- | --- | --- |
| Conversion | Converts new books to your chosen format (EPUB, KEPUB, MOBI, AZW3 or PDF). PDFs stay PDFs on a new install; anyone who may edit books can convert one from its page. You choose which formats to keep as they are and which to ignore. | Conversion |
| Kindle EPUB fixer | Repairs the problems that make Send to Kindle reject a book: encoding, broken links, missing language, missing chapter files. | Kindle EPUB fixer |
| Metadata | Fetches title, authors, description, tags and cover from your chosen providers. | Settings → Metadata → Fetch for new books |
| Duplicates | Checks the new book against the library and flags or merges duplicates. | Settings → Duplicates |
| Backups | Keeps a copy of each original file CWA changes, zipped nightly. | Backups |

## Add books straight to a library

With [libraries](/docs/security/libraries/) in use, there are two ways to say where a new book goes:

- **Upload:** tick one or more libraries under **Add to**. Your own is ticked to begin with, and CWA remembers your last choice.
- **Folder:** drop files into the library's folder inside the ingest folder. A shared library's folder has its name, a person's has their username. CWA creates them and keeps them when they're empty.

Only the first folder below the ingest folder counts, and capital letters don't matter. Neither do spaces, underscores, hyphens and dots, so `Young_Readers/` works for the library Young Readers. Per-download folders are safe:

| File in the ingest folder | Where the book goes |
| --- | --- |
| `Kids/book.epub` | The Kids library |
| `Kids/Some download/book.epub` | The Kids library |
| `alice/book.epub` | Alice's library |
| `book.epub` | Every adult's library |
| `Some download/book.epub` | Every adult's library |

The last two are loose files. Turn off **Loose files go into every adult's library** in **Settings → Libraries** and they land in no library until someone adds them.

The same folder names work in the [originals folder](#keep-the-original-file-where-it-is), which keeps your files. If you mounted the originals folder read-only, create them yourself.

If the exact same file arrives again, for another library, no second copy is made: the book you have joins that library. A different file of the same book follows **When an imported book is already in the library** in **Settings → Import**; if that leaves you with two, merging them under [Duplicates](/docs/use/duplicates/) keeps the result in every library either was in. A shared library can't share its name with an account, because both would use the same folder.

The page of each book says who added it.

## Bring in another Calibre library

**Another Calibre library**, under **Settings → Libraries**, copies the books of a second Calibre library into yours. They keep their metadata, covers, custom columns, tags and the date they were added, so they may not be at the top when you sort by date added. The other library is only read and stays as it is.

1. In Docker, mount the other library into the container. Read-only is fine:

   ```yaml
   volumes:
     - /path/to/other-library:/other-library:ro
   ```

2. Close desktop Calibre if it has that library open.
3. Enter the folder and choose **Look inside**. Nothing is copied yet: you see how many books there are, how many you seem to have, and whether they fit on the disk.
4. Choose where the books go.
5. Start it. You can leave the page; imports and edits go on in between.

- **Folder of the other library** is the one that holds `metadata.db`.
- **Add to** picks the libraries the books go into. To keep them apart from the rest, make a [shared library](/docs/security/libraries/#shared-libraries) for them first.
- **Keep both when CWA has the book already** adds a second book when the author and title match one of yours. With it off, your book stays as it is and only gets the formats it lacks.
- **Create missing custom columns** adds the other library's custom columns to yours. They show up after a restart. With it off, their values stay behind.

If you stop it, or the server restarts, start it again with the same folder: books that are already in aren't copied twice.

Reading progress, shelves and accounts of another CWA or Calibre-Web don't come along, because they aren't part of a Calibre library. Libraries on Google Drive aren't supported.

## Edits are written into the files

When you change a cover or metadata in CWA, it's embedded in the EPUB and AZW3 files too. The title and cover you chose follow the book onto every device and into desktop Calibre.

## Converting the whole library

**Settings → Tasks → Convert library → Run now** converts every existing book to the target format set in **Settings → Import → Conversion**, skipping formats under **Never convert**, with progress and a Cancel button. It keeps originals for the formats you chose to keep, and reports any book it couldn't convert. The same tab runs the **EPUB fixer** across the whole library.

## When a book doesn't appear

- The **Upload** page lists your uploads of the last day and what became of each: queued, importing, in your library, or failed and why.
- Check **Tasks** in the sidebar (uploads) and **Settings → Logs** (CWA runs) for the import and any error.
- On a network share, file events may not arrive. Set `NETWORK_SHARE_MODE=true` (see [Network shares](/docs/reference/network-shares/)).
- It may be in another library. Choose **All books** in the library menu, or see [When a book isn't where you expect it](/docs/security/libraries/#when-a-book-isnt-where-you-expect-it).
- **Settings → Review** lists new books that wait for approval, and under **Kids** what children uploaded.
- Duplicate checks may have held the book back: look in **Settings → Duplicates**.
