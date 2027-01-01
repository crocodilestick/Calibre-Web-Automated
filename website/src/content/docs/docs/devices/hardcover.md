---
title: Hardcover
description: Use Hardcover for metadata, and sync reading progress and highlights to your Hardcover account.
---

[Hardcover](https://hardcover.app) is a book-tracking site. CWA uses it two ways: as a metadata source, and to send your reading progress, finished books and highlights to your Hardcover account.

## As a metadata source (admin)

1. Get an API token from **hardcover.app → Settings → API**.
2. In **Settings → Metadata → Providers**, press the wrench beside Hardcover, paste the token without "Bearer", and press **Test connection**, then save. (Setting `HARDCOVER_TOKEN` in your compose file works too.)
3. Make sure Hardcover is switched on in the provider list.

The token saved there is used for everyone's searches, automatic metadata fetching and the Hardcover ID lookup. A user's own token from their profile takes its place for their own searches, and is the only one used to sync reading progress and highlights. If a search finds nothing, **Test connection** shows why, for example a 401 for a rejected token.

## Hardcover auto-fetch

CWA can look up each book's Hardcover ID in the background, so progress can be matched. Set it up in **Settings → Hardcover**: press **Run auto-fetch** to start now, or let it run by itself. **Stop** ends a run after the current book.

### Auto-fetch schedule

- **Scheduled auto-fetch:** looks up books without an ID at the times below. Changes apply at once.
- **Run schedule:** how often it runs, and when.
- **Minimum confidence:** how sure a match on title and author must be before it is applied by itself. Lower finds more, higher makes fewer mistakes. Anything below the line waits for your review. Default 0.85.

### How books are matched

A book is looked up by its ISBN first, then by title, then by title and author. When Hardcover has the same title by the same author, the ID is saved and listed under **Applied automatically**, where **Undo** takes it off again. Uncertain matches wait in **Matches to review**, there and on the **Hardcover** tab of the [Review page](/docs/use/review/): press **Accept** on the right book, or **None of these**. A match you undo or reject isn't proposed again. Books that aren't found are searched for again after 30 days, or on the next run once you change their title, author or ISBN.

ISBNs and exact titles are looked up a hundred at a time. The books that leaves are searched for one by one, about 50 a minute: Hardcover allows 60 requests a minute and 5,000 a day. When the day's requests are nearly used up, the run stops and says so; run it again the next day for the rest.

## Syncing your reading (each user)

An admin turns these on in **Settings → Hardcover → From Kobo to Hardcover**:

- **Send reading progress:** reading progress from Kobo, KOReader, Readest and the CWA web reader shows up on their Hardcover profile.
- **Send highlights and notes:** highlights made on a Kobo are added to the book on Hardcover.

For Kobo devices, both need [Kobo sync](/docs/devices/kobo/). You do not need a Kobo to send progress from other supported readers. Then:

1. Copy your API key from **hardcover.app → Settings → API**.
2. In CWA, open your profile, find **Hardcover**, paste it and press **Save token**.

From then on, reading progress from supported readers is sent to Hardcover. The first progress update on a book starts a read on Hardcover, and finishing marks it read. Highlights made on a Kobo are sent as annotations.

**API token** in your profile is that key. It is never shown again after saving. Remove it from your profile to stop syncing.
