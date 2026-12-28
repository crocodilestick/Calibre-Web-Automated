# CWA website and docs

The public site for Calibre-Web Automated: a landing page at `/` and the docs under `/docs/`.
Built with [Astro](https://astro.build) and [Starlight](https://starlight.astro.build), themed in Night Shelf.

## Work on it

```sh
cd website
npm ci
npm run dev        # http://localhost:4321
npm run build      # static site in dist/
```

## Where things are

| Path | What |
| --- | --- |
| `src/pages/index.astro` | Landing page (its own layout, not Starlight's) |
| `src/content/docs/docs/` | Docs pages, one Markdown/MDX file each; the sidebar is in `src/sidebar.mjs` |
| `i18n/` | Translations: `wiki.pot` and one `.po` file per language |
| `src/content/docs/<language>/` | Translated pages, written by `npm run translate` (part of the build), not committed |
| `src/styles/night-shelf.css` | Palette and fonts, mirrored from `frontend/src/app.css` |
| `src/components/` | Wordmark, dark-by-default theme picker |
| `src/assets/screens/` | Screenshots, from the sample library only (never a real library) |

## Writing docs

- Use the names the app uses: Settings tab names, button labels, exact error texts.
- The app shows these pages too: in `/wiki` search, at `/wiki` and behind the `?` beside each setting.
  Start a setting's table row or list item with its exact label (`- **Port:** ...`) so the mark finds it.
- One task per page. Lead with what the reader gets, then numbered steps.
- New setting or screen in the app? Update the matching page in the same thread.

## Translations

`npm run build` writes every page in every language of `i18n/*.po` before Astro runs; for `npm run dev`, run
`npm run translate` first. The app builds its own copy from the same files.

- A paragraph you change shows in English in the other languages until it is translated again.
- After changing pages, run `python scripts/update_wiki_translations.py` from the repository's root. It refreshes
  `i18n/wiki.pot` and the `.po` files. On the public repository a workflow does it.
- Headings keep their English address too (`/de/docs/devices/kobo/#set-it-up` works), so links stay the same in every language.
- A new language needs its `.po` file (`python scripts/update_wiki_translations.py sv`) and a line in `src/locales.mjs`.
- A translation that changes code, a link or a tag is left out, because anybody can suggest one on Weblate.

## Deploying

Cloudflare Workers Builds deploys this folder as the Worker `cwa-website`: root directory `website`,
build command `npm run build`, deploy command `npx wrangler deploy` (reads `wrangler.jsonc`, uploads `dist/`).
`public/_headers` keeps the workers.dev and pages.dev addresses out of search engines.
`public/_redirects` holds short links such as `/donate`, which forwards to Ko-fi.
Set `SITE_URL` if the site moves off `https://calibre-web-automated.org`.

## Unlisted release page

`src/pages/releases/5.0.astro` is the 5.0 release page for Ko-fi supporters at `/releases/5.0/`. Nothing links to it, it is `noindex`,
and `astro.config.mjs` keeps it out of the sitemap. The changelog text is `src/releases/5.0.md`. Its install steps and thank-you
disappear when `PRERELEASE` in `src/prerelease.mjs` is set to `false`.
