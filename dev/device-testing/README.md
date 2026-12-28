# Device testing kit

Helpers for testing Kobo sync, KOSync (KOReader, Readest), OPDS and the web reader
on real e-readers against a running CWA. The step-by-step device setup and the test
checklist live in the project's device testing plan; this folder holds the parts that
run on the server side.

| File | What it does |
| --- | --- |
| `make_books.sh` | Copies the 10 test books (T01 to T10) from `tests/fixtures` into one folder to upload |
| `watch.sh` | Follows the CWA container log and keeps only Kobo, KOSync, OPDS, Grimmory, reader and mail lines plus warnings and errors; also appends them to `device-log-<date>.txt` |
| `where.py` | For each test book, prints where the web reader would open (source, exact or percentage, device, time) and every other place CWA holds |

## Test books

| ID | Book | Why |
| --- | --- | --- |
| T01 | Alice in Wonderland (EPUB) | Has a checked Kobo span to XPointer/CFI map in `tests/fixtures/positions` |
| T02 | Metamorphosis | Short: finish it to test read status |
| T03 | Pride and Prejudice | Long, 24 MB with images |
| T04 | A Christmas Carol | Plain baseline |
| T05 | Sherlock Holmes | Many chapters |
| T06 | International file name | Odd characters through kepubify and downloads |
| T07 | Fixed-layout EPUB | Kobo renders it; KOReader positions are refused (expected) |
| T08 | AZW3 | KOReader and web reader on a Kindle format |
| T09 | Alice (MOBI) | Send to Kindle conversion |
| T10 | Rich metadata | Kept off the Kobo shelf: must not sync |

## Use

```sh
sh dev/device-testing/make_books.sh /tmp/device-test-books
CONTAINER=cwa-ui-demo-api-1 sh dev/device-testing/watch.sh
python3 dev/device-testing/where.py --base http://HOST:PORT --creds devtest.txt --books books.json
```

`devtest.txt` holds the test user's name and password on two lines (keep it mode 600,
out of git). `books.json` maps test IDs to book ids, e.g. `{"T01": 1234}`.
