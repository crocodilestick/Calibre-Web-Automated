# Send to Kindle E999 study files

Three EPUBs from https://github.com/sjoblom/kindle-e999-study (commit
334a84b), copied byte for byte. They were emailed to a Kindle through
Send to Kindle on 9 December 2026. Licence: CC0-1.0 (public domain).

| File | Defect | Outcome on the Kindle |
|---|---|---|
| `01-control-valid.epub` | none | arrived |
| `06-windows-1252-bytes.epub` | chapter declares UTF-8 but is Windows-1252 | arrived, accents shown as U+FFFD |
| `12-missing-spine-file.epub` | spine names `chapter-2.xhtml`, not in the ZIP | refused, E999 |

SHA-256 (matches the study's `epubs/SHA256SUMS.txt`):

```
15743aca02f18dee46b448aeb5d1f895196181947210da1a07adafb00757a08e  01-control-valid.epub
5fc29c0f90a7481acb619aaa982701b0dcdf02ee00d50f3b9c2b779745b1144c  06-windows-1252-bytes.epub
6ab4d64ec2263a880d4555a3a4083b8d2be274d9678d9b276500888fadde3b1f  12-missing-spine-file.epub
```

Used by `tests/unit/test_kindle_epub_fixer.py`.
