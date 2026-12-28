---
title: "Integrations"
description: "Settings → Integrations: download sources that fetch books into the library on request, the request button, Calibre plugins and notifications through Telegram, ntfy and Apprise."
---

The tab has three parts: **Downloads and requests**, **[Calibre plugins](#calibre-plugins)** and **[Notifications](#notifications)**.

A download source is an app you run yourself that can find a book and hand it to CWA. CWA's server holds the source's address and key and does all the talking; browsers never see the key. Nothing is searchable until an administrator adds a source and turns it on.

## Add a source

Open **Settings → Integrations** and pick a kind:

| Kind | What it is |
|---|---|
| **Add Shelfmark** | Searches Shelfmark and queues the best file whose name matches the book's title and author. When no file clearly matches, CWA lists them all so you can choose. Use the `SHELFMARK_API_KEY` from Shelfmark's environment, and set Shelfmark's output folder to CWA's [ingest folder](/docs/use/adding-books/). |
| **Add Library API app** | Any app that implements CWA's [Library API v1](/docs/contribute/library-api/) ([for app developers](/library-api/)). Set the app to save finished books into CWA's ingest folder. |

Fill in **Name**, **Address** and **API key**, press **Test connection**, then switch on **Turn this source on**. That adds it to `/get` in the search bar for everyone allowed to request books. Once a source is saved with a working address and key, its own options load below the form. **Remove** deletes the source. With two or more sources, the up and down arrows beside each one set the order: search lists them in that order and opens the first one.

## Who can request, and where books land

- **Let users with upload rights request books:** off means only administrators can search sources and request books. People who aren't administrators can make 20 requests an hour.
- **Approve requests before they download:** off by default. When on, a request from anyone but an administrator waits under **Review → Requests**, and the source isn't asked until an administrator approves it. See [Reviewing new books](/docs/use/review/#requests).
- **Let everyone ask for a book by title:** off by default. When on, every signed-in user gets **Request a book** in the sidebar with a form for title, author and a note, even with no download source set up. They can't search or download from sources unless they already could. You add the book yourself.
- **Let everyone wait for upcoming books:** on by default. Every signed-in user gets [Upcoming](/docs/use/upcoming/) in the sidebar. A book from someone who can't download by themselves needs an administrator's OK once.
- **Put requested books on a Requested shelf:** each person's requests land on their own private **Requested** shelf.

Requested books arrive through the ingest folder like any other upload, so your import settings (conversion, metadata, duplicates) apply to them.

## Request button

- **Your own request page** sends **Request a book** in the sidebar to your own form, app or chat, opened in a new tab: an `https://` address or a path such as `/request`. Leave it empty for CWA's own request page.
- **Button text** renames the button.

## Progress

CWA asks each source about open requests every few seconds and shows their progress. Both kinds need CWA's ingest folder as their output folder; CWA matches each imported file to its request.

Administrators see everyone's requests under **Review → Requests**, newest first.

## Request a book

Click **Request a book** in the sidebar, or type `/get` in the search bar (or pick **Download sources**), then search a source by title or author. Choose **Ebooks** or **Audiobooks** where the source offers both, and match on **Title and author**, **Title only** or **Author only**.

- A result that is already **In your library** says so; **Download anyway** adds it again.
- Tick **Send it to my e-reader when it arrives** to have it emailed once it is imported. With [auto-send](/docs/devices/send-to-ereader/) on, that happens anyway.
- If your server asks an administrator first, the button says **Request**, and the request shows **Waiting for an admin's OK** until one approves or declines it.
- Nothing fits? Open **Can't find it? Ask for it anyway** under the results and fill in the title and author. An administrator gets the request and adds the book by hand.
- With Shelfmark, CWA picks the file for you. Click **Choose the file myself** to see all of them. The list also opens by itself when no file is clearly the book you asked for, or when the best one has availability 0.
- **Your downloads** on the same page, and **Tasks** in the sidebar show each request's progress until the book is in the library. **Cancel** stops a request there, and stops the download in Shelfmark too. A request that still waits for an administrator can be taken back the same way.

## Calibre plugins

Most libraries need none. Add one when you want a format Calibre can't read by itself (ACSM, KFX), or a change made to every book on its way in.

- **Installed plugins:** the plugins CWA found, with their versions and whether each one does anything here.
- **Add plugins:** browse Calibre's list, or add a file you have.
- **Browse plugins:** Calibre's own list, the one behind *Get new plugins* in its desktop app. It opens on the plugins that work in CWA (ACSM Input, FanFicFare, KFX Input and Pop-up Footnotes at the time of writing). The buttons above the list show the others, grouped by [why they do nothing here](#why-most-plugins-dont-work-here); search covers all of them. When Calibre's list has a newer version of an installed plugin, **Update** appears next to it.
- **Add a file:** pick a plugin's `.zip` as you downloaded it. See [the risk](#plugins-are-third-party-programs) first.
- **Bring yours from a computer:** in Calibre, open **Preferences → Miscellaneous → Open Calibre configuration folder**, zip the `plugins` folder and add that zip. Settings files come along. To bring one-line settings and which plugins were off, zip the whole folder with `customize.py.json` in it.
- **Turn off / Remove:** takes effect with the next book.
- **Try again:** ACSM and KFX files that failed before you had a plugin are listed here and can be sent back to the ingest folder. They wait in `processed_books/failed`.

| Plugin does this | In CWA |
|---|---|
| Changes or converts files on import | Runs on every new book, before CWA converts it |
| Runs on conversion, or adds an input or output format | Runs for automatic conversions and **Convert** on the book page |
| FanFicFare | Adds the [Web stories](/docs/use/web-stories/) page |
| Adds buttons, a store or a device to Calibre's window | Marked **desktop only**; does nothing |
| Has its own settings window | The window needs Calibre on a computer. Set it up there and bring its settings file |

Plugins that change EPUBs run once for all the books waiting in the ingest folder, before CWA's fast import. A plugin that runs *after a book is added* needs Calibre's own import, which takes a few seconds a book; the page says so.

ACSM Input needs an Adobe account set up in Calibre on a computer. Bring it over with your zipped `plugins` folder.

Copying files by hand works too: put the `.zip` in `/config/.config/calibre/plugins`. You don't need to copy or edit `customize.py.json`. CWA contacts Calibre's server only when you open the list or install from it. To allow only files copied by hand, set [`CWA_CALIBRE_PLUGIN_UPLOAD=false`](/docs/reference/environment/).

### Plugins are third-party programs

You install plugins at your own risk. They are written by other people, and the CWA project doesn't write them or check their code. A plugin runs on your server with CWA's access and can read, change or delete your books and settings. Add only ones you trust, and keep a backup.

### Why most plugins don't work here

Of the 280 plugins in Calibre's list in December 2026, 4 work in CWA. The rest fall into these groups:

| Group | Plugins | Why |
|---|---|---|
| **Need Calibre's desktop app** | about 200 | They add buttons, tools or shops to Calibre's own window. CWA runs Calibre on a server, where that window never opens |
| **CWA does this itself** | about 60 | They find, read or write book details. CWA has [its own metadata sources](/docs/settings/metadata/) and never asks these |
| **Other reasons** | about 10 | Calibre no longer loads them, or they handle files CWA doesn't take. The list says which |

### Help make more plugins work

This work is still going on, and help is welcome.

- **Miss a plugin?** Say which one and what you use it for in [Ideas on GitHub](https://github.com/crocodilestick/Calibre-Web-Automated/discussions/categories/ideas).
- **Write code?** A plugin made for Calibre's window can still work when the part that does the job runs without it. FanFicFare is the example: `cps/library/story_helper.py` runs its downloader, and `FEATURES` in `cps/library/plugin_catalogue.py` marks it as working. [Develop and build](/docs/contribute/develop/) shows how to run CWA from source.

## Notifications

CWA can message people on their phone. It is off until you set up a service here. Everyone then picks what they hear about:

| Who | Can hear about |
|---|---|
| Everyone | Books they request, [upcoming books](/docs/use/upcoming/) included, and a list of new books every day or week |
| Administrators, and the adults who answer a child's requests | New requests, and requested books that failed |
| Administrators | Failed imports, books in Review, new versions of CWA |

Messages about requests are on until somebody turns them off. Everything else is off until somebody turns it on.

### Where messages go

- **Telegram:** send `/newbot` to [@BotFather](https://t.me/BotFather), then paste the token it gives you under **Bot token** and press **Connect bot**. Use a bot no other program reads.
- **ntfy:** messages go to the [ntfy](https://ntfy.sh) app, through one server for everyone.
- **ntfy server:** `https://ntfy.sh` or your own server's address, without a path. Leave it empty to turn ntfy off.
- **ntfy access token:** only for servers that ask for one. Everyone's messages use it.
- **Admin alerts elsewhere:** sends news to other services too, such as a Discord channel. **Choose what it gets** sets that for each address. The list of new books leaves out books people keep to themselves.
- **Apprise address:** where those alerts go. [Apprise's list](https://github.com/caronc/apprise/wiki) shows how to write one for Discord, Gotify, Pushover, Matrix and many more. **Send a test** checks it.

After that, turn on your own messages under **Your own messages** on the same page. Everyone else presses **Get a message when your book is ready** where they request books, or uses [Notifications in their profile](/docs/use/profile/#notifications). Each person links their own Telegram chat once. People who aren't administrators choose only a topic or their own Telegram chat, never a server.

A book held for review is announced once you approve it. Each message is tried once; when a service is down, the message is lost.

### What people hear about

- **Request approved:** a request that waited for an answer got a yes.
- **Request declined or failed:** says why, when there is a reason.
- **Requested book is in the library:** goes out once the book can be opened, so after your approval if new books are held for review.
- **The next book is announced:** [the next book in a series they own](/docs/use/upcoming/#next-in-your-series) was announced. At most one message a week.
- **Someone requests a book:** a new request that waits for an answer.
- **A requested book failed:** the download or the import of a request didn't work.
- **A file could not be imported:** a file ended up in `processed_books/failed`. Files that fail together come in one message, at most one every ten minutes.
- **Books wait in Review:** how many books came in since the last message and still wait on the [Review page](/docs/use/review/). At most one message an hour.
- **A new version of CWA is out:** needs the daily check in **Settings → Updates**.
- **New books in the library:** one message every day or week, at the hour you pick, with the newest ten books and how many more there are. Hours follow the server's clock. When nothing was added, nothing is sent. Everyone gets only books they may see.

### Your own words

- **Message texts:** pick a message, change its title and text, and press **Save**. The preview shows what arrives. A message you leave alone comes in CWA's words and in each person's language; yours goes to everyone as you wrote it.
- **Message title:** the bold first line. It can hold fields too.
- **Message text:** the buttons under it add a field, such as `{title}`, which CWA replaces with the real thing. A line whose fields are all empty is left out.
- **Links in messages:** a link that opens the book, or the page the message is about.
- **Address people open CWA at:** what those links start with, such as `https://books.example.com`. CWA can't know this by itself. Leave it empty to send messages without links.
