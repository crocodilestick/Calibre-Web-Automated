---
title: "Your profile"
description: "Your own settings: send addresses, sidebar, colour palette, Kobo, KOReader, highlights and linked accounts."
---

Everyone has a profile, reached from your name in the sidebar. Changes here affect only you.

## Profile

How you sign in and where books are sent.

- **Username:** the name you sign in with. Unless your account may change it, only an administrator can.
- **E-mail:** your own address, for password resets.
- **E-reader e-mail (Send to Kindle):** one or more addresses, each with an optional label, as in `My Paperwhite <name@kindle.com>, other@kindle.com`. See [Send to e-reader](/docs/devices/send-to-ereader/).
- **E-reader mail subject:** the subject line on books you send.
- **Auto-send new books to my e-reader:** every new book in your library is emailed to your e-reader addresses by itself.
- **Allow extra addresses when sending:** lets you type other addresses in the send window, besides the ones saved here.
- **Interface language:** the language of CWA's menus and pages, for you.
- **Show books in language:** hides books in other languages. **All languages** shows everything.

Your username, roles and restrictions are set by an admin in **Settings → Users**.

## My library

- **Private:** nobody can open your library, and books that are only in it stay hidden from everyone but admins.
- **Books from these people go in without asking you:** the people you chose **Always accept from** for. **Ask me first** undoes it.

See [Libraries](/docs/security/libraries/).

## Visible in the sidebar

Choose which browse lists and views appear in your sidebar (authors, series, tags, ratings and so on). Switching off **Best rated**, **Hot books** or **Discover** also takes that list out of your [OPDS catalog](/docs/devices/opds/). Administrators can hide the **Duplicates** link here too.

- **When something waits in Review or Duplicates:** for admins, what shows beside those two links. **Number** (the default), **Dot** for a small pulsing dot, or **Nothing**. The counts on the Review page's own tabs stay.

## Password

Type your **Current password**, then the **New password** twice (**Repeat new password** catches typing mistakes). If the box is missing, your account isn't allowed to change its password; ask an admin. A new password signs you out in every other browser, also when an admin sets or resets it.

## Appearance

- **Night palette:** the colour of the walls of your reading room. Eight to choose from: Night Shelf (default), Ink, Amethyst, Ember, Garnet, Oxblood, Walnut and Ebony. Each has a matching daylight version. Brass, the spines and the shelves stay the same.
- **Night or daylight:** set **On this device**, so your phone and your desktop can differ.

The palette is saved with your account and follows you to every device. The palette button beside the sun/moon at the top of every page changes it without opening your profile. The web reader's Night page takes its colour from your palette too.

## Display

How shelves, series and your start page look, for you.

- **Magic shelves:** which ones show.
- **Order in the sidebar:** how your magic shelves are sorted. Pick the manual order to arrange them yourself.
- **Cover shown for each series:** which book's cover stands for a series wherever series are shown.

  | Option | Shows |
  |---|---|
  | Last in series (default) | The newest book |
  | First in series | Book 1 |
  | First unread in series | The next one to read |
  | First unread whole number | The same, skipping novellas like 2.5 and prequels numbered 0 |
  | First whole number / Last whole number | First or last, skipping those |

  When every qualifying book is read, the first one is shown.
- **Page the app opens on:** where you land when you open CWA or sign in. The library link still shows the whole library.
- **OPDS catalog:** which entries e-reader apps see at the top of your [OPDS](/docs/devices/opds/) feed, and in what order. **Reset to default order** puts it back.

## Kobo, KOReader and Hardcover

- **Kobo:** setup URL, shelf sync options and **Force full Kobo sync**. See [Kobo](/docs/devices/kobo/).
- **KOReader sync:** opens the KOReader page: how to set up a device, and the devices you have. See [KOReader](/docs/devices/koreader/).
- **Hardcover:** your own Hardcover token for progress sync. See [Hardcover](/docs/devices/hardcover/).

## Notifications

Messages on your phone about the books you request and what is new in the library. The section appears once an administrator has [set up Telegram or ntfy](/docs/settings/integrations/#notifications). The same choices are behind **Get a message when your book is ready** where you request books.

- **Telegram:** press **Link Telegram**, open the bot, press **Start** there, then come back and press **I pressed Start**. Nothing opens when Telegram isn't installed on that computer: scan the QR code with your phone, or copy the message shown and send it to the bot.
- **ntfy topic:** choose one, save it, and subscribe to the same topic in the ntfy app. Anyone who knows a topic can usually read it; **Suggest one** makes one nobody will guess.
- **Send me a test** sends a message to everything you set up.

Once something is set up, choose what you hear about. **Change** opens the lines above again.

- **Request approved:** a request that waited for an answer got a yes.
- **Request declined or failed:** with the reason, when there is one.
- **Requested book is in the library:** you can open it now.
- **The next book is announced:** one message, at most once a week, about [the next books in your series](/docs/use/upcoming/#next-in-your-series).
- **New books in the library:** off, every day or every week. One message lists the newest ten books you may see and says how many more there are. When nothing was added, nothing is sent. Hours follow the server's clock.
- **Someone requests a book** and the switches under it are for administrators and for adults who answer a child's requests. [What they mean](/docs/settings/integrations/#what-people-hear-about).
- **A requested book failed:** the download or import of somebody's request didn't work.
- **A file could not be imported:** a file ended up in `processed_books/failed`.
- **Books wait in Review:** at most one message an hour.
- **A new version of CWA is out:** needs the daily check in **Settings → Updates**.

## Highlights

Download every highlight and note as Markdown or CSV. See [Exporting highlights](/docs/use/highlights/).

## Linked accounts

When an admin has set up [OAuth sign-in](/docs/security/oauth/), press **Link** next to the provider to connect your CWA account to it. After that you can sign in either way.

## Settings that live elsewhere

- **Night/daylight** (sun/moon) and **Colour palette** are buttons at the top of every page.
- **Book opening animation** and **spine width by page count** are switches beside the view toggle at the top of the library.
- The reader's page colour and font are in the reader's own settings panel.
