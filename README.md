<p align="center">
  <img src="README_images/CWA-banner.png" alt="Calibre-Web Automated" width="720">
</p>

<p align="center">
  <b>A self-hosted home for your Calibre library that does the chores for you.</b><br>
  Drop books in a folder. CWA converts and repairs them, fetches metadata, writes it into the files,<br>
  and puts them on your shelves, your Kobo, your KOReader and your Kindle.
</p>

<p align="center">
  <a href="https://hub.docker.com/r/crocodilestick/calibre-web-automated"><img src="https://img.shields.io/docker/pulls/crocodilestick/calibre-web-automated?style=flat&color=e0b04a&labelColor=0e1a17" alt="Docker pulls"></a>
  <a href="https://github.com/crocodilestick/Calibre-Web-Automated/releases"><img src="https://img.shields.io/github/v/release/crocodilestick/calibre-web-automated?style=flat&color=e0b04a&labelColor=0e1a17" alt="Latest release"></a>
  <a href="https://github.com/crocodilestick/Calibre-Web-Automated/stargazers"><img src="https://img.shields.io/github/stars/crocodilestick/calibre-web-automated?style=flat&color=e0b04a&labelColor=0e1a17" alt="GitHub stars"></a>
  <a href="https://discord.gg/EjgSeek94R"><img src="https://img.shields.io/badge/discord-join-e0b04a?style=flat&logo=discord&logoColor=white&labelColor=0e1a17" alt="Discord"></a>
  <a href="https://hosted.weblate.org/projects/calibre-web-automated/"><img src="https://hosted.weblate.org/widget/calibre-web-automated/svg-badge.svg" alt="Translation status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPLv3-e0b04a?style=flat&labelColor=0e1a17" alt="GPLv3"></a>
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#a-tour">Tour</a> ·
  <a href="#everything-it-does">Features</a> ·
  <a href="https://calibre-web-automated.org/docs/">Docs</a> ·
  <a href="https://discord.gg/EjgSeek94R">Discord</a> ·
  <a href="#supporting-the-project">Support the project</a>
</p>

![The stacks: your library as coloured spines on wooden shelves](README_images/5.0/library.webp)

## Why CWA

![Why people run CWA: your Calibre library as it is; drop a file in and walk away; 40+ formats in, 12 out; edits live in the file; every reader, with no plugin; 10,000 books in 69 seconds; tidy thousands at once; free for good under GPLv3](README_images/5.0/why-cwa.webp)

## One server for the whole household

Most book servers give you one library and an admin. CWA gives everyone in the house a library of their own, and gives the kids real accounts with a grown-up in charge.

- **A library for every adult**, made automatically from the same books. Your thrillers stay out of their cookbooks, and nobody's "remove" touches anyone else's shelf.
- **Shared libraries** for what you read together, each with its own drop folder.
- **Send a book to someone** and it lands in their inbox as an offer: add it, or no thanks. Trust someone and their books arrive without asking.
- **Real child accounts.** Kids can upload too, but nothing reaches their shelf until you, or an adult you name, says yes. They see their own library and the shared ones you tick, in the browser, on the Kobo, in KOReader and over OPDS.
- **One copy of each file**, however many libraries it sits in.

<p align="center">
  <img src="README_images/5.0/libraries.webp" alt="The library menu: your own, the shared ones and everyone else's" width="49%">
  <img src="README_images/5.0/inbox.webp" alt="The inbox: books another adult sent you, and the kids' uploads waiting for an answer" width="49%">
</p>

<p align="center">
  <img src="README_images/5.0/child-account.webp" alt="Settings, Libraries: who is a child, which shared libraries they see and who answers for them" width="49%">
  <img src="README_images/5.0/kids-review.webp" alt="Review, Kids: a child's uploads waiting for a yes or a no" width="49%">
</p>

Other servers will let you build a separate library for the kids and hope the filters hold. CWA gives them an account of their own and gives you the last word.

## Hands-off library management

![What happens to every book dropped in the ingest folder: picked up, converted, repaired, tagged, written in, shelved and sent](README_images/5.0/pipeline.webp)

