# Working on Calibre-Web Automated

The developer guide is in this repository. Read it before changing code:

- `website/src/content/docs/docs/contribute/architecture.md`: what runs, where the code is, the rules for new code, steps for common changes
- `website/src/content/docs/docs/contribute/develop.md`: running CWA and the checks
- `tests/README.md`: running and writing tests
- `frontend/README.md`: the web app
- `CONTRIBUTING.md`: pull requests

The rules that are easiest to break:

- The interface is the SvelteKit app in `frontend/`. Don't add Jinja templates or page routes to `cps/`.
- Several web processes run at once. Don't keep state in module variables.
- Write to the Calibre library through `cps/library/writer.py`. Never call `calibredb` directly.
- Replace book files with `os.replace()`, never write them in place. Never copy or replace a database file while CWA runs.
- Books can be hidden from an account. Read `cps/book_filter.py` before writing a query.
- Don't edit `.po` files.
