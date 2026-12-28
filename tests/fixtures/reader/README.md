# Reader fixtures

`kindle-fixture.azw3`: a two-chapter book ("Kindle Fixture", chapters "Chapter One"
and "Chapter Two", 39 numbered paragraphs each), converted from a hand-made EPUB with
calibre 7.6 `ebook-convert tiny.epub kindle-fixture.azw3`. KF8 files can't be built
without calibre, so this one is checked in. The MOBI, FB2 and CBZ test files are made
by the tests themselves (`tests/api/reader_books.py`).
