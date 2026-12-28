---
title: Moving from Grimmory or BookOrbit
description: Bring your books, people, shelves and reading progress from Grimmory or BookOrbit into CWA. Your old server stays as it is.
---

CWA reads a copy of your old server's database and copies the books it lists. Nothing on the old server is changed, so you can keep it running until you are happy with the result.

## What comes over

| | |
| --- | --- |
| Books | The files, byte for byte, with the title, authors, series, tags, description and cover you see in the old app. CWA doesn't convert or repair them |
| People | Accounts with their role, email and eReader address. **Old passwords keep working** |
| Libraries | Each becomes a [shared library](/docs/security/libraries/) when there are several, or when someone could see only some of them |
| Shelves | With their order, plus magic shelves (smart scopes in BookOrbit) whose rules CWA has too. One with a rule CWA lacks stays behind, and the page names the rule |
| Moods and age ratings | As tags, such as `Dark`, `Teen` or `16+`. What a person wasn't allowed to see there stays hidden for them here, by those tags. One exception: if a book had to pass several lists of allowed tags, only the first list comes over, so check that person's tags under **Settings → Users** |
| Reading | Finished books with their dates, and the place in each book being read |
| Highlights | In EPUBs, with colours and notes |
| Ratings and reviews | Personal stars, and notes on a book as the text of a [review](/docs/use/ratings/). They were private and stay so: only the writer sees them, until they press **Share it** |
| Reading time | Each reading session with its day, hour and book, and the yearly goal from BookOrbit unless you have set one in CWA. Both show up in [My reading](/docs/use/reading/) |
| Bookmarks | In EPUBs. Reading apps that sync with CWA get them, such as [Readest](/docs/devices/koreader/#sync-highlights-with-readest); the web reader doesn't list them |
| KOReader | The password each device used, if it can be read from the database |

Before anything is moved, CWA shows what it found. **What stays behind, and why** lists the rest with a reason for each, such as PDF highlights or BookOrbit's journal entries. The report at the end has the same list. Nothing is deleted on the old server.

A moved magic shelf can differ by a book or two: CWA counts pages itself, and "in the last 30 days" means whole days. One that was public and asks about reading or ratings comes over for its owner only, because in CWA it would show everyone what the owner read.

## 1. Copy the database

Run this on the machine where the old server runs. The first name after `exec` is the database's container; `docker ps` shows what yours is called if you changed it.

**Grimmory:**

```sh
docker exec mariadb sh -c 'mariadb-dump -u"${MYSQL_USER:-$MARIADB_USER}" -p"${MYSQL_PASSWORD:-$MARIADB_PASSWORD}" "${MYSQL_DATABASE:-$MARIADB_DATABASE}"' > grimmory.sql
```

**BookOrbit:**

```sh
docker exec bookorbit-db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > bookorbit.sql
```

:::caution
The file holds everyone's email address and password hash. Delete it once you are done. CWA deletes its own copy as soon as it has read it.
:::

In Windows PowerShell, `>` changes accented letters. Use Command Prompt or WSL.

## 2. Let CWA see the files

Mount the old server's book folders and its data folder (which holds the covers) below `/cwa-move` in CWA's container. The `:ro` makes them read-only:

```yaml
    volumes:
      # ...the ones you have
      - /path/to/grimmory/books:/cwa-move/books:ro
      - /path/to/grimmory/data:/cwa-move/data:ro
```

For BookOrbit, mount its book folder (`BOOKS_HOST_PATH`, `./books` unless you changed it) in the same way, and `./data/app` as `/cwa-move/data`.

If the old server had more than one book folder, add a line for each, named as it was there: a folder it knew as `/comics` goes to `/cwa-move/comics`. The user in `PUID`/`PGID` needs to be allowed to read them.

Then restart CWA with `docker compose up -d`. Without Docker, skip this step and enter the folder that holds the books in step 3.

## 3. Move

1. Open **Settings → Import** and go to **Move from another book server**.
2. Select **Add database copy** and pick the file from step 1.
3. Select **Check the files**. CWA says how many books it found, which are missing, and how much space they need.
4. For each person, choose **New account**, an account you have already, or **Leave out**.
5. Select **Start the move**. You can leave the page.

People who could see only some libraries become [child accounts](/docs/security/libraries/) limited to those, because an adult in CWA can open every book. That is only the starting choice: pick **Adult** or **Child** beside each person before you start, and change it later in **Settings → Libraries**, under **People**. A child you add from someone who saw everything gets all the moved libraries; take away the ones they shouldn't see there.

When it's done, the same card shows what came over and what didn't.

## Afterwards

- **KOReader and Kobo** still sync with the old server. A person whose Kobo got the books of some shelves only keeps it that way. Switch on KOReader sync in **Settings → KOReader** if you use it, then set each device up again: [KOReader](/docs/devices/koreader/), [Kobo](/docs/devices/kobo/).
- **Books added to the old server since:** make a new copy of the database and move again. Books, people and shelves that are here already stay as they are, and only the new ones are added.
- Take the `/cwa-move` lines out of your compose file.

## Good to know

- CWA keeps one file per format for each book. Of an audiobook made of many MP3 files, only the first track comes over; the report names those books.
- If a proxy in front of CWA limits uploads, compress the copy first (`gzip grimmory.sql`): CWA reads `.gz` too.
- The move needs room for a second copy of your books.
- If CWA restarts in the middle, open the card and select **Carry on**.
- Tried with Grimmory 2.3.0, 3.0.0 and 3.7.0, and with BookOrbit 2.0.1 and its version of December 2026. Other versions, and BookLore, may miss something the move needs; CWA then says so and changes nothing.