Everything above runs by itself, and every step can be tuned or switched off in **Settings → Import**: which formats to convert or leave alone, the target format, which originals to keep and how long a conversion may take.

![40+ formats in, 12 out: Calibre converts new files on import to EPUB, KEPUB, AZW3, MOBI or PDF (PDFs stay PDFs by default), and single books to DOCX, RTF, FB2, TXT, HTMLZ, LIT or LRF as well](README_images/5.0/conversion.webp)

Alongside the import pipeline, CWA keeps the library in shape on its own:

- **Gap-filling metadata:** asks your providers in turn until nothing is missing, shows what it changed and where each value came from, and undoes one field or the whole fetch.
- **Duplicate scans** after every import and on a schedule, with one-click merge.
- **Backups** of every original it touches, zipped nightly.
- **Library-wide jobs** with progress: convert everything to one format, run the Kindle fixer over every EPUB, fill in missing Hardcover IDs.
- **Metadata change detection:** edits made in the web app are written into the book files.
- **Self-healing:** a stuck web worker or a crashed job worker is restarted, and a crash mid-import no longer loses books.

## A tour

### A library that looks like one

Books stand as coloured spines on wooden shelves, as thick as the book if you like, or face out as covers on a shelf plank. Open one and it lifts off the shelf and lands on its own page.

<p align="center"><img src="README_images/5.0/pull-off.webp" alt="The Lantern Keeper lifting off the shelf and opening into its book page" width="900"></p>

<p align="center">
  <img src="README_images/5.0/covers.webp" alt="Cover view: covers standing on shelf planks" width="49%">
  <img src="README_images/5.0/book.webp" alt="Book page washed in the cover's colours, with its series on a shelf" width="49%">
</p>

### Search everything with `/`

Press `/` anywhere and start typing. Books, authors, series, shelves, tags and every setting come back as you type. Pick a setting and the page opens with it highlighted.

<p align="center"><img src="README_images/5.0/search.webp" alt="Live search for red: books, a series and matching settings" width="760"></p>

### Read in the browser, pick up anywhere

The reader opens EPUB, KEPUB, PDF, MOBI, AZW3, FB2 and CBZ full screen, with page colours, typefaces, spacing and a two-page spread. Search the book with `Ctrl+F`. Your place syncs with KOReader and Kobo, and highlights made on your e-reader show up in the text. Select words to highlight them in five colours and add notes.

<p align="center">
  <img src="README_images/5.0/reader.webp" alt="The web reader, two-page spread" width="49%">
  <img src="README_images/5.0/koreader-highlights.webp" alt="A KOReader highlight shown in the web reader" width="49%">
</p>

### Tidy a whole library at once

The **metadata manager** renames, merges and splits tags, series, publishers and languages across every book, and groups look-alikes ("Sci-Fi", "Science Fiction", "sci fi") for a one-click merge. **Bulk edit** changes many books together: shift-click a range, add or remove tags, set a series and number it in the order you picked.

<p align="center">
  <img src="README_images/5.0/metadata-manager.webp" alt="Metadata manager, tags tab" width="49%">
  <img src="README_images/5.0/bulk-edit.webp" alt="Bulk edit dialog for six books" width="49%">
</p>

### Shelves that fill themselves

A **magic shelf** is a saved search that looks like a shelf: "rated 4 stars or more and unread", "added in the last 30 days", "fantasy or sci-fi without a cover". Matching books appear as you write the rules, and the shelf can sync to your Kobo as a collection.

![Magic shelf editor with live preview](README_images/5.0/magic-shelf.webp)

### Ask for a book, even before it's out

