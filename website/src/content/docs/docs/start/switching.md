---
title: Switching to CWA
description: Move to CWA 5.0 from Calibre-Web, Calibre-Web NextGen, BookOrbit or Grimmory. What comes along and what to do.
---

How much comes along depends on where you start. Calibre-Web and Calibre-Web NextGen keep their data in the same files as CWA, so you change the image and keep everything. BookOrbit and Grimmory keep theirs in a different kind of database, which CWA reads from a copy: books, people and reading history move into a new CWA.

## From Calibre-Web

1. Stop Calibre-Web.
2. Mount its config folder (or a copy of it) as `/config`, and its books folder as `/calibre-library`.
3. Start CWA. Users, settings, shelves and Kobo tokens come across.

The [changes from 4.x](/docs/start/upgrading/#breaking-changes) don't apply to you, but read [First run](/docs/start/first-run/) for what is new.

## From Calibre-Web NextGen

Calibre-Web NextGen (CWNG) started as a copy of CWA and keeps its data in the same files, so switching means changing the image. CWA takes over CWNG's data the first time it starts. Tested with CWNG 4.1.97.

### Switch

1. Stop CWNG and back up your `/config` folder and your library's `metadata.db`. This is your only way back: once CWA has started, go back by restoring the backup.
2. Change the image in your compose file and leave the folders, ports and variables as they are:

   ```diff
   - image: ghcr.io/new-usemame/calibre-web-nextgen:latest
   + image: crocodilestick/calibre-web-automated:latest
   ```

3. Pull and start it:

   ```sh
   docker compose pull && docker compose up -d
   ```

4. Sign in with the same username and password. The log lists what was taken over, in lines that start with `From NextGen`.

The [changes from 4.x](/docs/start/upgrading/#breaking-changes) apply to you as well, above all if you used linuxserver-style extras.

### What comes along

- Your books, accounts, settings, shelves, read marks, reading places and Kobo connections.
- Highlights and notes from Kobo, KOReader and the web reader, and the web reader's bookmarks. What was already sent to Hardcover isn't sent again.
- App passwords. They become [sync passwords](/docs/devices/koreader/) and keep working in KOReader and OPDS apps. A password that was last used before CWNG 4.1's newer format can't be taken over; make a new one if an app stops signing in.
- Favorites, as a private shelf called **Favorites**.
- Personal ratings and reviews. Reviews stay private: only the writer sees them on the book's page, until they press **Share it**. Ratings without a review count towards the [book's average](/docs/use/ratings/) if the person shared their ratings in CWNG.
- Hidden books, for accounts without a Kobo. In CWA, hiding a book also takes it off the Kobo, so those accounts start with nothing hidden.
- Magic shelves. If a shelf uses a rule that CWA doesn't have, the log names it and the shelf stops syncing to Kobo until you have checked it.

#### Metadata value rules

Your tag rules are under **Metadata manager → Rules** and do the same as before, except that a `*` in a name now stands for any text. Your choice for new values comes along too: **Only tags already in use** is on if you let in only known values, and rules you had switched off stay off until you press **Turn on**. The list of past clean-ups stays behind.

#### My Library

Everyone who had a library of their own in CWNG gets [one in CWA](/docs/security/libraries/) with the same books, and the other adults get one with every book.

An account that could see only its own library becomes a **child's account** in CWA, because every adult here can open every book. It can't edit or delete books. If such a person may see everything, set them to **Adult** under **People** in **Settings → Libraries**.

### What stays behind

CWA doesn't have these, or works differently:

- OAuth sign-in for certain groups only. **Check this before you switch:** in CWA, everyone your identity provider lets into the application can sign in, so set the limit there.
- Rules that add books to someone's library, designed covers, sleep screens, and sending or deleting books on a KOReader device.

### On your devices

- **Kobo:** nothing to change. The first sync takes longer, because CWA goes through every book once.
- **KOReader:** CWNG's plugin still syncs your reading place, but not highlights, collections or the library view. Delete `cwngsync.koplugin` from `koreader/plugins`, then follow [KOReader and Readest](/docs/devices/koreader/).
- **OPDS apps:** nothing to change.

### If something is missing

Search the container log for `NextGen`. If it says the data could not be carried over, CWA tries again at the next start. Ask on [Discord](https://discord.gg/EjgSeek94R) or open an [issue](https://github.com/crocodilestick/Calibre-Web-Automated/issues) with those lines.

## From BookOrbit or Grimmory

CWA brings over your books, accounts with their passwords, shelves, reading places, highlights, ratings and reviews. The old server isn't changed, and both can keep running side by side while you try CWA.

1. [Install CWA](/docs/start/docker/).
2. Follow [Moving from Grimmory or BookOrbit](/docs/start/moving/): you make a copy of the old database, mount the old folders read-only and start the move under **Settings → Import**.

Then connect your devices again:

- **Readest:** keep Readest's Grimmory option and change the address to your CWA address followed by `/grimmory`. See [Sync highlights with Readest](/docs/devices/koreader/#sync-highlights-with-readest).
- **Kobo, KOReader and OPDS apps:** follow [Choose how to sync](/docs/devices/choose/).

If you only want the books, mount their folder at `/cwa-originals` instead and see [Keep the original file where it is](/docs/use/adding-books/#keep-the-original-file-where-it-is).
