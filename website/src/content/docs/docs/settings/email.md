---
title: "Email server"
description: "Settings → Email server: SMTP or Gmail, the title template for sent books, and a test mail."
---

CWA sends mail to deliver books to e-readers and for password resets. The user side is in [Send to e-reader](/docs/devices/send-to-ereader/).

## Email server

**Send through** an SMTP server, or a Gmail account (shown as not available when the server lacks Gmail support).

| Field | Notes |
|---|---|
| SMTP hostname | The address of the outgoing mail server, for example `smtp.example.com` |
| Port | Usually `587` with STARTTLS or `465` with SSL/TLS |
| Encryption | None, STARTTLS or SSL/TLS, whichever your mail provider asks for |
| Login | The user name for the mail server. Leave it empty for servers that need no login |
| Password | The password for that login. A stored one is never shown: the box says "Stored; type to replace" |
| From address | For example `Library <library@example.com>`. Kindle users must add this address to Amazon's approved senders |
| Attachment size limit (MB) | Books larger than this aren't sent. Most mail providers refuse attachments over about 25 MB |

## Gmail account

Sends through a Google account with OAuth instead of a password. **Revoke** removes CWA's access.

Google ends its sign-in on an address starting with `http://localhost`, which only opens when the browser runs on the same machine as CWA. If the page doesn't load, copy its whole address.

- **Paste the address here:** the address of the page that didn't load. CWA reads the sign-in code from it and finishes the setup.

## Automatic sends

**Wait before sending a new book:** how long CWA waits before emailing a new book to people with auto-send on, so metadata fetching can finish (5 minutes by default).

## Title on sent books

**Title template** renames books on their way to an e-reader, like Calibre's plugboards. Leave it empty to send each book's own title. Pick a preset or write your own with `{title}`, `{series}`, `{series_index}`, `{author}` and `{authors}`; `{series_index:02}` pads the number to two digits. Books without a series keep their plain title. Only the emailed copy and its file name change; the book in your library doesn't. Uses Calibre's `ebook-meta`, included in the Docker image.

## Test

Queues a test email to your own address with the saved settings. Save your changes first.
