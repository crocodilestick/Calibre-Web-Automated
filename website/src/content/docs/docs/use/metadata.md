---
title: Metadata
description: Fetch metadata and covers, review changes field by field, choose providers and tidy tags and series in bulk.
---

CWA can fill in a book's title, authors, series, description, tags and cover from online sources, on import or whenever you ask, and lets you review each change before it's saved.

## Fetching for one book

On a book's page, choose **Edit book**, then **Fetch metadata**. Results from each provider come back side by side. Pick the fields you want from each; CWA shows whether a new cover is bigger or smaller than the one you have.

## Fetching for many books

Select books in the library, up to 500 at a time, then choose **Edit → Fetch metadata…** in the bar at the bottom. In the **Book table**, the button is beside **Edit selected**.

- **Fill gaps** adds only what a book is missing. Nothing that is there changes.
- **Replace what's there** takes what the providers have. New tags and identifiers join the ones a book has. Title and authors stay as they are unless you tick them.
- **Details to fetch** picks what may change: only covers, say, or only descriptions.

It runs in the background, a few seconds per book, and new imports go first. The **Metadata fetches** page opens by itself and shows how each book went. You find it again in the **Metadata manager**.

- **See changes** lists each new value with the old one and where it came from.
- **Undo** puts back one book, **Undo all** the whole fetch. Details edited since stay as they are.
- **No match** means no provider was sure enough, so nothing was changed. The closest result is named, and **Pick it by hand** opens the book's edit page.
- **Try again** looks up the books a provider did not answer for, or that were left when you pressed **Stop**.

The new details are written into the book files too, and a Kobo that has the book gets it again at its next sync.

## On import

**Settings → Metadata → Fetch for new books** fetches metadata for every new book automatically. It asks your providers in order until nothing is missing: the description may come from one and the tags from another. **Fill gaps** keeps what the file came with; **Replace what's there** overwrites it. The same page has a button that does this for books already in your library. See [Metadata settings](/docs/settings/metadata/).

### See what changed, and undo it

A book that was filled in automatically says so under its details: **Filled by IBDb and Hardcover**. **See changes** lists every field with its old value and where the new one came from. **Undo** puts back one field, **Undo all** the whole fetch. Fields you edited since are left alone. Replaced covers are kept for 30 days.

Admins can check all new books in one place on the [Review page](/docs/use/review/).

## Providers

Seven providers are built in: Amazon, Google Books, Hardcover, Kobo, Apple Books, IBDb and ComicVine. Amazon can search several stores, each listed as its own provider (Amazon.com, Amazon.de…): add them under **Amazon stores**. Kobo picks a store by the book's language; add fixed ones under **Kobo stores**. Turn them on or off and set their order in **Settings → Metadata → Providers**.

- **Hardcover** needs a free API token: paste it under the wrench next to Hardcover in **Settings → Metadata → Providers** (or set `HARDCOVER_TOKEN`). **Test connection** checks it.
- **ComicVine** works on a shared key; add your own under its wrench (or `COMICVINE_API_KEY`) for more searches.
- **Google Books** works without a key on a shared quota; set `GOOGLE_BOOKS_API_KEY` for your own.
- **Apple Books** needs no key and has large covers, but no series or publisher. It searches one country store, picked by the book's language; pin one under its wrench. Apple allows about 20 searches a minute, so CWA spaces them out and skips Apple Books for a moment when the budget is spent.
- **Kobo** has no key. Its website sometimes turns automated searches away with a bot check. The Fetch metadata window then says "Kobo blocked this search", and the other providers carry on. It may work again later.

More providers, such as regional book databases, come from the [community provider catalogue](https://github.com/crocodilestick/cwa-metadata-providers). Install them from **Settings → Metadata → Community providers**, or from **+ Add or remove sources** in the Fetch metadata window (admins). No restart needed.

## Tidying a whole library

**Metadata manager** in the sidebar renames, merges, splits and deletes tags, series, publishers and languages across every book. It groups look-alikes ("Sci-Fi", "Science Fiction", "sci fi") so you can merge them in one click.

![The metadata manager grouping look-alike tags](../../../../assets/screens/metadata-manager.webp)

Every merge, rename and delete is kept under **History** (the last 100) and can be undone. Undo gives the books their old values back; a book somebody edited since keeps its edit. Magic shelves, shared libraries and the tags an account may or may not see follow a new name.

For changes to a set of books, select them in the library and use bulk edit.

![Bulk edit for six books](../../../../assets/screens/bulk-edit.webp)

## Rules for new books

Shops spell the same tag five ways, so a library you tidied fills up with "Sci-Fi" again. A rule fixes that before a new book reaches the library, and in metadata you fetch. Tags, series, publishers and languages each have their own rules.

The quick way: merge or delete something in the **Metadata manager** and leave **Do this for new books too** ticked. Everything else is under **Rules** there.

- **Several names, one outcome.** "SF", "sci-fi" and "Science-Fiction" become "Science Fiction". Capitals don't matter.
- **Split.** "Romantasy" becomes "Romance" and "Fantasy" (tags only).
- **Leave out.** "General" or "to read" never reach a book.
- **`*` stands for any text.** `*fantasy*` finds "Epic Fantasy". A rule with the exact name wins over one with a `*`.

To grow a rule you have, tick the names in the list, choose **Add to a rule…** and pick the rule.

A rule never runs on what another rule gives, so rules can't go round in circles.

A new rule can also fix the books that have the name now; its window says how many. **Try it** shows what a new book would get.

Two switches cover tags no rule knows. Both are off at first:

- **Split shop categories** turns "Fiction / Fantasy / Epic" into "Fantasy" and "Epic".
- **Only tags already in use** leaves out every tag no book in the library has. Administrators see what was left out below the switch, with **Keep** beside each.

**Import** and **Export** move rules between installs as a CSV file: the old name first, then the new ones.

Values you type yourself are never changed by a rule. Books copied from [another Calibre library](/docs/use/adding-books/) keep their values too, until you choose **See and fix** under **Rules**.

## Edits go into the files

Changes you save are written into the EPUB and AZW3 files as well as the library, so e-readers and desktop Calibre see them.
