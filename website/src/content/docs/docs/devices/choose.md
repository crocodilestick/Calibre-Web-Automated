---
title: Which sync should I use?
description: Pick the right way to get books and reading progress onto each device.
---

Find your device in the table and follow its link. Most people need one route per device.

| Your device or app | Use | What syncs |
| --- | --- | --- |
| Kobo (stock software) | [Kobo sync](/docs/devices/kobo/) | Books, shelves as collections, reading progress, highlights |
| KOReader (on Kobo, Kindle, PocketBook, Android) | [KOReader sync](/docs/devices/koreader/) with a sync password | Reading progress; books via the OPDS catalog or the Send to device shelf; highlights one way to CWA |
| KOReader with the CWA plugin | [The CWA plugin](/docs/devices/koreader/#the-cwa-plugin), paired once by QR code | All of the above, plus highlights both ways on the exact words, queued while offline |
| Readest (phone, tablet, desktop) | [Readest's Grimmory option](/docs/devices/koreader/#sync-highlights-with-readest) | Progress, highlights, notes, bookmarks and read status, both ways |
| Kindle (stock software) | [Send to eReader](/docs/devices/send-to-ereader/) by email | Books only |
| PocketBook, Tolino and other email-capable readers | [Send to eReader](/docs/devices/send-to-ereader/) | Books only |
| Any OPDS reading app (Moon+, Librera, Panels) | The OPDS catalog at `/opds` | Books (browse and download) |
| A browser | [The web reader](/docs/use/reader/) | Reading progress and highlights, shared with every device |

If you're not sure, start with KOReader's built-in sync and add the plugin when you want highlights to go both ways.

## Rules of thumb

- **One progress route per app.** In Readest, use the Grimmory option rather than also its KOReader option, so the two don't compete.
- **Books from CWA sync best.** Progress is matched by the file, so download books from CWA (or sync them) rather than copying them in from elsewhere.
- **A sync password per device.** For KOReader and Readest, make one sync password per device in **Settings → KOReader**. Remove one under **Your devices** and only that device loses access.

## One position, one set of highlights

Every route writes into the same place, so a book read on a Kobo, then in KOReader, then in the browser stays on one reading position and one set of highlights. CWA converts positions between the formats each reader uses, so a place or a highlight lands on the same words everywhere.

## Limits

- **Highlights on a Kobo:** highlights from the web reader, Readest and KOReader with the CWA plugin appear in the Kobo's own reader, except in PDFs and while **Keep the Kobo store working** is on. See [what stays off the Kobo](/docs/devices/kobo/#reading-position-and-highlights).
- **Kobo highlights in KOReader** are read-only there: editing or deleting one in KOReader changes only that device. A delete on the Kobo reaches KOReader.
- **Another edition:** a Kobo highlight whose words don't match the library's EPUB stays in CWA only, and the web reader finds it by searching for its words.
- **KOReader's Nextcloud Notes export** (the no-plugin way) keeps highlights as text without a position, apart from the others.
- **PDFs** sync progress but not highlights through the plugin; highlights sync for EPUB and other reflowable books.