Connect [Shelfmark](https://github.com/calibrain/shelfmark), or any app that speaks CWA's [Library API](https://calibre-web-automated.org/library-api/), and people can search for a book and request it from CWA. It lands on their **Requested** shelf, and on their e-reader if they like. You can approve requests first. A book that isn't out yet goes on **Upcoming**: CWA starts looking on release day and keeps going until it arrives.

<p align="center">
  <img src="README_images/5.0/upcoming.webp" alt="Upcoming books with their release dates" width="49%">
  <img src="README_images/5.0/requests.webp" alt="Requests waiting for an admin to approve them" width="49%">
</p>

### Have the last word on new books

The **Review** page lists what came in, with weak matches, possible duplicates and missing covers at the top. Compare the file's details with the fetched ones, pick a side and approve. If you want, new books stay hidden from everyone until you do.

![Review: the file's details beside the fetched ones, field by field](README_images/5.0/review.webp)

### Your year in books

Every reader gets a private recap: the books they finished on one shelf, pages, streaks, top authors and a calendar of reading days, with an image to share. It's drawn in the browser and nothing leaves your server.

<p align="center">
  <img src="README_images/5.0/recap.webp" alt="A year of finished books on one shelf" width="49%">
  <img src="README_images/5.0/recap-share.webp" alt="The image to share, with pages, authors and longest streak" width="49%">
</p>

### See what your library is up to

Stats open with a plain-English headline worked out from your own data, then reading activity, library growth, which apps call the API and what CWA's automation did each day. Filter by reader or date, export any section to CSV.

![Stats: reading activity day by day](README_images/5.0/stats.webp)

### Made for phones too

Every page works on a phone, and the app installs to your home screen.

<p align="center">
  <img src="README_images/5.0/phone-library.webp" alt="Library on a phone" width="280">
  &nbsp;&nbsp;
  <img src="README_images/5.0/phone-book.webp" alt="Book page on a phone" width="280">
</p>

## Everything it does

<details open>
<summary><b>Import and automation</b></summary>

- **Ingest folder:** drop files in, and CWA imports them. 40+ formats are recognised, from EPUB, MOBI, AZW3 and PDF to CBZ/CBR comics, DOCX, FB2 and DjVu.
- **Originals folder:** import copies from a folder CWA never changes, so the files you want to keep stay where they are.
- **Automatic conversion** to EPUB, KEPUB, MOBI, AZW3 or PDF, with per-format ignore and convert rules.
- **Kindle EPUB fixer:** repairs the problems that make Send to Kindle reject a book (encoding, broken links, missing language, missing chapter files, stray images). Runs on import, or on the whole library with progress.
- **Metadata on import** from your preferred providers, filling gaps or overwriting, covers included, with a record of every change and an undo.
- **Review page** for new books, with an option to hide them until an admin approves.
- **Drop folders per library:** a file in `Kids/` goes to the Kids library, one in `alice/` to Alice's.
- **Calibre plugins:** browse Calibre's own list or add a `.zip`, for formats such as ACSM and KFX.
- **Edits written into the files:** covers and metadata changed in the web app are embedded in the EPUB and AZW3 files.
- **Duplicate detection:** fuzzy and exact matching after every import and on a schedule, with one-click merge.
- **Auto-send:** email new books to your e-reader once they have been fixed and tagged.
- **Backups** of every original CWA touches, zipped nightly.
- **Convert library:** move a whole library to one format, keeping the originals if you want.
- **Library auto-detect:** point CWA at a folder and it finds your Calibre library, or creates a new one.

</details>

<details>
<summary><b>Reading and devices</b></summary>

- **Kobo sync** of books, shelves, magic shelves, reading progress and highlights. Collections edited on the Kobo change the shelf in CWA, and books missed by a broken sync are sent again.
- **KOReader sync without a plugin:** create a sync password and use KOReader's built-in Progress sync, Readest or any KOSync app. Each device gets its own password you can revoke alone. A Send to device shelf puts books on KOReader by itself.
- **Optional KOReader plugin:** pair by QR code, and highlights and notes sync both ways, even ones made offline. Your reading times come along, and the plugin updates itself from CWA. Kobo highlights show up in KOReader too.
- **Readest** syncs highlights, notes, bookmarks, progress and read status in both directions.
- **Highlights** from KOReader, Kobo and Readest show on the book page and in the web reader. Export them as Markdown or CSV.
- **OPDS catalogue** for KOReader, Moon+, Librera, Panels and other reading apps.
- **Send to eReader** to several addresses at once, with labels ("My Paperwhite") and a title template for the emailed file.
- **Hardcover:** reading progress and annotations sync to Hardcover, and Hardcover IDs are filled in automatically.
- **Web reader** for EPUB, KEPUB, MOBI, AZW3, FB2, TXT, PDF, DjVu and comics (CBZ, CBR, CBT, CB7), with search, themes, typefaces and layout controls, and a player for audiobook files. Scripts inside books can't run.

</details>

<details>
<summary><b>Requests and upcoming books</b></summary>

- Search and request books from Shelfmark, or from any app that implements CWA's [Library API](https://calibre-web-automated.org/library-api/), and follow each one until it's on the shelf.
- Optional approval by an admin before anything downloads, with a reason when the answer is no.
- Ask for a book by title when no source has it. The request settles by itself when the book arrives.
- Series news: with a Hardcover token, CWA lists the next announced books in the series you own. One press adds a book to Upcoming.
- Upcoming books: searched daily for two weeks from release day, then weekly. If CWA isn't sure about a file, it asks an admin first.
- Requested books go on a private shelf and, if you want, straight to your e-reader.

</details>

<details>
<summary><b>Library management</b></summary>

- Metadata manager for tags, series, publishers and languages.
- Bulk edit, edit queue, zip download, bulk convert and merge.
- Fetch metadata with a field-by-field review, from seven built-in providers (Amazon, Google Books, Hardcover, Kobo, Apple Books, IBDb, ComicVine) plus a [community provider catalogue](https://github.com/crocodilestick/cwa-metadata-providers) you install from Settings.
- Filter any book list by read status, rating, tags, language, format and more, then save the result as a magic shelf.
- Magic shelves with AND/OR groups, ready-made recipes, 104 line icons and every emoji.
- A library for each person and shared ones, from one copy of every book, with a switcher in the top bar.
- Book table with inline editing, custom columns, subtitles from a custom column, choice of series cover.

</details>

<details>
<summary><b>Users and administration</b></summary>

- Multiple users with per-user permissions, content restrictions and their own shelves and settings.
- Children's accounts that see only their own library and the shared ones you tick, on every device and app.
- Eight colour palettes, each with a night and a daylight version, saved per person.
- A yearly reading recap for everyone, with an image to share.
- Login with OAuth 2.0 / OIDC (auto-discovery for Authentik, Keycloak, Google, Entra ID and others), LDAP, reverse-proxy headers, Cloudflare Access, or a magic link / QR code for e-readers.
- Settings grouped by task, every one findable from `/`.
- Stats, task list, logs, server info and an Updates page that shows what's new since your version.
- JSON API at `/api/v1`.
- Interface in 28 languages besides English ([help translate](#translations)).
- Works behind a path prefix (`example.com/cwa/`). Links to the pages of the old interface lead to the new ones.

</details>

## How CWA stacks up

Self-hosted book servers are having a moment, and we like the neighbours. BookOrbit and Grimmory both grew out of BookLore; CWA grew out of Calibre-Web. Same goal, different family trees. Here is where they part ways, as of December 2026. Spot something out of date? Open an issue and we will fix it.

**Where we get to be smug**

| | **CWA** | BookOrbit | Grimmory |
|---|---|---|---|
| Runs on the Calibre library you already have | ✓ moves right in | Reads the folder, keeps its own database | Imports into its own database |
| A library for every adult | ✓ made for each one automatically | Libraries an admin sets up | Libraries an admin sets up |
| Child accounts | ✓ uploads wait for a grown-up's yes | A shared account plus tag filters | Age-rating filters on a normal account |
| Converts between formats | ✓ 40+ in, 12 out | KEPUB for Kobo | KEPUB for Kobo, comics to EPUB |
| Imports 10,000 EPUBs | **1:09** (146 books/s)¹ | 2:33 (65 books/s)² | 4:51 (34 books/s)² |
| Fixes EPUBs that Send to Kindle rejects | ✓ | ✗ | ✗ |
| Writes your edits into the book file | ✓ by default | Off by default | Off by default |
| Database server to look after | None, it's SQLite | PostgreSQL | MariaDB |
| Progress sync with stock KOReader | ✓ no plugin | Through its plugin | ✓ |
| Fetches a book once it's released | ✓ by itself | Optional, off by default | Not that we found |
| Emails new books to your e-reader | ✓ by itself, as they arrive | When you press send | When you press send |
| Undo for automatic metadata | ✓ field by field | Not that we found | Not that we found |
| Runs Calibre plugins | ✓ [a select few](#calibre-plugins) | Not that we found | Not that we found |
| Library on a network share | ✓ read and write | Read-only | No moving, renaming or deleting |
| Sign-in through LDAP | ✓ and OAuth | OIDC only | OIDC only |
| Licence | GPLv3, no strings | AGPLv3 plus a "Powered by BookOrbit" clause | AGPLv3 |
| Paid tier | None | iOS Premium | None |

**Where they've got us (for now)**

| | **CWA** | BookOrbit | Grimmory |
|---|---|---|---|
| Audiobooks | ✗ we're readers; Audiobookshelf is great | ✓ | ✓ |
| PDF in the web reader | ✓ | ✓ | ✓ |
| Comics in the web reader | CBZ, CBR, CBT, CB7 | CBZ, CBR, CB7 | CBZ, CBR, CB7 |
| Hide books by age or content rating | Tag filters only | Tag and genre filters | ✓ |
| Native phone app | Installs from the browser | iPhone, Apple Watch and Android | ✗ |
| Reading time, streaks and goals | ✓ | ✓ | ✓ |

¹ Our own container test: books copied into the Calibre library with the Kindle fixer on. ² From [kevin-s722's public benchmark](https://github.com/kevin-s722/book-apps-benchmark/blob/main/RAW_NUMBERS.md) on an M4 Mac mini. Different machines and harnesses, so read it as a ballpark, not a photo finish. (That same benchmark once caught CWA 4 importing 1,100 books in 91 minutes. We took it personally.)

All three are open source. If CWA isn't the one for you, one of the others probably is, and everybody who reads wins either way.

Moving over from another book server? [Switching to CWA](https://calibre-web-automated.org/docs/start/switching/) has the steps.

### Coming from Calibre-Web?

CWA started as Calibre-Web with automation added. It keeps every Calibre-Web feature and your existing `app.db`, and adds:

| | Calibre-Web | CWA |
|---|:---:|:---:|
| Ingest folder with automatic conversion | | ✓ |
| Edits written into the book files | | ✓ |
| Kindle EPUB fixer | | ✓ |
| KOReader / Readest progress sync | | ✓ |
| Two-way highlights with KOReader and Readest | | ✓ |
| Magic shelves | | ✓ |
| A library per person, shared libraries, children's accounts | | ✓ |
| Book requests and upcoming books | | ✓ |
| Review page for new books | | ✓ |
| Duplicate detection | | ✓ |
| Metadata manager and bulk edit | | ✓ |
| Stats, reading activity and a yearly recap | | ✓ |
| Multiple web workers, self-restarting | | ✓ |
| New web app | | ✓ |
| Kobo sync, OPDS, Send to eReader, OAuth, LDAP | ✓ | ✓ |

## Install

CWA runs on Linux, macOS and Windows through Docker, on `amd64` and `arm64`. The image is about 450 MB to download.

### Docker Compose (recommended)

1. Make a folder for CWA and download the compose file into it:

   ```sh
   mkdir -p ~/cwa && cd ~/cwa
   curl -OL https://raw.githubusercontent.com/crocodilestick/Calibre-Web-Automated/main/docker-compose.yml
   ```

2. Open `docker-compose.yml` and set your timezone and the four folders below. Every option is explained in the file.
3. Start it:

   ```sh
   docker compose up -d
   ```

4. Open `http://<your-server>:8083`, sign in as **admin** / **admin123**, and change the password.
5. Drop a book into your ingest folder to check everything works.

The minimum:

```yaml
services:
  calibre-web-automated:
    image: crocodilestick/calibre-web-automated:latest
    container_name: calibre-web-automated
    environment:
      - PUID=1000
      - PGID=1000
      - TZ=Europe/London
    volumes:
      - /path/to/config:/config
      - /path/to/ingest:/cwa-book-ingest
      - /path/to/originals:/cwa-originals
      - /path/to/calibre/library:/calibre-library
    ports:
      - 8083:8083
    restart: unless-stopped
```

| Folder | What it's for |
|---|---|
| `/config` | Settings, users, logs and backups. Calibre-Web users: point this at your existing config folder (or a copy) to keep users and settings. |
| `/cwa-book-ingest` | Drop new books here. **Files are deleted after import**, so never use your library folder. Want to keep them? See [Keep your original files](#keep-your-original-files). |
| `/calibre-library` | Your Calibre library, the folder with `metadata.db`. Empty? CWA creates a new library there. |
| `/cwa-originals` | Books you want to keep as they are, or a folder you already have. CWA imports copies and never changes or removes the files. Without this mount, CWA creates `originals` in `/config`. [More](#keep-your-original-files). |

Keep these folders separate (not one inside another), and make sure your user, not `root`, owns them.

### Keep your original files

New in 5.0: importing no longer has to cost you the original. Pick whichever suits your setup.

**An originals folder.** Put books in the folder you mounted at `/cwa-originals`, new or already full of books. Without that mount, CWA creates an `originals` folder in your config folder. CWA imports copies. It never moves, renames, edits or deletes your files, and `:ro` makes sure it can't:

```yaml
    volumes:
      - /path/to/your/books:/cwa-originals:ro
```

After a restart, CWA checks the folder every minute for new books. If it already holds some, **Settings → Libraries → Folders and files** asks first: import them all, or only what arrives from now on. Books you later delete from CWA don't come back by themselves. Copies take disk space, so allow for each book twice.

**Hardlinks into the ingest folder.** If another app fills the ingest folder, have it hardlink the files there. CWA works on a copy and removes only its own link, so the original stays where it was. Both folders must be on the same filesystem and reach the other app through one volume mount; otherwise, have it copy the file. Set `CWA_FIX_OWNERSHIP=never` if the other app has to stay the owner of the files.

More in the [guide to adding books](https://calibre-web-automated.org/docs/use/adding-books/).

### Without Docker

CWA also installs with pip and runs as a systemd service on a plain Linux box, VM or LXC container. `cwa install-calibre` (or a button in Settings) fetches Calibre for conversions. This route is community supported; see the [pip guide](https://calibre-web-automated.org/docs/start/pip/) or [packaging/README.md](packaging/README.md).

### Moving from Calibre-Web

1. Stop Calibre-Web.
2. Mount its `/config` folder (or a copy) as `/config`, and its `/books` folder as `/calibre-library`.
3. Start CWA. Users, settings, shelves and Kobo tokens come across.

### Hardware

A Raspberry Pi 4 (64-bit OS) or a small NAS is enough. Each web worker uses about 150 MB idle and up to about 550 MB under heavy load. CWA starts one per CPU core, up to 4; set `CWA_WEB_WORKERS=2` on small machines.

## Configuration

Most settings live in the web app. These are set in the compose file:

| Variable | Default | What it does |
|---|---|---|
| `PUID` / `PGID` | `1000` | User and group that own your files. |
| `TZ` | `UTC` | Your timezone, e.g. `America/New_York`. |
| `CWA_PORT_OVERRIDE` | `8083` | Port the web app listens on inside the container. |
| `CWA_WEB_WORKERS` | CPU cores, max 4 | Web worker processes. |
| `NETWORK_SHARE_MODE` | `false` | Set `true` when the library or config is on NFS/SMB. |
| `TRUSTED_PROXY_COUNT` | `1` | Number of reverse proxies in front of CWA. |
| `HARDCOVER_TOKEN` | | API token for Hardcover, used when none is saved in **Settings → Metadata → Providers**. |
| `GOOGLE_BOOKS_API_KEY` | | Your own Google Books quota instead of the shared one. |

The full list is in the [environment reference](https://calibre-web-automated.org/docs/reference/environment/).

Generic OAuth sign-in uses PKCE S256. Enable S256 on your provider, keep TLS certificate verification enabled, and register the exact HTTPS callback, for example `https://books.example.org/login/generic/authorized`. Attempts expire after ten minutes. When a browser starts another sign-in, CWA prunes older attempt cookies to keep eight. Simultaneous starts can temporarily exceed that limit.

To validate OpenID Connect ID tokens, set `CWA_OIDC_ISSUER` to your provider's exact HTTPS issuer, including its path if it has one. Use the same provider as any existing account links. Configure a confidential client with `client_secret_basic`, the `openid` scope, and RS256 signing. CWA uses the issuer's discovery endpoints and signing keys, checks the ID token, and verifies that UserInfo returns the same subject. With this setting, a missing or invalid ID token stops sign-in.

<details>
<summary><b>Network shares (NFS/SMB)</b></summary>

Set `NETWORK_SHARE_MODE=true` when your library or config folder is on a network share. CWA then:

- turns off SQLite WAL on `metadata.db` and `app.db`, which network filesystems handle badly ("database is locked" errors, corruption risk);
- skips ownership changes, which often fail on NFS/SMB;
- watches the ingest folder by polling, because file events don't reach the container reliably over the network.

Network shares still run slower than local disks. Docker Desktop on Windows and macOS is detected and uses polling too. To force polling anywhere, set `CWA_WATCH_MODE=poll`; to keep inotify when only the library is on a share, set `CWA_WATCH_MODE=inotify`.

</details>

<details>
<summary><b>Behind several proxies (Cloudflare Tunnel, nginx, Traefik)</b></summary>

CWA trusts one proxy by default. With a chain such as Cloudflare Tunnel, then nginx, then CWA, set `TRUSTED_PROXY_COUNT=2` (the number of proxies). If it's too low, CWA sees a different client address on each request, logs "Session protection triggered" and signs people out.

</details>

<details>
<summary><b>Sign in with OAuth automatically on one hostname</b></summary>

With Generic OAuth configured, `CWA_OAUTH_AUTO_LOGIN_HOSTS=books.example.com` (comma-separated for several) sends signed-out visitors to your identity provider when they open `/` or the web app's login page on that hostname. Other hostnames, such as your LAN address, keep the normal login page. Signed-in sessions are left alone, and retries are limited so a failing provider can't cause a redirect loop. Make sure your reverse proxy sets the `Host` header and that clients can't forge forwarding headers.

</details>

### Calibre plugins

Open **Settings → Integrations → Calibre plugins** and choose **Browse plugins**. The list comes from Calibre's own plugin server and opens on the ones that work in CWA, each with an **Install** button. No restart needed.

<img src="README_images/5.0/plugins.webp" alt="The Calibre plugins page in Settings: ACSM Input and Pop-up Footnotes installed, and the four plugins that work in CWA, FanFicFare and KFX Input with an Install button">

> [!IMPORTANT]
> **Most Calibre plugins don't work in CWA.** CWA runs Calibre headless, with no desktop window, and most plugins need that window or change it. Search shows them all and says why each one does nothing here.

| Plugin | What it does in CWA |
|---|---|
| **KFX Input** | Opens Amazon's KFX books for conversion |
| **ACSM Input** | Turns `.acsm` files into the EPUB or PDF they stand for. Needs an Adobe account set up in Calibre on a computer first. |
| **Pop-up Footnotes** | Makes footnotes in EPUB and AZW3 books open as pop-ups |
| **FanFicFare** | Adds a **Web stories** page: paste a link, get the story as a book, and new chapters as they appear |

Other plugins can work too if they change files on import or conversion, or add a format. Add one with **Add a file**, using its `.zip` as you downloaded it. To bring yours from a computer, open **Preferences → Miscellaneous → Open Calibre configuration folder** in Calibre, zip the `plugins` folder and drop that zip in the same place; their settings files come along.

> [!WARNING]
> **You use plugins at your own risk.** They are made by other people, and each one is a program that runs on your server with CWA's access to your books and settings. Install only what you trust, and keep a backup. `CWA_CALIBRE_PLUGIN_UPLOAD=false` turns off installing from Settings.

Plugin support is new in 5.0 and still in active development, so expect rough edges and [tell us](https://github.com/crocodilestick/Calibre-Web-Automated/issues) when you hit one.

## Documentation

Guides live at **[calibre-web-automated.org/docs](https://calibre-web-automated.org/docs/)**:

- [Install with Docker](https://calibre-web-automated.org/docs/start/docker/) · [without Docker](https://calibre-web-automated.org/docs/start/pip/) · [first run](https://calibre-web-automated.org/docs/start/first-run/) · [upgrading](https://calibre-web-automated.org/docs/start/upgrading/)
- [Kobo](https://calibre-web-automated.org/docs/devices/kobo/) · [KOReader and Readest](https://calibre-web-automated.org/docs/devices/koreader/) · [Send to eReader](https://calibre-web-automated.org/docs/devices/send-to-ereader/)
- [All environment variables](https://calibre-web-automated.org/docs/reference/environment/) · [network shares](https://calibre-web-automated.org/docs/reference/network-shares/)

## Works well with

- **[Calibre-Web Companion](https://github.com/doen1el/calibre-web-companion)**, an unofficial Android app for browsing and downloading from your library. [Google Play](https://play.google.com/store/apps/details?id=de.doen1el.calibreWebCompanion) · [F-Droid](https://f-droid.org/en/packages/de.doen1el.calibreWebCompanion/)
- **[Shelfmark](https://github.com/calibrain/shelfmark)**, for finding and requesting books. Connect it in **Settings → Integrations** and search it from inside CWA.
- **[Readest](https://readest.com)**, **[KOReader](https://koreader.rocks)** and any OPDS reading app.

CWA does not condone piracy and is not responsible for how people use it.

## Community

- **Discord:** questions, ideas and help at [discord.gg/EjgSeek94R](https://discord.gg/EjgSeek94R).
- **Bugs and ideas:** [GitHub issues](https://github.com/crocodilestick/Calibre-Web-Automated/issues) and [discussions](https://github.com/crocodilestick/Calibre-Web-Automated/discussions). Please read the [contributing guide](CONTRIBUTING.md) first.
- **Translations:** on [Weblate](https://hosted.weblate.org/projects/calibre-web-automated/), no coding needed. See [below](#translations).
- **Building an app that fetches books?** Add CWA support with the [Library API](https://calibre-web-automated.org/library-api/): four HTTP calls, an example server and a checker.
- **Development:** `dev/ui-demo` runs the web app with live reload against a sample library in one command; see [its README](dev/ui-demo/README.md).

## Translations

CWA speaks 28 languages besides English. Volunteers translated the classic interface; many of the texts that are new in 5.0 were translated by a machine and could use a native speaker's eye. You can correct one sentence or a whole language in the browser on **[Weblate](https://hosted.weblate.org/projects/calibre-web-automated/)**, no coding needed, and start a language that isn't there yet.

<a href="https://hosted.weblate.org/projects/calibre-web-automated/"><img src="https://hosted.weblate.org/widget/calibre-web-automated/multi-auto.svg" alt="Translation progress by language on Weblate"></a>

## Supporting the project

CWA is free and always will be. If it saves you time, a coffee on Ko-fi or a sponsorship on GitHub pays for test e-readers, hosting and development tools. The Discord roles and early releases come with Ko-fi.

<a href="https://ko-fi.com/crocodilestick"><img src="https://ko-fi.com/img/githubbutton_sm.svg" alt="Support CWA on Ko-fi"></a>
<a href="https://github.com/sponsors/crocodilestick"><img src="https://img.shields.io/badge/sponsor-on%20GitHub-e0b04a?style=for-the-badge&logo=githubsponsors&logoColor=white&labelColor=0e1a17" alt="Sponsor CWA on GitHub"></a>

## Credits

CWA is built on [Calibre-Web](https://github.com/janeczku/calibre-web) by janeczku and contributors, and on [Calibre](https://calibre-ebook.com) by Kovid Goyal. The reader uses [foliate-js](https://github.com/johnfactotum/foliate-js); the Kindle fixer began as [kindle-epub-fix](https://github.com/innocenat/kindle-epub-fix) by innocenat. Thanks to everyone who has sent code, translations, bug reports and patience.

Licensed under the [GNU GPL v3](LICENSE).
