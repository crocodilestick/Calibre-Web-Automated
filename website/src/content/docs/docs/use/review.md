---
title: Reviewing new books
description: "Check the metadata of newly added books on the Review page, and optionally keep new books hidden until an admin approves them."
---

**Review** in the sidebar lists the books CWA has added in the last 30 days, for admins. Use it to check what came with the file and what automatic fetching filled in. Books that were in your library before the update aren't listed.

## The list

Books that need a look come first, with a slip saying why:

- **Weak match:** the metadata came from results that might be another book.
- **No match:** no metadata source was sure enough, so nothing was changed.
- **Possible duplicate:** another book in the library looks the same. The **Duplicates** tab on this page lists every group; see [Duplicates](/docs/use/duplicates/).
- **Missing basics:** no title or author.
- **No cover.**

A book marked **Still fetching metadata** isn't finished yet. **Approve … without flags** approves everything else that has no slip, on all pages.

## Checking a book

Open a book to see the file's value next to the fetched one for every field that changed. Pick either side of each, or **Use all file values**, then **Approve**. When nothing was sure enough, the closest result is shown, with **Use this match** to take it anyway.

Select several books to approve them, put the file's values back or use the closest match in one go. Approved books stay under **Reviewed** for 30 days, where you can still switch sides.

## Requests

The **Requests** tab lists the books people asked for from your [download sources](/docs/settings/integrations/). Requests download right away unless you turn on **Settings → Integrations → Approve requests before they download**. With it on:

- A request waits here until you press **Approve** or **Decline**. Nothing is downloaded before that. Administrators' own requests don't wait.
- If none of the files a source has is clearly that book, you choose one when you approve.
- The number beside **Review** in the sidebar adds up waiting requests, hidden books and Hardcover matches. Your [profile](/docs/use/profile/#visible-in-the-sidebar) can turn it into a dot or hide it.
- You can give a reason when you decline. The person sees it beside their request.
- A request for a book that looks like one you already have links to that book.

### Books no source has

People can also ask for a book by title when a search finds nothing. Those requests always wait here, because there is nothing to download yet. Add the book any way you like: **Search sources** and **Upload it** are linked from the request.

When a new book with the same title and author arrives, the request settles by itself: the book goes on the person's **Requested** shelf, and to their eReader if they asked for that. A request without an author, or a book that is titled differently, needs a hand: press **Pick the book** and choose it from your library.

### Upcoming books

**Upcoming** lists the books people [wait for](/docs/use/upcoming/), with their release date, the next search and who asked.

- A find CWA isn't sure about shows up as **Is this it?** Press **Yes, download** or **No**. It counts in the sidebar number, and a **No** is remembered.
- **Search now** searches your sources without waiting for the next day.

**Recent requests** below shows how every other request is getting on.

Approving a request only starts the download. If you also hide new books until you approve them, the book still waits under **New books** when it arrives.

## Kids

Once there is a [child's account](/docs/security/libraries/#children), the **Kids** tab lists what children uploaded and which books they asked for. Say yes or no there or in the inbox in the top bar; it is the same list. Children's requests aren't under **Requests**.

## Hardcover matches

The **Hardcover** tab lists the books the [Hardcover ID lookup](/docs/devices/hardcover/#hardcover-auto-fetch) wasn't sure about, each with up to five Hardcover books it could be. Press **Accept** on the right one to save its ID on your book, or **None of these** to turn them all down. The same list is in **Settings → Hardcover**. The tab shows up once Hardcover has a token.

## Hiding new books until you approve them

Turn on **Settings → Import → Hold new books for review**. It is off by default.

- New books are hidden from everyone, on every device and in every app, until an admin approves them. That includes books an admin uploads.
- The sidebar shows how many are waiting.
- Automatic sends to eReaders and requested downloads wait for the approval too.
- An approved book counts as added on the day you approve it, so it shows up as new.
- A new format for a book people can already see is added right away.

Turning the setting off doesn't show the books that are still hidden. Approve them on the Review page, or all at once from the link under the setting.
