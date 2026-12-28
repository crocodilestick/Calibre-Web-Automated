---
title: "Folders and files"
description: "Settings → Libraries → Folders and files: where the Calibre library lives, the originals folder, how files are named, and Google Drive."
---

These settings are under **Folders and files** on the **Libraries** tab. To split your books into several libraries, see [Libraries](/docs/security/libraries/).

## Library folder

- **Calibre library** is the folder holding `metadata.db`. **Browse** picks it on the server.
- **Keep book files somewhere else** leaves `metadata.db` there and puts the books in another folder, for example on a network share.
- **Book files folder** is that other folder.

Saving reconnects the database.

## Originals folder

Books you put here are imported as copies, and the files stay exactly as they are. The section shows which folder is in use and what became of each file, with **Pause** and **Import again**. See [Keep the original file where it is](/docs/use/adding-books/#keep-the-original-file-where-it-is).

- **Hard link PDFs, comics and audiobooks** stores these once instead of twice: the library's file and the original become the same file. Off by default. Read [what to know first](/docs/use/adding-books/#save-disk-space).

## File names

**Use plain English letters** writes accents and other scripts as plain letters in the folders and files of new books: "Émile Zola" becomes "Emile Zola" on disk. Titles and authors in CWA stay as they are.

## Google Drive

Keeps the Calibre library on Google Drive. Needs a `client_secrets.json` for a web application in the config folder, then **Authentication**, a Drive folder and **Save folder**. **Watch metadata.db** picks up changes made elsewhere. Shown as unavailable when Google Drive support isn't installed.
