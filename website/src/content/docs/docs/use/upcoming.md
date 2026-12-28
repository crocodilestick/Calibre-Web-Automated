---
title: Upcoming books
description: Add a book before it is released, and let CWA fetch it once it is out.
---

Click **Upcoming** in the sidebar. Books you add here arrive by themselves after their release, as long as an administrator has set up a [download source](/docs/settings/integrations/).

## Add a book

1. Type the title or author and press **Find it**. CWA asks its metadata providers, and books that aren't out yet come first.
2. Press **Choose** next to your book.
3. Check the release date. When no provider has one, type your own if you know it.
4. Press **Wait for this book**.

If no provider knows the book, **Add it by hand** opens the same form with only the title filled in.

A date from a provider is checked again until release day, because publishers move dates. A date you type stays as it is until you change it.

## Next in your series

Once a week CWA looks up which books come next in the series you own. **Next in your series** on the Upcoming page lists them, with the date when one is known.

- **Add** puts the book on your list. Nothing is downloaded before you press it.
- **Not interested** hides the book for you.
- The menu above the list chooses whose news you see: **All series**, **Series I've read from** or **Series I follow**. The choice is yours alone.
- **Tell me about new books** on the page of a series follows it, or turns it off, whatever the menu says.

The same book also stands at the end of its series on the book page and the series page, as a dashed spine. A number beside **Upcoming** in the sidebar tells you when something new was announced. If you linked [Telegram or ntfy](/docs/use/profile/), you get a message too, at most one a week.

The books come from Hardcover, so an administrator has to add a Hardcover token in the [metadata settings](/docs/settings/metadata/). Apple Books checks the dates. CWA sends them titles and authors from your series, and nothing about who reads them. CWA finds a series by the books you own, so a series that Hardcover doesn't know, or only knows in another language, gets no news. Many announced books have no date yet.

## When CWA searches

| Release date | Searches |
| --- | --- |
| Known | Every day from release day for two weeks, then once a week |
| Only the year | Once a week from January of that year |
| Unknown | Once a week |

It keeps going until the book arrives or you cancel. Two people waiting for the same book share one search, and both get the book.

CWA only downloads a file by itself when the title, author, language and volume fit. A file without a language counts as English. When several files fit, it takes an EPUB if any source has one, and a PDF only when there is nothing better. When it isn't sure, an administrator gets the question **Is this it?** under [Review → Requests](/docs/use/review/#upcoming-books).

If someone uploads the book first, that ends the wait too.

## Approval

People who can't download from sources by themselves need an administrator's OK, once per book. The entry shows **Waiting for an admin's OK** until then.

When an administrator declines a book, it stays on your list with their reason until you press **Remove** or ask for it again.

## A book that is already out

When a source search finds nothing, open **Can't find it? Ask for it anyway** and tick **Keep looking**. The book goes on your Upcoming list and CWA searches for it again every day, later every week.

## Limits

- 50 books per person. Administrators have no limit.
- CWA starts at most 20 downloads a day by itself.
