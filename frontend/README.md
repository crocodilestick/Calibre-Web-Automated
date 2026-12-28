# CWA web app

The new interface for Calibre-Web Automated: a SvelteKit single-page app (Svelte 5,
Tailwind 4) that talks only to the `/api/v1` JSON API. Flask serves the static build
(`cps/spa.py`) and sends the addresses of the classic interface to its pages (`cps/old_links.py`).
A new page needs its address in `PAGES` in `cps/spa.py`; `tests/api/test_spa.py` says so when it is missing.

## Develop

To try the app without setting anything up, see [dev/ui-demo](../dev/ui-demo/README.md):
one `docker compose` command gives hot reload against a sample library.

```sh
npm ci
CWA_BACKEND=http://localhost:8083 npm run dev   # proxies /api, /cover, /download, /read to Flask
npm run check                                   # svelte-check + TypeScript
npm run build                                   # writes build/, which Flask serves
```

Point `CWA_FRONTEND_DIR` at another build directory to serve it instead of `frontend/build`.

## Layout

- `src/lib/api/` typed client: `client.ts` (fetch, errors, CSRF), one module per API area, `types.ts` mirrors `cps/api/serializers.py`.
- `src/lib/components/` shared UI (BookGrid, Pager, SortSelect, Cover, Icon...).
- `src/lib/wiki/` the wiki inside the app. `plugin.ts` compiles `../website/src/content/docs` at build time; `help.ts` matches settings to what the wiki says about them.
- `src/lib/load.ts` `apiLoad()` maps API errors to SvelteKit errors in load functions.
- `src/routes/(app)/` pages behind the session check; `src/routes/login/` the login page.
- `src/app.css` design tokens: semantic colors (`bg-surface`, `text-muted`, `bg-accent`...) defined once for dark and light.

## The wiki and the `?` marks

The wiki's Markdown in `website/` is the only source. Each settings label gets a `?` mark when
the wiki explains it on the page mapped to that route (`PAGES_FOR` in `src/lib/wiki/help.ts`):

- a table row whose first cell is the label: `| Target format | EPUB, KEPUB... |`
- a list item that starts with the label in bold: `- **Port:** usually 587`
- a heading that is the label

`src/lib/wiki/wiki.test.ts` fails when a setting has no such text, or a link in the wiki leads
nowhere. For a new setting, add a line to its wiki page. Labels written straight into a page need
`<WikiHelp label="..." />` after the text; the shared fields (`Toggle`, `CwaSelect`, `ConfigText`...) have it.
The same test fails when such a label has none, and when a page under `/admin` or `/settings` is missing
from the lists in `src/lib/search/index-plugin.ts`.
